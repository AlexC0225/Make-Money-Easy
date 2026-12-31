# Make Money Easy 文件索引

第一次使用可從[啟動步驟](../README.md)開始。遇到持股或行情與預期不符，請先分辨是哪一種資料。

| 遇到的問題 | 先查什麼 |
| --- | --- |
| 試算表已更新，畫面仍有舊股數 | [資產匯入與股數紀錄](guides/personal-assets.md)，比對帳戶、來源時間、最後成功匯入時間 |
| 收盤日不符、標的缺少回測資料 | [上市日線維護](operations/listed-history.md)、[收盤日線判定](reference/market-data/daily-data-readiness.md) |
| 想知道為何入選、是否有足夠驗證 | [今日機會](guides/selection.md)、[排行門檻與公式](guides/selection-rules.md) |
| 回測和今天看到的機會是同一套條件嗎 | [回測可信度與日常決策審查](design/specs/backtest-review.md) |
| 無法啟動、原本的帳戶資料不見 | [Docker 服務與磁碟區](operations/docker.md)、[本機模式](operations/local-mode.md)、[資料庫升級](operations/database-migrations.md) |

要找程式碼、舊檔案位置或對應測試，可從[專案結構與維護入口](design/project-layout.md)開始。

## 操作手冊

- [日常使用與模擬交易](guides/workspace.md)說明選股、回測、記錄決策和原有技術策略的操作順序。
- [試算表資產](guides/personal-assets.md)說明 CCC、YA 的分帳計算、匯入驗證和股數變動。
- [持股研究](guides/investment-analysis.md)說明如何記錄持有理由、追蹤風險，以及[何時使用 ChatGPT](guides/chatgpt-research.md)。
- [市場盤後與今日機會](guides/selection.md)說明如何檢查持股、事件與入選理由。[選股規則](guides/selection-rules.md)列出每套規則的門檻、風險與限制。
- [逐日策略驗證](guides/strategy-validation.md)重建資金和部位變化。[技術分析與退出條件](guides/technical-review.md)列出技術策略的進出場規則。
- [美股個股研究](guides/us-research.md)說明資料來源、匯入與回測假設。常用詞可查[領域詞彙](reference/glossary.md)。

## 部署與維護

| 工作 | 文件 |
| --- | --- |
| 開發環境 | [容器啟停與健康檢查](operations/docker.md)、[本機單人模式](operations/local-mode.md)、[瀏覽器驗收](../tests/browser/README.md) |
| 帳戶與權限 | [登入與密碼初始化](operations/authentication.md)、[固定成員與共用部署](operations/member-administration.md)、[成員資料歸屬](operations/member-portfolio-ownership.md) |
| 資料與排程 | [上市行情回填](operations/listed-history.md)、[同步與策略任務](operations/operational-jobs.md)、[資料庫升級與備份](operations/database-migrations.md) |

## 技術參考

這些文件供核對資料來源、交易計算與版本行為。三套規則共用條件，逐日選股和個股回測各自保存驗證結果。

- **行情**　[收盤資料就緒條件](reference/market-data/daily-data-readiness.md) · [報價時效](reference/market-data/quote-freshness.md) · [分鐘資料來源研究](reference/market-data/minute-data-source-research.md) · [分鐘資料預檢](reference/market-data/minute-data-preflight.md) · [分鐘行情覆蓋](reference/market-data/minute-history.md)
- **原有候選研究**　[候選來源](reference/research/candidate-research.md) · [排名](reference/research/candidate-ranking.md) · [銜接回測](reference/research/candidate-to-backtest.md) · [收盤與盤中](reference/research/research-contexts.md) · [市場與持倉訊號](reference/research/signal-context.md) · [讀取與快取](reference/research/query-states.md)
- **回測**　[投入本金與期間](reference/backtests/backtest-planning.md) · [資料預檢](reference/backtests/backtest-data-preflight.md) · [實驗快照](reference/backtests/backtest-experiments.md) · [背景任務](reference/backtests/backtest-jobs.md) · [所有權](reference/backtests/backtest-ownership.md) · [績效計算](reference/backtests/backtest-performance.md) · [比較與基準](reference/backtests/backtest-comparison.md)
- **模擬交易**　[策略設定與版本](reference/paper-trading/automation-settings.md) · [按排名執行](reference/paper-trading/ranked-paper-execution.md) · [既有持倉監控](reference/paper-trading/holding-monitoring.md) · [原子委託](reference/paper-trading/atomic-paper-orders.md) · [重送與並行保護](reference/paper-trading/paper-execution-identity.md)

## 設計與歷史紀錄

- [前端逐頁驗收](design/specs/frontend-quality-audit.md)按實際操作列出各頁問題、修正與回歸測試。
- [日常投資工作流程與產品審查](design/specs/daily-investment-workflow.md)整理第一階段的目標、現有斷點、條件式進出場與模擬部位範例，以及早晚使用的驗收案例。

- 架構決策涵蓋[共用成交與帳本](design/adr/0001-modular-monolith-and-shared-execution.md)、[共用行情與私人持倉](design/adr/0002-shared-market-private-member-context.md)及[候選資格與個人排除](design/adr/0003-shared-qualification-private-exclusions.md)。
- 設計規格包含[股票研究平台](design/specs/stock-research-platform.md)與[研究工作臺整合](design/specs/research-workspace-consolidation.md)。[互動原型](mockups/)使用示意資料，供比對已討論的設計。
- [議題管理](agents/issue-tracker.md)和[標籤](agents/triage-labels.md)說明如何維護開發紀錄。[早期提案](archive/ticket-drafts/stock-research-platform/README.md)保留原始票單與發布對照。
- [架構審查](archive/architecture-review.md)、[實作進度](archive/implementation-progress.md)、[研究工作臺驗收](archive/research-workspace-validation.md)及[特定日期的行情同步](archive/data-sync-2026-11-03.md)反映各自記錄時點。查詢現行功能請以操作手冊及對應版本程式為準。
