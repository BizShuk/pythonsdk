---
name: pythonsdk
description: >
    Use when a Python service or script in this workspace reads configuration
    or app directories through `pythonsdk` — installing it with uv pinned to a
    git tag, calling `config.default`, reading keys (get_string / get_int /
    get_bool), layering settings.json / config.yaml / .env / .env.vault,
    resolving ~/.config/<app>/{data,logs,secrets,assets,run,tmp,backup}, hot
    reload, or opening a gosdk `.env.vault`. Triggers on: "pythonsdk",
    "config.default in python", "python 讀設定", "python config",
    "get_app_data_dir", ".env.vault in python", "升級 pythonsdk", "uv add pythonsdk".
---

# pythonsdk

`pythonsdk.config` 是 gosdk/config 的 Python 版: 同樣的檔名, 優先權, env 命名與 vault 格式, 讓 Python 服務和 Go 服務讀同一組設定檔. Python >= 3.11, 套件管理用 `uv`.

## 安裝 (一律鎖 git tag)

通用規則 (工具選擇, 版本來源, 稽核) 見 inf 的 `inf-spec` skill `references/dependency.md`; 這裡只列本套件的寫法.

版本只由 git tag 決定 (`pyproject.toml` 用 `hatch-vcs` 動態讀 tag). 推 master 會自動打下一個 `vX.Y.Z`.

```bash
git ls-remote --tags https://github.com/bizshuk/pythonsdk   # 看有哪些版本
uv add git+https://github.com/bizshuk/pythonsdk --tag v0.0.1
```

寫進 `pyproject.toml` 的結果:

```toml
[tool.uv.sources]
pythonsdk = { git = "https://github.com/bizshuk/pythonsdk.git", tag = "v0.0.1" }
```

沒有 `tag` 等於追 master. 升級: 改 `tag` 後 `uv sync`.

## 啟動時載入一次

```python
from pythonsdk import config

config.default(
    app_name="myapp",                          # 加入 ~/.config/myapp 為搜尋目錄
    default_value={"server": {"port": 8080}},  # JSON 字串或 dict, 最低層
    # config_dir="~/somewhere",                # 強制指定目錄, 蓋過 app_name 推導
    # watch=True,                              # 檔案變動自動 reload
)

config.get_int("server.port")
config.get_string("db_dsn")
config.is_production()                         # PROFILE=production|prod
```

讀不到值先查: 有沒有呼叫 `default`, `app_name` 是否正確, 檔案是否在搜尋目錄. 用 `config.sources()` 看每個檔名實際載入的路徑.

## 優先權 (低到高)

`default_value` < OS env < `config.yaml` < `config.local.yaml` < `settings.json` < `settings.local.json` < `.env` < `.env.vault` < `.env.local.vault` < `.env.local` < `config.set()`

- 設定檔勝過 OS env: 要用 env 覆寫, 檔案裡就不能有同一個 key.
- 搜尋目錄 `.`, `./conf`, `~/.config/<app_name>`; 每個檔名取第一個找到的目錄.
- Key 不分大小寫, 巢狀用 `.`; 對應 env 名稱 = `config.env_name(key)` (大寫, `.` 換 `_`).
- 新服務一律用扁平大寫 key (`DB_DSN`, `SERVER_ADDR`), 避免巢狀 key 在沒有設定檔時接不到 env.

## App 目錄

全部掛在 `config.get_app_config_dir()` (`~/.config/<app>` 或 `config_dir`) 底下, 與 gosdk 相同配置:

| 函式 | 目錄 | 放什麼 |
| --- | --- | --- |
| `get_app_data_dir()` | `data/` | 持久狀態: `default.db`, `*.jsonl`, state json |
| `get_app_logs_dir()` | `logs/` | log 檔 |
| `get_app_secrets_dir()` | `secrets/` | 不是設定來源的憑證: key, OAuth token, cookie |
| `get_app_assets_dir()` | `assets/` | 圖片等靜態媒體 |
| `get_app_run_dir()` | `run/` | lock, socket, pid, 程序結束即無意義 |
| `get_app_tmp_dir()` | `tmp/` | 暫存, 隨時可能被刪, 用前自行建立 |
| `get_app_backup_dir()` | `backup/` | `<file>.<YYYYMMDD-HHMMSS>` 備份, 不留在設定根目錄 |

函式只回傳路徑, 不建立目錄: 寫入前 `os.makedirs(d, exist_ok=True)`. 設定檔本身 (`settings.json`, `.env`, ...) 放在根目錄.

## Hot reload

```python
config.default(app_name="myapp", watch=True)
cb_id = config.register_reload_callback(rebuild_clients)
# config.unregister_reload_callback(cb_id); config.stop_watch()
```

## Vault

`.env.vault` 在 `default()` 時自動解開, 解鎖靠 `VAULT_PASSWORD`, 或 `VAULT_TOKEN` + device key (`~/.config/gosdk/vault-device.key`, 可用 `VAULT_DEVICE_KEY_FILE` 改). 本 SDK 只讀: 建立 vault, 加 key, 發 token 都用 gosdk 的 `config vault` 子命令.

需要自己解檔時用 `config.vault.open_vault(data, password)` / `config.vault.open_with_token(data, device_key, token)`.

## 測試

pytest fixture 裡把 `XDG_CONFIG_HOME` 與 cwd 指到 `tmp_path`, 再呼叫 `config.default(...)`, 避免讀到本機真實設定.
