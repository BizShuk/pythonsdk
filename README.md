# pythonsdk

平台工作區的 Python 共用函式庫. 目前提供 `pythonsdk.config`: 與 [gosdk/config](https://github.com/bizshuk/gosdk/tree/master/config) 相同的分層設定載入, 讓 Python 服務與 Go 服務讀同一組設定檔.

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

## 開發

```bash
pnpm run run:setup && pnpm test
```
