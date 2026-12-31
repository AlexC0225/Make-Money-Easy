# 專案結構與維護入口

根目錄保留 README、Compose、Python 專案設定、環境範例與代理指引。應用程式、命令、測試、文件各有固定位置。從 [README](../../README.md) 找操作入口，從[文件索引](../README.md)找功能的設計和驗收方式。

```text
Make-Money-Easy/
├─ backend/
│  ├─ api/routes/           HTTP 請求與權限檢查
│  ├─ schemas/              請求和回應格式
│  ├─ services/             依業務功能分類的運算與流程
│  ├─ strategies/           進出場條件與指標
│  ├─ integrations/         Google Sheets 與 ChatGPT 串接
│  ├─ jobs/                 排程與背景工作
│  ├─ db/                   資料模型、查詢、升級與連線
│  ├─ core/                 資料路徑、檔案寫入及共用成交規則
│  └─ utils/                通用計算
├─ frontend/src/
│  ├─ workspace/            主導覽、跨功能頁面與瀏覽器標題
│  ├─ features/             每個功能的畫面、樣式、型別與操作
│  ├─ api/                  HTTP 用戶端和共用契約
│  └─ shared/               共用控制項及使用者狀態
├─ scripts/                 本機匯入、資料維護、啟動及驗證指令
├─ tests/                   各功能的程式測試，browser/ 放瀏覽器案例
├─ docs/                    操作手冊、技術參考、維運、設計和歷史紀錄
├─ data/                    僅本機使用的持久資料
└─ .scratch/                可重建的本機驗證與開發暫存
```

## 從一個問題找到對應程式

| 要改的內容 | 後端入口 | 前端入口 | 驗收入口 |
| --- | --- | --- | --- |
| 持股、現金與股數變化 | [portfolio](../../backend/services/portfolio/) | [portfolio](../../frontend/src/features/portfolio/) | [portfolio](../../tests/portfolio/) |
| 公司資料與持有理由 | [evidence](../../backend/services/evidence/) | [holdings](../../frontend/src/features/holdings/) | [evidence](../../tests/evidence/) |
| 今日機會、優先順序與驗證 | [selection](../../backend/services/selection/) | [selection](../../frontend/src/features/selection/) | [selection](../../tests/selection/) |
| 行情、交易日曆及分鐘資料 | [market](../../backend/services/market/)、[intraday](../../backend/services/intraday/) | [market](../../frontend/src/features/market/)、[intraday](../../frontend/src/features/intraday/) | [market](../../tests/market/) |
| 策略、技術研究與排名 | [research](../../backend/services/research/)、[strategies](../../backend/strategies/) | [strategies](../../frontend/src/features/strategies/) | [research](../../tests/research/) |
| 回測與成交模擬 | [backtests](../../backend/services/backtests/)、[trading](../../backend/services/trading/) | [backtests](../../frontend/src/features/backtests/)、[trading](../../frontend/src/features/trading/) | [backtests](../../tests/backtests/)、[trading](../../tests/trading/) |
| 帳戶、權限、工作狀態 | [accounts](../../backend/services/accounts/)、[operations](../../backend/services/operations/) | [settings](../../frontend/src/features/settings/) | [accounts](../../tests/accounts/)、[operations](../../tests/operations/) |

## 兩條獨立的資料路徑

**試算表同步**由 Windows 工作排程器執行 [sync_personal_assets](../../scripts/sync_personal_assets.py)。[Google Sheets 連接器](../../backend/integrations/google_sheets.py)只讀取指定範圍，交由 [personal_assets](../../backend/services/portfolio/personal_assets.py) 驗證並保存兩個帳戶。資產頁透過本機 API 讀取最近一次成功快照。雲端授權、工作排程與私人資料不隨 Git 移轉。

**公開市場研究**由 Docker 的 [scheduler](../../backend/jobs/scheduler.py) 擷取報表與驗證策略。只有手動要求單檔研究時才呼叫 [ChatGPT](../../backend/integrations/chatgpt/)。Docker 以唯讀方式掛載後端程式及腳本，資料寫入 `data/` 與原有磁碟區。共用的本機持久資料路徑由 [paths.py](../../backend/core/paths.py) 定義，變更程式所在目錄時請核對讀取的是同一份快照。

## 舊路徑與開發指令

| 舊位置 | 目前位置 |
| --- | --- |
| `app/main.py` | [backend/main.py](../../backend/main.py)，啟動點為 `backend.main:app` |
| `app/services/*.py` | [backend/services/](../../backend/services/) 內的功能目錄 |
| `mme_chatgpt/login.py`、`inference.py` | [login.py](../../backend/integrations/chatgpt/login.py)、[inference.py](../../backend/integrations/chatgpt/inference.py) |
| 根目錄的 Dockerfile 與 requirements.txt | [後端 Dockerfile](../../backend/Dockerfile)、[後端依賴](../../backend/requirements.txt) |
| 根目錄的 DOCKER.md、GLOSSARY.md | [Docker 維護](../operations/docker.md)、[名詞表](../reference/glossary.md) |
| `frontend/src/components`、`pages`、`lib` | [features](../../frontend/src/features/)、[workspace](../../frontend/src/workspace/)、[shared](../../frontend/src/shared/) |

在專案根目錄執行以下指令。瀏覽器測試需另依[測試環境說明](../../tests/browser/README.md)啟動。

```powershell
python -m pip install -e '.[dev,browser]'
python -m pytest tests/portfolio tests/evidence tests/selection
npm --prefix frontend run lint
npm --prefix frontend run build
docker compose config --quiet
```

修改功能後檢查同領域測試與受影響的呼叫端，依 [agent.md](../../agent.md) 主動完成改善、重啟與驗收。需要探索設計時可參考 [mockups](../mockups/) 的獨立示意畫面。
