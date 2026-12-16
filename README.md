# pythonsdk

平台工作區的 Python 共用函式庫. 提供兩個模組:

- `pythonsdk.config`: 與 [gosdk/config](https://github.com/bizshuk/gosdk/tree/master/config) 相同的分層設定載入, 讓 Python 服務與 Go 服務讀同一組設定檔.
- `pythonsdk.obs`: 觀測性. metrics 送 VictoriaMetrics, traces 送 Tempo, logs 送 Loki, 名稱依 inf-grafana `metric-naming.md`.

## 安裝

```bash
uv add "pythonsdk @ git+https://github.com/bizshuk/pythonsdk.git"
```

## 使用

```python
from pythonsdk import config

config.default(app_name="myapp", default_value='{"server": {"port": 8080}}')
config.get_int("server.port")      # 檔案 > SERVER_PORT env > default_value
config.get_app_data_dir()          # ~/.config/myapp/data
```

## 設定優先權 (低到高)

`default_value` < OS env < `config.yaml` < `config.local.yaml` < `settings.json` < `settings.local.json` < `.env` < `.env.vault` < `.env.local.vault` < `.env.local`

- 搜尋目錄: `.`, `./conf`, `<XDG_CONFIG_HOME 或 ~/.config>/<app_name>`; 每個檔名各自取第一個找到的目錄.
- Key 不分大小寫, 巢狀用 `.`; env 名稱 = `UPPER(key)` 並把 `.` 換成 `_`.
- `.env.vault` 與 gosdk 同格式 (`ENV-VAULT-2`), 以 `VAULT_PASSWORD` 或 `VAULT_TOKEN` (+ `~/.config/gosdk/vault-device.key`) 解鎖; 本 SDK 只讀不寫, 建立與發 token 用 gosdk 的 `config vault` 子命令.
- `default(watch=True)` 會在設定檔變動時重新載入並呼叫 `register_reload_callback` 註冊的 callback.
- `is_production()`: `PROFILE` 為 `production` 或 `prod` 才為真.

## config 子命令

服務自行掛載, 不註冊就不存在. build 後以 `<svc> config` 執行 (`[project.scripts]` 指向 entry point).

```python
from pythonsdk.config import cli
cli.register_default("settings.json", files("mysvc").joinpath("example/settings.example.json").read_bytes())
config.default(app_name="mysvc")
if sys.argv[1:2] == ["config"]:
    sys.exit(cli.run_config(sys.argv[2:]))
```

- `config [--source]` 合併後的值與來源檔; `--files` 搜尋路徑
- `config --update a.b=1 --delete c --append tags=x --remove-from tags=y [--file settings.json] [--local]` 預設寫 `~/.config/<app>/settings.local.json`; 任一項失敗整份不寫, 路徑被非 object 擋住即拒絕
- `settings.json` 接受 JSONC (`//`, `/* */` 註解與結尾逗號); 經 `config` 改寫後註解不保留
- `config default [--file F] [--force] [--dry-run] [--local]` 建立或補齊預設檔, 改寫前備份 `<file>.bak` (最多 5 份); `register_default` 重複註冊同一檔會報錯, 要覆蓋用 `set_default`
- vault 檔不可寫, 用 gosdk `config vault`

## 觀測性 (obs)

```python
import logging
from pythonsdk import obs

obs.start()                                              # 依環境變數啟用, 未設定時用預設 domain
obs.record_http("GET", "/users/{id}", 200, 0.012)        # route 用 template, 404 記 "unmatched"
obs.register_task("fetch", 300)                          # 常駐 process 的 task, 啟動時宣告
obs.record_task("fetch", "success", 1.5)                 # success / failure / timeout / skipped
with obs.span("user.load", user_id=7):                   # 例外記在 span 上並重新拋出
    logging.getLogger(__name__).info("user loaded", extra={"user_id": 7})  # 推 Loki, 自動帶 trace_id
obs.meter().create_counter("orders_created_total").add(1)  # business metric
obs.shutdown()                                           # 結束前 flush
```

`start()` 之前的呼叫都是 no-op. `start()` 依 `LOG_LEVEL` 設定 root logger 等級並掛上 Loki handler, stdout 格式仍由服務自己決定. 也會自動送出心跳 `service_build_info` 和 `service_start_time_seconds`.

| 環境變數 | 預設 | 說明 |
| --- | --- | --- |
| `OTEL_RESOURCE_ATTRIBUTES` | | `service=<compose service 名>[,process=<name>]`, `service` 成為每條 metric 的 label 與 Loki stream label |
| `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` | `https://victoriametrics.local:8428/opentelemetry/v1/metrics` | 設成空字串關閉 metrics |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | `https://tempo.local:4318/v1/traces` | 設成空字串關閉 traces |
| `LOKI_PUSH_URL` | `https://loki.local:3100/loki/api/v1/push` | 設成空字串關閉 Loki 推送 |
| `OTEL_METRIC_EXPORT_INTERVAL` | `15000` | 毫秒 |
| `OTEL_SDK_DISABLED` | | `true` 關閉全部 |
| `BUILD_VERSION` / `BUILD_COMMIT` | `dev` / `unknown` | `service_build_info` 的 label |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARN` / `ERROR` |
| `OTEL_EXPORTER_OTLP_CERTIFICATE` + `SSL_CERT_FILE` | | `.local` 端點是 inf 內部 CA 簽發: 前者給 OTLP exporter, 後者給 Loki 推送; 容器指向 `/etc/inf-ca/ca.crt`, 開發機指向 `inf/config/ca/ca.crt` |

## 開發

```bash
pnpm run run:setup && pnpm test
```
