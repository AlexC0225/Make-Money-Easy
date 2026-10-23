# 瀏覽器整合測試

測試會啟動真正的 FastAPI、Vite 與瀏覽器，使用 pytest 的暫存 SQLite 資料庫及固定歷史行情，不改動開發資料庫，也不以替身取代策略或帳本。

準備 Python 與前端依賴：

```powershell
python -m pip install -e '.[dev,browser]'
npm --prefix frontend ci
python -m playwright install chromium
```

執行：

```powershell
$env:MME_RUN_BROWSER_TESTS = '1'
python -m pytest tests/browser -q
```

Node.js 必須在 PATH，或透過 `MME_NODE` 指定執行檔。可設定 `MME_BROWSER_CHANNEL=msedge` 使用已安裝的 Edge，此時不必另下載 Chromium。未啟用 `MME_RUN_BROWSER_TESTS` 時，一般測試套件會略過瀏覽器案例。
