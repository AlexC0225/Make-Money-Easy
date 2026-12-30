# Docker 啟動與維護

在專案根目錄操作 [docker-compose.yml](../../docker-compose.yml)。本機開發環境包含四個常駐服務。首次啟動前先打開 Docker Desktop。

## 啟動與檢查

```powershell
docker compose config --quiet
docker compose up --build -d --wait
docker compose ps
docker compose logs --tail=100 scheduler
```

| 服務 | 用途 | 如何確認 |
| --- | --- | --- |
| `frontend` | React 與 Vite 開發伺服器 | [資產總覽](http://127.0.0.1:5173/investments)可開啟 |
| `backend` | FastAPI 與 Uvicorn | [健康檢查](http://127.0.0.1:8000/health)回傳 `status=ok`，可瀏覽 [API 文件](http://127.0.0.1:8000/docs) |
| `scheduler` | 同步行情、模擬策略與每日研究 | 啟動日誌包含 `Scheduler started` 和已登錄工作 |
| `postgres` | PostgreSQL 開發資料庫 | `docker compose ps` 顯示 `healthy` |

服務僅綁定本機。請從前端進入應用程式，使用同源代理存取 API。調整存取範圍前，先閱讀[本機單人模式](local-mode.md)及[共用部署需求](member-administration.md)。直接在主機執行時可在 `.env` 設定 `MME_DATABASE_URL=sqlite:///./data/app.db`。Compose 預設使用自己的 PostgreSQL，兩者資料分開。

## 更新與重新啟動

先檢查[同步與回測工作](operational-jobs.md)。待回填、匯入與回測結束後再重建容器。以下操作保留 PostgreSQL 及現有資料卷。

```powershell
docker compose config --quiet
docker compose build backend scheduler frontend
docker compose up -d --wait postgres
docker compose up -d --wait --no-deps --force-recreate backend scheduler frontend
docker compose ps
docker compose logs --tail=100 scheduler
```

只想暫停運作時執行 `docker compose stop`。要移除容器並保留資料卷可用 `docker compose down`，請勿加上刪除資料卷的參數。重啟後回到上表核對四個服務，確認資產來源日期與最新一批選股時間。

## 行情與資產更新

[上市日線](listed-history.md)會在排程啟動後分批回填。台北時間每天 21:30 保存公開報表，本機單人模式於 21:40 更新[五路選股與驗證](../guides/selection.md)。在專案根目錄執行 `python -m scripts.selection CCC` 可檢視結果。加上 `--refresh` 可更新公開來源，加上 `--validate` 可用本機存檔重算。

[試算表資產](../guides/personal-assets.md)有獨立的匯入流程。確認最新持股時要檢查最後成功匯入時間。行情更新、選股驗證及資產匯入都不會自動要求 ChatGPT 整理個股。

## 資料放在哪裡

| 位置 | 保存內容 |
| --- | --- |
| `postgres_data` 資料卷 | PostgreSQL 資料，包括研究、回測與模擬交易 |
| `data/private/` | 私人資產快照、股數紀錄、持有計畫及研究快取 |
| `data/research_archive/` | 證交所公開報表、選股結果與驗證紀錄 |
| `data/logs/` | 工作日誌 |
| `local_proxy` 資料卷 | Vite 代理與 API 共用的本機驗證檔，前端容器唯讀掛載 |
| `chatgpt_session` 資料卷 | [ChatGPT 連線工具](../guides/chatgpt-research.md)與後端使用的登入憑證 |

API 和排程將主機的 `data/` 掛載到容器 `/app/data`。這些目錄排除於映像建置之外。備份 PostgreSQL 時不會包含主機的私人資產快照，搬移環境前請分別備份並妥善保管。請勿將資料目錄、授權檔或本機環境設定一併提交 Git。
