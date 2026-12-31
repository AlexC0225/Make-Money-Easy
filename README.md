# Make Money Easy

用同一個本機工作區檢查台美股持倉、現金配置和股數變化，研究台股選股規則與美股個股。交易功能僅供模擬，未串接券商。

## 啟動

開啟 Docker Desktop，在專案根目錄執行以下指令。

```powershell
docker compose up --build -d --wait
```

開啟[資產總覽](http://127.0.0.1:5173/investments)。預設採[本機單人模式](docs/operations/local-mode.md)，這台電腦上的其他人和程式也能使用本機入口，請勿轉發連接埠。啟動後會自動補齊上市、上櫃股票與台幣 ETF 的日線，可在[資料範圍](http://127.0.0.1:5173/research?view=coverage)查看收錄筆數與連續有效日數。

## 常用入口

| 操作 | 開啟畫面 | 說明 |
| --- | --- | --- |
| 比對 CCC 和 YA 的持股與現金 | [資產總覽](http://127.0.0.1:5173/investments) | [持有理由與風險](docs/guides/investment-analysis.md) |
| 核對相鄰快照間的股數變化 | [股數紀錄](http://127.0.0.1:5173/investments?view=history) | [試算表同步與股數計算](docs/guides/personal-assets.md) |
| 核對台股漲跌、產業、事件與美股異動 | [市場盤後](http://127.0.0.1:5173/research?view=market) | [資料涵蓋範圍](docs/guides/selection.md) |
| 查一家公司的月營收、走勢與公告 | [個股研究 · 基本面](http://127.0.0.1:5173/research?view=revenue) | [個股判讀](docs/guides/technical-review.md) |
| 查看量價和事件線索、試算部位 | [今日機會](http://127.0.0.1:5173/research?view=candidates) | [試算與驗證的差別](docs/guides/selection.md#試算與驗證的差別) |
| 核對過去追蹤或略過的理由 | [關注與決策](http://127.0.0.1:5173/research?view=watchlist) | [追蹤與略過](docs/guides/selection.md#追蹤與略過) |
| 確認已收哪些台股、哪些能分析 | [資料範圍](http://127.0.0.1:5173/research?view=coverage) | [三套規則與資料門檻](docs/guides/selection-rules.md) |
| 以帳戶現金做逐日選股或個股回測 | [策略驗證](http://127.0.0.1:5173/research?view=validation) | [如何讀懂驗證結果](docs/guides/strategy-validation.md) |
| 研究美股行情與策略 | [美股研究](http://127.0.0.1:5173/research?view=us) | [交易成本與資料限制](docs/guides/us-research.md) |

資產頁顯示最近一次成功匯入的資料。持股和試算表對不上時，先核對來源時間及[同步方式](docs/guides/personal-assets.md)。需要整理一家公司時，可手動使用 [ChatGPT](docs/guides/chatgpt-research.md) 讀取公開資料。

## 專案導覽

[程式與測試對照表](docs/design/project-layout.md)列出各功能位置、舊檔案對應的新路徑及開發指令。

| 目錄 | 用途 |
| --- | --- |
| [backend/](backend/) | FastAPI、資料存取、研究計算、排程和外部整合 |
| [frontend/](frontend/) | React 介面與 Vite 開發環境 |
| [scripts/](scripts/) | 資產匯入、選股驗證與服務命令 |
| [tests/](tests/) | 自動化測試與瀏覽器驗收 |
| [docs/](docs/README.md) | 操作手冊、技術參考、部署與歷史決策 |
| `data/` | 本機私有快照、行情存檔與日誌，保留在電腦上 |

[完整文件索引](docs/README.md) · [Docker 維護](docs/operations/docker.md) · [本機 API 文件](http://127.0.0.1:8000/docs) · [資料庫升級](docs/operations/database-migrations.md)
