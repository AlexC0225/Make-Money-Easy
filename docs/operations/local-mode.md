# 本機單人工作區

只在自己使用的電腦開啟 `http://127.0.0.1:5173`，即可直接進入[資產總覽](../guides/personal-assets.md)。上方導覽列提供盤中看盤、市場盤後、個股研究、今日機會、關注與決策、策略驗證及股數紀錄。右上角可切換日夜模式，偏好由瀏覽器記住。設定頁仍可維護行情，畫面會隱藏登入、登出與成員管理。

CCC、YA 與「一起」用來切換試算表的資產範圍，兩份持股共用同一個本機工作區。初次使用不需另建成員。開啟頁面時，前端會呼叫 `GET /api/v1/users/me` 確認這次連線可用的工作區。單人模式不會送出密碼登入請求，也不會建立登入工作階段。

**這台電腦上能連到工作區的其他使用者與程式，也能用你的身分讀寫資料。** 請使用有鎖定畫面保護的個人電腦。多人共用電腦、遠端存取或透過代理對外發布時，請關閉單人模式並使用原有的帳號驗證。

## 第一次開啟

- 空資料庫會建立一個 `local` 管理者，模擬本金預設為 1,000,000 元。系統為該帳號產生隨機密碼，只儲存雜湊值。首次使用不需輸入密碼。
- 如果已經有唯一一個啟用中、未鎖定且有資金帳戶的管理者，工作區沿用原有帳號、持倉和研究紀錄，不變更密碼、權限或既有登入工作階段。
- 有兩個以上帳號時，即使其中一個已停用，系統也會保留登入流程。只有一個帳號但尚未啟用、已鎖定、缺少資金帳戶或沒有管理權限時，也會保留原有驗證。
- 個人資產等限本機的功能只接受通過本機單人檢查的連線。即使有管理員密碼，透過一般登入或遠端連線也無法使用這些功能。

## 部署設定

| 設定 | 用途 |
| --- | --- |
| `MME_LOCAL_PERSONAL_MODE` | 非共用部署預設為 `true`。設為 `false` 並重啟 API 後，所有人都須使用原有的登入流程。 |
| `MME_SHARED_DEPLOYMENT` | 設為 `true` 會強制關閉單人入口。共用部署仍須使用 PostgreSQL、HTTPS、Secure Cookie，並關閉除錯模式。 |
| `MME_LOCAL_PROXY_KEY_FILE` | 只給本機 Compose 的前端與後端使用。直接在電腦執行時請勿設定。 |

直接在主機開發時，請在專案根目錄執行 `python -m scripts.run_dev`，另開終端在 `frontend/` 執行 `npm run dev`。兩者預設只監聽 `127.0.0.1`。若單獨啟動 API，請用 `python -m uvicorn backend.main:app --host 127.0.0.1 --no-proxy-headers`。瀏覽器從 Vite 進入，讓前端與 API 共用相同來源。請勿啟用對外轉發、遠端隧道或共用代理。

Compose 將主機連接埠綁在 `127.0.0.1`。API 啟動時會更新獨立磁碟區中的 `/run/mme/local-proxy.key`。前端容器以唯讀方式掛載該目錄，Vite 在伺服器端代理請求時附上金鑰。請勿把金鑰放進前端原始碼、`VITE_*` 環境變數或公開目錄，也請勿將其他不受信任的容器接到這個網路。此設定適用於單一 API 行程。

每次請求都要符合本機主機名稱、同源檢查及 `X-MME-Request: 1`。後端也會拒絕含轉送標頭的單人入口請求。直接執行時檢查實際連線位址，在 Compose 則要求私有代理金鑰。單人入口不會發出可帶到別處的登入 Cookie。共用工作區仍驗證原本的 Cookie。

## 改回密碼登入

原有帳號可直接使用原密碼。如果是系統新建的 `local` 帳號，先在相同資料庫的互動終端機設定自己的密碼。帳號若曾改名，請將 `local` 換成現有帳號或電子郵件。

```sh
python -m backend.manage set-password --login local
```

使用 Compose 時在專案目錄執行下列指令。

```sh
docker compose exec backend python -m backend.manage set-password --login local
```

密碼只在互動提示中輸入，重設會撤銷原有登入工作階段。完成後把 `MME_LOCAL_PERSONAL_MODE` 設為 `false`，重新啟動 API。Compose 需套用新的環境設定，可執行 `docker compose up -d --force-recreate backend`。若準備提供多人使用，再依共用部署指南配置。

## 驗證

在本機開啟 `/login` 應直接轉往 `/investments`，分頁標題為「資產總覽｜Make Money Easy」。開啟 `/settings?tab=members` 或 `/members`，重新整理後仍應停在設定頁，看不到成員管理、密碼及登出。瀏覽器開發工具中的 `GET /api/v1/users/me` 回應會包含 `local_personal_mode: true`。看到登入頁時請確認是否存在多個帳號、曾停用或鎖定帳號，或目前是透過其他主機名稱連線。請保留原始帳號與資料。

自動測試使用獨立資料庫。執行 `python -m pytest tests/accounts/test_local_mode.py tests/accounts/test_sessions.py` 可驗證本機入口與原本的密碼登入。設定 `MME_RUN_BROWSER_TESTS=1` 後可另跑 `tests/browser/accounts/test_local_mode_browser.py`，驗證瀏覽器直接連線及私有代理轉送。
