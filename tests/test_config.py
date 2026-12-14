import os
import pathlib
import shutil
import time

import pytest

from pythonsdk import config
from pythonsdk.config import config as core
from pythonsdk.config import vault

FIX = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for k in ("VAULT_PASSWORD", "VAULT_TOKEN", "PROFILE", "SERVER_PORT", "LOG_LEVEL"):
        monkeypatch.delenv(k, raising=False)
    core._reset_for_tests()
    yield tmp_path
    core._reset_for_tests()


def write(p, body):
    p = pathlib.Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body)


def test_precedence_chain():
    write("config.yaml", "a: yaml\nb: yaml\nc: yaml\nd: yaml\n")
    write("settings.json", '{"b": "json", "c": "json", "d": "json"}')
    write(".env", "C=env\nD=env\n")
    write(".env.local", "D=local\n")
    config.default(default_value='{"a": "def", "z": "def"}')
    assert [config.get(k) for k in "abcdz"] == ["yaml", "json", "env", "local", "def"]


def test_file_beats_env_and_env_beats_default(monkeypatch):
    write("settings.json", '{"server": {"port": 9000}}')
    monkeypatch.setenv("SERVER_PORT", "7000")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    config.default(default_value={"log_level": "info", "server": {"host": "x"}})
    assert config.get_int("server.port") == 9000
    assert config.get_string("log_level") == "debug"
    s = config.all_settings()
    assert s["server"] == {"port": 9000, "host": "x"}
    assert s["log_level"] == "debug"


def test_app_dir_search_and_local_override(isolated):
    write(isolated / "xdg/myapp/settings.json", '{"k": "app"}')
    write("settings.local.json", '{"k": "cwd-local"}')
    config.default(app_name="myapp")
    assert config.get_app_config_dir() == str(isolated / "xdg/myapp")
    assert config.get("k") == "cwd-local"
    srcs = {s.name: s.path for s in config.sources()}
    assert srcs["settings.json"].endswith("xdg/myapp/settings.json")
    assert srcs["config.yaml"] == ""


def test_forced_config_dir(isolated):
    config.default(app_name="myapp", config_dir=str(isolated / "forced"))
    assert config.get_app_config_dir() == str(isolated / "forced")
    for name, fn in {
        "logs": config.get_app_logs_dir, "data": config.get_app_data_dir,
        "secrets": config.get_app_secrets_dir, "assets": config.get_app_assets_dir,
        "run": config.get_app_run_dir, "tmp": config.get_app_tmp_dir,
        "backup": config.get_app_backup_dir,
    }.items():
        assert fn() == str(isolated / "forced" / name)
    assert config.get_app_name() == "myapp"
    config.default(app_name="myapp")
    assert config.get_config_dir() == ""


def test_env_name_and_profile(monkeypatch):
    assert config.env_name("db.mysql.host") == "DB_MYSQL_HOST"
    assert not config.is_production()
    monkeypatch.setenv("PROFILE", "Prod")
    assert config.is_production()


def test_formats_roundtrip(tmp_path):
    p = tmp_path / "x.env"
    config.write_env(str(p), {"B": "has space", "A": 1, "C": True})
    assert p.read_text() == 'A=1\nB="has space"\nC=true\n'
    assert config.parse_env(p.read_text()) == {"A": "1", "B": "has space", "C": "true"}
    assert config.parse_env("export X='y'\nbad line\n# c\n") == {"X": "y"}
    config.write_yaml(str(tmp_path / "c.yaml"), {"a": {"b": 1}})
    assert config.parse_yaml((tmp_path / "c.yaml").read_text()) == {"a": {"b": 1}}
    assert oct(os.stat(p).st_mode & 0o777) == "0o600"


def test_vault_password_layer(monkeypatch):
    shutil.copy(FIX / "env.vault", ".env.vault")
    write(".env.local", "DB_PASSWORD=override\n")
    config.default()
    assert config.get("api_secret") is None  # no credential: layer skipped
    monkeypatch.setenv("VAULT_PASSWORD", "test-password")
    config.default()
    assert config.get_string("API_SECRET") == "s3cret value"
    assert config.get("db_password") == "override"


def test_vault_token_and_errors(monkeypatch):
    data = (FIX / "env.vault").read_bytes()
    key = (FIX / "device.key").read_bytes()
    token = (FIX / "token.txt").read_text()
    assert vault.open_with_token(data, key, token)["DB_PASSWORD"] == "pw123"
    with pytest.raises(vault.BadToken):
        vault.open_with_token(data, bytes(32), token)
    with pytest.raises(vault.WrongPassword):
        vault.open_vault(data, "nope")
    with pytest.raises(vault.BadFormat):
        vault.open_vault(b"{}", "x")

    shutil.copy(FIX / "env.vault", ".env.vault")
    monkeypatch.setenv("VAULT_DEVICE_KEY_FILE", str(FIX / "device.key"))
    monkeypatch.setenv("VAULT_TOKEN", token)
    config.default()
    assert config.get("api_secret") == "s3cret value"


def test_watch_reload(monkeypatch):
    monkeypatch.setattr("pythonsdk.config.watcher.POLL_INTERVAL", 0.05)
    write("settings.json", '{"k": 1}')
    seen = []
    config.register_reload_callback("t", seen.append)
    config.default(watch=True)
    try:
        with pytest.raises(config.WatcherAlreadyRunning):
            config.start_watch()
        time.sleep(0.1)
        write("settings.json", '{"k": 2}')
        os.utime("settings.json", ns=(time.time_ns() + 10**9,) * 2)
        deadline = time.time() + 3
        while config.get("k") != 2 and time.time() < deadline:
            time.sleep(0.05)
        assert config.get("k") == 2
        assert seen and seen[0] is None
    finally:
        config.stop_watch()
        config.unregister_reload_callback("t")
