# 工作區登入與憑證初始化

本頁適用於需要密碼登入的工作區。預設的[本機單人模式](local-mode.md)另有本機入口。多成員工作區使用本機密碼與伺服器工作階段，分開保存各成員的資產與研究。管理者可從[成員管理](member-administration.md)新增或停用帳戶。沒有公開註冊，正式共用部署仍須通過完整階段 B 門檻。相關設計見[第 11 至 15 票](../archive/ticket-drafts/stock-research-platform/README.md)。

## 哪些驗證適用於本機

本機預設免登入。測試分兩組進行，避免把共用工作區的密碼流程當成本機使用步驟。

- 本機直接連線與容器代理都測試無 Cookie 開啟資產總覽、保留原帳戶及隱藏成員管理。另測試資料庫有多位成員、帳號停用或鎖定時，系統不代選帳戶。
- 密碼與角色測試使用隔離資料庫。`tests/conftest.py` 在一般測試中關閉本機自動存取，才能驗證匿名、已登出、已停用及跨帳戶請求會被拒絕。測試不會改動使用者的部署設定。

## 管理者操作

先備份資料庫，在副本驗證升級；不要刪除帳本重新建立使用者。在專案目錄、使用正式部署相同的 `MME_DATABASE_URL`，於互動終端執行：

```powershell
# 既有成員：設定新密碼，保留 user_id、帳戶、持倉及交易紀錄
python -m backend.manage set-password --login 原本帳號或Email

# 只有空資料庫才使用：建立第一位工作區管理者
python -m backend.manage create-owner --username owner --email owner@example.com
```

兩次隱藏輸入相同的 15–128 字元密碼。指令不接受命令列密碼、環境變數密碼或 stdin 密碼，避免留在歷史、程序參數或意外回顯。`set-password` 同時撤銷此成員全部會話並清除登入鎖定；適用首次初始化與忘記密碼恢復。沒有修改此工作階段實際使用者的密碼，也沒有建立共用預設密碼。

既有 SHA-256／passwordless 欄位不被接受為有效憑證，也不自動轉換成可猜測的新密碼。原本第一位成員經管理指令初始化後明確取得 `is_admin`；其他既有列不自動取得權限。`create-owner` 仍只可用於空工作區；新增後續成員使用管理畫面。`set-password` 可恢復一般成員密碼，但保留其角色與停用狀態。

## 會話與權限

- 密碼以隨機 16-byte salt 與 scrypt（N=2^17、r=8、p=1）保存；使用固定時間摘要比對。參數依 [OWASP 密碼儲存指引](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)。
- 會話為隨機 32-byte opaque token；資料庫只存 token 的 SHA-256 摘要、成員及到期時間。預設 8 小時絕對期限，可用 `MME_SESSION_MAX_AGE_SECONDS` 設為 60–86400 秒。每次登入產生新 token，舊瀏覽器 token 失效；登出刪除伺服器會話。
- Cookie 為 HttpOnly、SameSite=Strict、Path=/，預設 Secure。正式部署須用 HTTPS。僅本機 HTTP 開發可在 `.env` 明確設 `MME_SESSION_COOKIE_SECURE=false`；此設定不可沿用到公開部署。依 [OWASP 會話指引](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)。
- 在密碼模式中，業務 API 先驗證會話，`/users/me` 提供目前身分。`/users/singleton` 保留為已登入成員的相容入口。即使以管理者密碼登入，也無法存取限本機的個人資產及研究。
- 所有非讀取 API（含登入、登出）必須帶 `X-MME-Request: 1`。提供 Origin 時必須符合目前 origin 或明確 CORS 清單；瀏覽器跨站不能透過簡單表單偽造此標頭。部署時設定實際前端 origin，勿開放任意 origin。
- 管理／批次同步及同步進度要求 `is_admin`；單股票明確同步亦同。第 12 票將網頁的手動自動化限定為本人成員計畫，同步標的預覽也只讀本人的個人脈絡；全工作區自動化僅供內部排程。讀取歷史／報價所需的資料補取仍為已登入成員的讀取能力。
- 同一已知帳號連續 5 次密碼失敗，暫停登入 15 分鐘；帳號與 Email 共用計數。成功登入清除計數。登入與密碼重設以資料庫鎖序列化，避免重設後又簽發舊密碼會話。單一工作區的低頻憑證操作可接受這個鎖範圍；業務讀取不持有此鎖。
- API 回應設 `Cache-Control: no-store`。前端啟動時向伺服器驗證身分，不以 localStorage 作為登入依據；登出或業務 API 回傳 401 時清除 QueryClient、身分與同步暫存，卸載個人畫面。登出網路失敗會顯示錯誤，不宣稱撤銷成功。

## 遷移與驗證

`0010_verified_sessions` 建立會話基線；`0011_member_admin_role` 新增預設 false 的管理角色；`0012_login_throttle` 保存失敗次數及鎖定期限。沿用有版本、交易內的遷移器，不重設財務資料。

API 驗證錯誤密碼、未知／過期／撤銷會話、舊 passwordless 拒絕、初始化與重設、管理權限、跨站操作、登入冷卻及 Cookie／快取設定。SQLite 升級案例以真實成交後的資料庫製作舊結構副本，初始化憑證後透過 API 比對使用者、帳戶、持倉、委託、成交、自選股與設定，重複升級仍保留；原資料庫也再讀取比對。PostgreSQL 17.11 已驗證登入、撤銷、多成員隔離，並完成第 15 票合成資料的備份／還原副本演練；實際使用者資料的部署前備份驗收仍需在正式切換時執行。

瀏覽器案例驗證竄改 localStorage 無法進入、錯誤密碼提示、成功登入、登出與舊畫面清除，以及會話過期後不重新載入也會移除個人資料。舊無密碼測試已由這些行為取代；一般 API 測試先以管理服務建立帳號，再透過真實登入 API 取得會話，不覆寫驗證依賴。
