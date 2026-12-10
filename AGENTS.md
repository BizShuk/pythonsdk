# AGENTS.md — pythonsdk 技術脈絡

業務定義見 [README.md](README.md).

## 結構

```tree
src/pythonsdk/config/
├── config.py    # 分層載入, get/set, 目錄, sources, profile
├── formats.py   # dotenv / JSON / YAML 的 parse 與 write
├── vault.py     # .env.vault (ENV-VAULT-2) 解密: 密碼與 device token
└── watcher.py   # mtime polling 重新載入 + callback
tests/fixtures/  # 由 gosdk 產生的 vault 與 token, 驗證跨語言相容
```

## 關鍵決策

- `行為對齊 gosdk/config`: 優先權, 搜尋路徑, env 命名, vault 格式與 gosdk 一致; gosdk 是規格的 owner, 本 repo 跟隨.
- `vault 只讀`: 寫入與發 token 留在 gosdk CLI, 避免兩份加密實作都要維護寫入路徑.
- `watcher 用 polling`: 不引入 watchdog 依賴.
