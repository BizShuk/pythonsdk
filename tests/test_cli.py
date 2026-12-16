import io
import json
import os

import pytest

from pythonsdk import config
from pythonsdk.config import cli
from pythonsdk.config import config as core


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("SERVER_PORT", raising=False)
    core._reset_for_tests()
    cli._registered.clear()
    config.default(app_name="svc", default_value='{"server":{"port":80}}')
    yield
    core._reset_for_tests()
    cli._registered.clear()


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.run_config(list(argv), stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def app_file(tmp_path, name):
    return tmp_path / "xdg" / "svc" / name


def test_show_reports_winning_source(tmp_path):
    (tmp_path / "settings.json").write_text('{"server":{"host":"h"}}')
    config.reload()
    code, out, _ = run("--source")
    assert code == 0
    assert "settings.json" in [l for l in out.splitlines() if l.startswith("server.host")][0]
    assert [l for l in out.splitlines() if l.startswith("server.port")][0].split()[-1] == "default"


def test_update_and_delete_typed(tmp_path):
    assert run("--update", "server.port=8080", "--add", "name=x")[0] == 0
    assert json.loads(app_file(tmp_path, "settings.local.json").read_text()) == {"server": {"port": 8080}, "name": "x"}
    assert config.get_int("server.port") == 8080
    run("--delete", "name")
    assert json.loads(app_file(tmp_path, "settings.local.json").read_text()) == {"server": {"port": 8080}}


def test_env_flattens(tmp_path):
    run("--file", ".env", "--local", "--update", "a.b=1")
    assert (tmp_path / ".env").read_text() == "A_B=1\n"


def test_refuses_vault():
    code, _, err = run("--file", ".env.vault", "--update", "a=1")
    assert code == 1 and "cannot write" in err


def test_files_lists_search():
    _, out, _ = run("--files")
    assert "(not found)" in out


def test_default_create_then_merge(tmp_path):
    cli.register_default("settings.json", b'{"a":1,"b":{"c":2}}')
    assert "created" in run("default")[1]
    app_file(tmp_path, "settings.json").write_text('{"a":9}')
    assert "added b" in run("default")[1]
    assert json.loads(app_file(tmp_path, "settings.json").read_text()) == {"a": 9, "b": {"c": 2}}
    assert "up to date" in run("default", "--dry-run")[1]


def test_settings_json_accepts_jsonc(tmp_path):
    (tmp_path / "settings.json").write_text('{\n  // note\n  "a": "x//y", /* b */\n  "list": [1, 2,],\n}\n')
    config.reload()
    assert config.get_string("a") == "x//y"
    assert config.get("list") == [1, 2]


def test_update_reports_added_vs_updated():
    assert "added   a = 1" in run("--update", "a=1")[1]
    assert "updated a = 2" in run("--update", "a=2")[1]


def test_append_and_remove_from(tmp_path):
    run("--append", "tags=a", "--append", "tags=b")
    run("--remove-from", "tags=a")
    assert json.loads(app_file(tmp_path, "settings.local.json").read_text())["tags"] == ["b"]
    assert run("--file", ".env", "--append", "tags=a")[0] == 1


def test_failing_change_writes_nothing(tmp_path):
    run("--update", "a=1")
    code, _, err = run("--update", "b=2", "--update", "a.c=3")
    assert code == 1 and "a is 1, not an object" in err
    assert json.loads(app_file(tmp_path, "settings.local.json").read_text()) == {"a": 1}


def test_register_conflict_and_set_default():
    cli.register_default("config.yaml", "a: 1\n")
    with pytest.raises(ValueError, match=r"already registered at .*test_cli\.py"):
        cli.register_default("config.yaml", "a: 2\n")
    cli.set_default("config.yaml", "a: 2\n")


def test_backup_keeps_five(tmp_path):
    f = tmp_path / "f.json"
    f.write_text("{}")
    for i in range(8):
        os.utime(f, (1767225600 + i, 1767225600 + i))
        cli.backup_file(str(f))
    baks = [p.name for p in tmp_path.iterdir() if p.name.startswith("f.json.bak")]
    assert len(baks) == 5 and "f.json.bak" in baks
