# 固定成員管理與共用部署

管理者登入後可從「成員管理」新增、啟用或停用固定成員。沒有公開註冊，也沒有透過此入口升級管理者、修改他人本金、重設持倉或讀取研究結果的功能。清單只回傳帳號、電子郵件、角色、啟用狀態與建立時間。

新增成員時設定 15–128 字元的獨立初始密碼，透過私密管道交付；新增成功後表單清空密碼。預設模擬本金為 1,000,000 元，成員可在自己的工作區設定調整。帳號與電子郵件使用同一登入識別範圍，新增及工作區改名皆拒絕與其他成員衝突。

停用會在同一交易內撤銷所有會話並暫停已啟用的策略計畫，保留原參數、帳本與研究紀錄；計畫版本遞增，舊設定表單不能覆蓋停用。重新啟用不恢復舊 cookie，也不自動恢復策略計畫。成員重新登入後自行恢復計畫。排程選取條件也排除停用成員。已開始的交易仍可能完成；並行交易與重複執行由 #25 交付更完整的序列化驗證。

管理者帳號不能從此畫面停用。忘記密碼時，具有主機操作權的管理者在互動終端執行 `python -m backend.manage set-password --login <帳號或電子郵件>`，密碼不經命令列參數。一般成員的角色與停用狀態保持不變；第一位工作區擁有者可依既有恢復流程重新取得管理登入。主機／資料庫操作者本來就具有底層存取權，此能力與應用程式內的管理角色不同。

## API 與授權矩陣

所有修改要求既有 `X-MME-Request: 1` 與可信來源檢查；API 回應禁止快取。

| 範圍 | 成員本人 | 另一位成員（含管理者） | 未登入／已登出／已停用 | 驗證 |
| --- | --- | --- | --- | --- |
| `/users/me`、`singleton`、`/{id}` | 只讀本人 | 指定他人 ID 回 404 | 401 | sessions、member_portfolio、authorization_matrix |
| portfolio 摘要、持倉、訂單、成交、bootstrap | 讀寫本人 | 指定他人 ID 回 404，資料不變 | 401 | member_portfolio |
| watchlist 清單、新增、刪除 | 讀寫本人 | 指定他人 ID 回 404 | 401 | member_portfolio |
| automation 設定 GET／PUT、手動執行 | 只作用本人 | 他人設定回 404；執行身分來自會話 | 401 | member_portfolio |
| backtests 建立、列表、詳細 | 只存取本人 | 詳細／偽造建立者回 404；列表不含他人 | 401 | member_backtests |
| personal signals、個人策略分析 | 只存取本人 | 個人列表不受傳入 user_id 改變；偽造分析者回 404 | 401 | signal_ownership |
| market signals、行情、策略目錄 | 已授權成員共用 | 共用市場分析不含私人組合 | 401 | signal_ownership、authorization_matrix |
| sync targets | 本人持倉與自選 | 他人 ID 回 404 | 401 | member_portfolio |
| stocks sync、jobs sync 與進度 | 僅管理者 | 一般成員 403；管理者也不能指定他人的同步目標 | 401 | sessions、member_portfolio、authorization_matrix |
| members GET／POST／PATCH | 僅管理者管理資格 | 一般成員 403，沒有他人帳本入口 | 401 | member_administration、authorization_matrix、瀏覽器流程 |

`tests/accounts/test_authorization_matrix.py` 以 HTTP 方法與路徑核對 OpenAPI 和實際路由權限。受保護的 109 項操作包括 75 項成員、22 項本機限定、9 項管理及 3 項限密碼模式的成員管理。登入、登出另測。每次增加端點時，請更新對應分類並以合成資料驗證資料歸屬。

清單核對與逐項呼叫分開執行。匿名、使用已登出的 Cookie 及帳號停用後的 Cookie 都應收到 401。一般成員嘗試 12 項管理操作應收到 403。一般成員和管理者以密碼登入後，嘗試 22 項本機限定操作都應收到 403。

## 正式共用模式的啟用順序

`MME_SHARED_DEPLOYMENT` 預設為 `false`。本票不改動實際工作區資料、密碼或部署環境。現有 docker-compose 是開發配置，不能直接當作正式共用部署。

1. 在獨立 PostgreSQL 測試環境執行下述副本演練與雙成員驗收。實際升級前，另將實際工作區備份還原到隔離環境，核對成員、帳本及研究資料；沒有歸屬證據的回測保持隔離，不能批次假定為第一位成員所有。
2. 完成規格階段 B 的其餘發布門檻（含 #16、#18–#20、#25），保留成功的測試紀錄及可回復備份；#15 通過不代表全部共用部署門檻完成。
3. 正式環境使用 PostgreSQL、關閉 debug，透過 HTTPS 反向代理提供前後端同源服務。僅設定確切 HTTPS origin，保留 Secure cookie；資料庫不公開，API／排程使用正確資料庫與最少必要操作權限，避免重複啟動排程。
4. 完成前述驗收後才設定 `MME_SHARED_DEPLOYMENT=true`。啟動檢查會拒絕 SQLite、debug、非 Secure cookie、非 HTTPS／萬用字元 origin。這些檢查只驗證配置，不能替代資料副本與完整階段 B 的驗收證據。

範例正式配置（資料庫連線透過部署環境的秘密設定注入）：

```dotenv
MME_SHARED_DEPLOYMENT=true
MME_ENV=production
MME_DEBUG=false
MME_SESSION_COOKIE_SECURE=true
MME_CORS_ORIGINS=["https://research.example.com"]
MME_SCHEDULER_ENABLED=false
```

## 可重現驗收

設定 `MME_TEST_POSTGRES_URL` 指向獨立測試用 PostgreSQL；測試帳號需能建立 schema 與測試資料庫。將相容版本的 `pg_dump`／`pg_restore` 加入 PATH，Windows 亦可用 `MME_PG_BIN` 指定安裝的 bin 目錄。不要使用正式資料庫作為測試目標。

```powershell
python -m pytest tests/accounts/test_shared_deployment_migration.py tests/accounts/test_shared_deployment_configuration.py tests/accounts/test_authorization_matrix.py tests/accounts/test_member_administration.py tests/portfolio/test_member_portfolio.py tests/backtests/test_member_backtests.py tests/research/test_signal_ownership.py
```

副本案例使用合成的實際 API 成交與自選紀錄，`pg_dump` 只備份該案例的隔離 schema，再 `pg_restore` 至 UUID 命名的獨立資料庫；僅在副本重建舊所有權／角色欄位狀態後升級。驗證原有帳本、確認歸屬與未知歸屬回測、未知舊訊號、多成員登入與隔離、停用及重新啟用、重複升級，再以 HTTPS 測試客戶端啟動共用模式。結束後刪除該測試副本，原來源的 API 數值與成員數保持不變。這項合成資料演練不等於已驗證實際使用者備份。

瀏覽器驗收沿用 `tests/browser/README.md` 的環境設定，執行 `tests/browser/accounts/test_member_administration_browser.py`；涵蓋管理者新增／啟停成員、密碼欄位清空、一般成員看不到管理入口，以及停用後重新載入必須登入。
