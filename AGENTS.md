# AGENTS.md — pythonsdk 技術脈絡

業務定義見 [README.md](README.md).

## 結構

```tree
src/pythonsdk/config/
├── config.py    # 分層載入, get/set, 目錄, sources, profile
├── cli.py       # config 子命令 (pythonsdk.config.cli), 服務明確呼叫才執行
├── formats.py   # dotenv / JSON / YAML 的 parse 與 write
├── vault.py     # .env.vault (ENV-VAULT-2) 解密: 密碼與 device token
└── watcher.py   # mtime polling 重新載入 + callback
src/pythonsdk/obs/
├── __init__.py  # 對外 export
├── obs.py       # start / shutdown 生命週期
├── settings.py  # 環境變數解析與預設 endpoint
├── metrics.py   # SRE metric (心跳, HTTP, task) 與 business meter
├── tracing.py   # TracerProvider, span() context manager
└── logs.py      # LokiHandler: stdlib logging -> Loki 批次推送
tests/fixtures/  # 由 gosdk 產生的 vault 與 token, 驗證跨語言相容
```

## 關鍵決策

- `行為對齊 gosdk/config`: 優先權, 搜尋路徑, env 命名, vault 格式與 gosdk 一致; gosdk 是規格的 owner, 本 repo 跟隨.
- `vault 只讀`: 寫入與發 token 留在 gosdk CLI, 避免兩份加密實作都要維護寫入路徑.
- `watcher 用 polling`: 不引入 watchdog 依賴.
- `obs 用 plain function call`: `span()` 是 context manager, 不提供 decorator, 也不用 OTel auto-instrumentation (semconv 名稱與 inf-grafana `metric-naming.md` 不符).
- `obs 端點預設指向 liva 的 .local domain`: 設成空字串關閉單一訊號, `OTEL_SDK_DISABLED=true` 全關.
- `不設 global provider`: 同 nodejssdk; logs 掛在 stdlib root logger, 服務照常用 `logging`.
- `logs 走 Loki push API 而非 OTLP`: 理由同 nodejssdk.
