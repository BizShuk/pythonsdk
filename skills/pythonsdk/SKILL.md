---
name: pythonsdk
description: >
    Use when a Python service or script in this workspace reads configuration
    or app directories, or sends metrics / traces / logs, through `pythonsdk` — installing it with uv pinned to a
    git tag, calling `config.default`, reading keys (get_string / get_int /
    get_bool), layering settings.json / config.yaml / .env / .env.vault,
    resolving ~/.config/<app>/{data,logs,secrets,assets,run,tmp,backup}, hot
    reload, opening a gosdk `.env.vault`, or giving the service a `config`
    subcommand (show / update / default seeding). Triggers on: "pythonsdk",
    "config.default in python", "python 讀設定", "python config",
    "pythonsdk config 子命令", "run_config", "register_default",
    "get_app_data_dir", ".env.vault in python", "升級 pythonsdk", "uv add pythonsdk",
    "obs.start", "record_http", "python metrics", "python tracing",
    "送 loki", "接 VictoriaMetrics", "觀測性".
---

# pythonsdk

`pythonsdk.config` 是 gosdk/config 的 Python 版: 同樣的檔名, 優先權, env 命名與 vault 格式, 讓 Python 服務和 Go 服務讀同一組設定檔. Python >= 3.11, 套件管理用 `uv`.

## 安裝 (一律鎖 git tag)

通用規則 (工具選擇, 版本來源, 稽核) 見 inf 的 `inf-spec` skill `references/dependency.md`; 這裡只列本套件的寫法.

版本只由 git tag 決定 (`pyproject.toml` 用 `hatch-vcs` 動態讀 tag). 推 master 會自動打下一個 `vX.Y.Z`.

```bash
git ls-remote --tags https://github.com/bizshuk/pythonsdk   # 看有哪些版本
uv add git+https://github.com/bizshuk/pythonsdk --tag v0.0.3
```

寫進 `pyproject.toml` 的結果:

```toml
[tool.uv.sources]
pythonsdk = { git = "https://github.com/bizshuk/pythonsdk.git", tag = "v0.0.3" }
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
- `settings.json` 接受 JSONC (`//`, `/* */` 註解, 結尾逗號), 與 gosdk 相同.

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

## config 子命令 (服務 CLI)

服務自行掛載, 沒註冊就不存在, 不影響原有指令. 掛上後 build 結果直接跑 `<svc> config` (`pyproject.toml` 的 `[project.scripts]` 指向 entry point).

```python
import sys
from importlib.resources import files
from pythonsdk import config
from pythonsdk.config import cli

def main() -> None:
    cli.register_default("settings.json", files("mysvc").joinpath("example/settings.example.json").read_bytes())
    config.default(app_name="mysvc")                  # 先 default, 寫入目標才會落在 ~/.config/mysvc
    if sys.argv[1:2] == ["config"]:
        sys.exit(cli.run_config(sys.argv[2:]))
```

| 指令 | 作用 |
| --- | --- |
| `config [--source]` | 合併後每個 key 的值與來源 (檔案 / `env X` / `default`); `--source` 加列被蓋掉的值 |
| `config --files` | 每個檔名實際解析到的路徑 |
| `config --update a.b=1 --delete c` | 寫 `~/.config/<app>/settings.local.json`; 值能 parse 成 JSON 就保留型別 |
| `config --append tags=x --remove-from tags=y` | 陣列加入 / 移除單一字串元素; `.env` 拒絕 |
| `--file <name>` / `--local` | 改寫 `config.yaml`, `config.local.yaml`, `settings.json`, `.env`, `.env.local` 等; `--local` 改寫工作目錄 |
| `config default [--file F] [--force] [--dry-run] [--local]` | 建立預設檔, 已存在只補缺的 key; 改寫前備份 `<file>.bak`, 最多 5 份 |

- 同一次指令任一項失敗 (例如 `a` 是數字卻寫 `a.b`) 整份檔案不寫.
- 寫完若更高優先的檔仍設了同 key, 輸出 `warning ... still overridden by`.
- `register_default` 重複註冊同一檔會報錯; 刻意覆蓋用 `set_default`.
- 沒 `appName` 時 `config default` 拒絕執行, 除非 `--local`.
- vault 檔不可寫, 用 gosdk `config vault`.

## Vault

`.env.vault` 在 `default()` 時自動解開, 解鎖靠 `VAULT_PASSWORD`, 或 `VAULT_TOKEN` + device key (`~/.config/gosdk/vault-device.key`, 可用 `VAULT_DEVICE_KEY_FILE` 改). 本 SDK 只讀: 建立 vault, 加 key, 發 token 都用 gosdk 的 `config vault` 子命令 (本 SDK 的 `config` 子命令也不寫 vault).

需要自己解檔時用 `config.vault.open_vault(data, password)` / `config.vault.open_with_token(data, device_key, token)`.

## 觀測性 (obs)

`pythonsdk.obs`: metrics 送 VictoriaMetrics, traces 送 Tempo, logs 送 Loki. 全是 plain function call, 不用 decorator 或 auto-instrumentation. metric 名稱照 inf-grafana `metric-naming.md`.

```python
import logging
from pythonsdk import obs

obs.start()                                              # 程式入口最先呼叫; 心跳 service_build_info 自動送
obs.record_http("GET", "/users/{id}", 200, 0.012)        # route 用 template; 404 記 "unmatched"
obs.register_task("fetch", 300)                          # 常駐 process 的 task, 啟動時宣告
obs.record_task("fetch", "success", 1.5)                 # success / failure / timeout / skipped
with obs.span("user.load", user_id=7):                   # 例外記在 span 並重新拋出
    logging.getLogger(__name__).info("user loaded", extra={"user_id": 7})  # 進 Loki, 自動帶 trace_id
obs.meter().create_counter("orders_created_total").add(1)  # business metric
obs.shutdown()                                           # 結束前 flush
```

- logs 用 stdlib `logging`: `start()` 依 `LOG_LEVEL` 設 root logger 等級並 `addHandler(LokiHandler)`, 既有 `logging` 呼叫不必改. `extra=` 的欄位進 JSON body.
- `start()` 之前的呼叫都是 no-op.

| 環境變數 | 預設 | 用途 |
| --- | --- | --- |
| `OTEL_RESOURCE_ATTRIBUTES` | | `service=<compose service 名>`; 沒設會落在 `service="unknown"` |
| `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` | `https://victoriametrics.local:8428/opentelemetry/v1/metrics` | 空字串關閉 |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | `https://tempo.local:4318/v1/traces` | 空字串關閉 |
| `LOKI_PUSH_URL` | `https://loki.local:3100/loki/api/v1/push` | 空字串關閉 |
| `OTEL_SDK_DISABLED` | | `true` 全關 (單元測試用) |
| `BUILD_VERSION` / `BUILD_COMMIT` | `dev` / `unknown` | 心跳 label |
| `LOG_LEVEL` | `INFO` | |
| `OTEL_EXPORTER_OTLP_CERTIFICATE` + `SSL_CERT_FILE` | | `.local` 是 inf 內部 CA: 容器 `/etc/inf-ca/ca.crt`, 開發機 `inf/config/ca/ca.crt` |

## 測試

pytest fixture 裡把 `XDG_CONFIG_HOME` 與 cwd 指到 `tmp_path`, 再呼叫 `config.default(...)`, 避免讀到本機真實設定.
