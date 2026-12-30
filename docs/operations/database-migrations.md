# 工作區資料庫升級

API 與排程啟動都透過 `create_db_and_tables` 執行有版本的增量升級，已套用版本記錄於 `schema_revisions`。SQLite 使用寫入鎖，PostgreSQL 使用交易 advisory lock，避免 API 與排程同時升級同一資料庫。程式遇到較新且不認識的版本會停止，避免舊版程式誤用新結構。

- `0001_existing_automation_columns`：接續原本的自動化設定欄位補齊，保留既有值。
- `0002_daily_trading_status`：在每一歷史行情日保存可選的交易狀態；既有資料保留 `NULL`，表示來源沒有提供，不能用股票目前的上市狀態回填。

`HistoricalPriceRead.trading_status` 可為 `tradable`、`suspended`、`not_tradable`、`delisted` 或未提供。同步時只以明確來源狀態更新；沒有提供狀態的價格刷新不會抹除已知狀態。來源提供的狀態代表該歷史交易日，不能將今天的狀態套用到過去。

目前來源尚未保證涵蓋所有停牌、漲跌停及成交容量；回測的政策快照與畫面會揭露這個限制。零量、缺量、缺價與明確不可交易的日期會拒絕成交。

之後的結構變更必須追加版本，不改寫已發布版本。遷移不重算既有帳本／回測結果。正式環境部署前應先備份資料庫並在副本啟動新版本驗證；降版請使用對應版本的備份。

驗證：API 測試以既有行情和回測資料建立舊結構，連續啟動兩次後仍可讀取原結果並執行新回測。此自動化案例目前使用 SQLite；PostgreSQL 升級路徑尚未在本工作階段實機驗證。

新增 `0003_daily_source_fetched_at`：為日線資料保存來源抓取時間，既有列維持 null，須重新同步才能作為已確認的可執行分析資料。UTC 儲存與既有資料相容政策見 [資料就緒](../reference/market-data/daily-data-readiness.md)。SQLite 舊 schema 升級已由 API 案例驗證；PostgreSQL 尚未實機驗證。

`0004_quote_provenance` 與 `0005_order_quote_evidence` 增加報價與訂單證據 JSON，舊資料保持 null。`0006_nullable_quote_time` 允許來源時間未知，避免以現在冒充價格時間。SQLite 在遷移交易內複製報價子表全部欄位、資料與索引後更換表；PostgreSQL 直接移除 NOT NULL。SQLite 舊價格讀取與升級後未知時間寫入已由 API 驗證。欄位與政策見 [報價時效](../reference/market-data/quote-freshness.md)。

`0007_order_rejection` 新增 nullable 的拒單代碼與說明。舊委託不改寫狀態、成交股數或均價，不補造歷史拒單；SQLite 升級案例透過委託 API 確認原成交保留。交易邊界見 [模擬委託原子性](../reference/paper-trading/atomic-paper-orders.md)。

`0008_position_assessment` 為持倉新增 nullable 的最近自動化評估 JSON，舊持倉保留原數量與成本，評估維持 null。SQLite 升級已由持倉 API 驗證。語意見 [持倉監控](../reference/paper-trading/holding-monitoring.md)。

`0009_automation_version` 為既有策略設定加入整數版本 1，保留其他值；後續儲存以版本條件更新。舊客戶端須先讀取 version 並以 expected_version 送出更新。SQLite 升級由 API 驗證，契約見 [策略設定](../reference/paper-trading/automation-settings.md)。

`0010_verified_sessions` 建立伺服器會話；`0011_member_admin_role` 新增明確管理角色（預設 false）；`0012_login_throttle` 加入失敗次數與暫時鎖定期限。既有無密碼憑證不再接受；管理者須於互動終端初始化密碼，不刪除帳本。SQLite 舊庫副本已透過 API 驗證原使用者、帳戶、持倉、委託、成交、自選股及設定保留，重複升級亦同。操作見 [登入與憑證初始化](authentication.md)。

`0013_member_login_enabled` 為登入新增明確啟用旗標，預設 false；只有原第一位且已設 scrypt 憑證的成員會在升級時保留啟用。SQLite 與 PostgreSQL 17.11 都已透過 API 驗證財務資料保留及其他舊列未被自動啟用。所有權與測試方式見 [個人自選股與交易資料](member-portfolio-ownership.md)。

`0014_backtest_owner` 加入回測擁有者、歸屬證據與索引，舊結果保持未知並在 API 隔離，不預設指派給管理者。只有本機操作員確認來源後才可明確恢復歸屬，原始數值不變。SQLite 與 PostgreSQL 遷移及 SQLite 舊庫副本已透過 API 驗證；操作方式見 [個人回測所有權](../reference/backtests/backtest-ownership.md)。

`0015_signal_context` 保存市場／個人範圍、成員擁有者、組合脈絡、策略版本、分析情境與批次。舊欄位缺少證據時保留 null，所有列表隔離，重新分析後建立新紀錄；不從舊持倉訊號推定市場判斷。SQLite／PostgreSQL 已驗證舊結構升級與重複啟動，詳見 [訊號脈絡](../reference/research/signal-context.md)。

第 15 票沒有新增 schema；沿用角色、會話、啟用狀態與設定版本。另完成 PostgreSQL 17.11 `pg_dump`／`pg_restore` 合成資料副本演練，在副本重建舊角色、登入啟用、回測所有權及訊號脈絡結構後升級，核對帳本與研究隔離、多成員管理及重複升級；來源資料不變。此證據不取代正式資料的部署前備份驗收，步驟與環境見 [成員管理與共用部署](member-administration.md)。

`0016_backtest_experiments` 新增 nullable 的完整實驗 JSON 與來源結果外鍵。既有結果維持 null，不以現行條件回填。SQLite／PostgreSQL 舊結構重複升級已透過 API 驗證原結果不變、無快照不能重跑；語意與限制見 [回測實驗](../reference/backtests/backtest-experiments.md)。

`0017_backtest_jobs` 建立回測任務表，保存擁有者、完整實驗快照、排隊／執行／成功／失敗狀態、時間與結果外鍵。既有回測不補造任務。單次執行與中斷處理見 [回測背景任務](../reference/backtests/backtest-jobs.md)。

`0018_backtest_job_idempotency` 新增 nullable 提交識別、條件指紋及來源任務外鍵，並建立 `(owner_id, submission_key)` 唯一索引。舊任務維持 null，不臆測提交意圖，原快照與狀態保留；SQLite／PostgreSQL 舊表與重複升級經任務 API、實際 worker 驗證可繼續執行。

`0019_sync_jobs` 建立持久同步進度表，保存狀態、程序角色及逐檔結果，取代程序內記憶體。`0020_automation_jobs` 建立成員擁有的策略任務表，每檔結果與帳本同交易提交。新程序重複啟動可讀回完成紀錄，原 running 任務明確結束為失敗。舊記憶體進度及文字日誌沒有可驗證的任務來源，不補造歷史。契約見 [同步與策略任務](operational-jobs.md)。

`0021_candidate_batches` 建立共同市場研究批次，保存策略與行情快照、原始結果及股票池。舊市場／個人訊號不回填為候選批次，不推定缺失的行情證據。新批次與對應市場訊號同交易提交，詳見 [股票候選研究](../reference/research/candidate-research.md)。
