# 本機持股與選股研究的 ChatGPT 連線

[今日機會](selection.md)與持股研究共用本機連線和依公開材料版本保存的研究。選股名單只開放當批優先研究的單檔，先查閱公開資料，確認後再要求整理。系統不會將清單、排名或帳戶資訊提供給模型。

此功能只在本機單人工作區提供。一般查詢、每日抓取公開報表、同步試算表和啟動服務都不會呼叫模型。每次按需整理會將**一家公司的股票代碼和公開資料**送給 OpenAI，這可能透露你正在研究哪家公司。個人計畫、兩個帳戶的關係與部位明細不會放入模型請求。

## 第一次連線

在執行 Docker Desktop 的電腦上開啟專案根目錄，確認 [ChatGPT 用量設定](https://chatgpt.com/settings/usage) 符合你的偏好。可設定應用程式的上限。若你允許使用點數，超過方案額度後可能消耗點數，請參考[方案與點數管理](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)。本程式不會修改帳單設定，也沒有 API Key 備援路徑。

```powershell
python -m scripts.connect_chatgpt
```

預設只登入，不傳送測試文字。獨立容器會短暫開啟本機 1455 埠。瀏覽器會經由本機連結轉至 `auth.openai.com`，請核對 Make Money Easy 的授權要求並在五分鐘內完成。以終端機結果為準。請勿分享登入網址、回呼內容、權杖或授權檔。

若希望登入後做一次連線測試，可以改用 `python -m scripts.connect_chatgpt --test`。這會使用少量方案額度，測試只要求模型回覆 `MME_OK`。如果瀏覽器無法自動開啟，在本機終端執行下列指令，手動開啟顯示的本機連結。

```powershell
docker compose run --rm --build --service-ports chatgpt login
```

## 查看研究

登入後，在[資產總覽](http://127.0.0.1:5173/investments)點開一檔持股。側欄和「完整研究」專頁都可查看公司資料與現有研究。首次登入後若頁面尚未偵測到連線，請按「重新讀取資料」。只有按「用 ChatGPT 整理」才要求模型生成新內容。

詳見[持股分析範圍與限制](investment-analysis.md)。以下以 CCC 的台股和 YA 的美股作為指令格式示範，請使用實際持有的代碼。查詢未持有的股票會被拒絕。

```powershell
python -m scripts.research_holding CCC 2330
python -m scripts.research_holding CCC 2330 --ai
python -m scripts.research_holding YA AAPL --currency USD
```

- 第一行查公開依據和本機檢查結果，已有同版研究時也會顯示。
- 第二行在需要時送出一次 ChatGPT 請求。不自動重試，引用不符、沒有完整結束事件、資料不足時都不保存新的模型解讀。
- 第三行查詢美股公開資料，預設使用 Yahoo Finance。查看資料不需要登入 ChatGPT、申請 API Key 或填寫聯絡信箱。美股公司可查看季度財務，ETF 可查看收盤與可核對的配息。
- 只有希望優先查詢 SEC 原始申報時，才需要依 [SEC 存取規範](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) 在本機 `.env` 設定 `MME_SEC_USER_AGENT`，內容為英文應用程式名稱、空格及有效聯絡信箱。聯絡資訊只用於 SEC 請求。無法核對申報時會自動查詢 Yahoo Finance。
- 如需固定模型可在 `.env` 設 `MME_CHATGPT_MODEL` 為帳戶可見的模型代號。留白時依當次帳戶目錄選第一個可用模型。已保存的解讀會保留實際生成模型。修改環境設定後應依 [agent.md](../../agent.md) 重啟服務。

## 管理連線

從下列指令選擇所需操作。列出模型、重新要求授權或登出都不生成研究。單獨執行 test 會傳送一次固定短句。

```powershell
docker compose run --rm chatgpt models
docker compose run --rm chatgpt test
python -m scripts.connect_chatgpt --consent
docker compose run --rm chatgpt logout
```

登出會清除本機權杖，並嘗試撤銷可更新的工作階段。若未能確認遠端撤銷，請到 ChatGPT 設定中斷應用程式連線。登出不會刪除先前保存的研究。

## 存放位置和權限

- 單一 ChatGPT 帳號的 OAuth 授權放在 Docker 儲存區 `mme_chatgpt_local_v1`。登入工具和後端會掛載它。前端與排程不掛載。檔案權限為 0600，沒有額外加密，能管理本機 Docker 的人仍可能讀取。請勿把該儲存區交給共用主機。
- 每天台北時間 21:30 排程保存公開資料至 `data/research_archive/`。本機核對完成的公司研究留在 `data/private/research/`，含公司代碼、當時的公開材料、模型、時間與引文。這些目錄都不提交 Git。
- 系統以 OpenAI 的[本機登入方式](https://developers.openai.com/siwc/token-sharing-open-source/sign-in)及[模型呼叫規格](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)實作。使用公開 Responses API，設定 `stream=true`、`store=false`，不提供交易工具。

## 本機 API

`GET /api/v1/personal-assets/research/status` 只檢查本機授權狀態，沒有遠端驗證或扣用量。`configured` 表示本機具備授權資料，仍可能因撤銷、連線或額度受限而無法生成。

`POST /api/v1/personal-assets/research` 接受 `owner`、`currency`、`symbol` 與預設關閉的 `generate`。預覽回傳 `revision`，再次請求可附 `expected_revision`。若來源版本已改變，系統回傳 409 並中止本次請求。這兩個端點均限本機單人模式，需加 `X-MME-Request: 1`，且應透過前端同源代理呼叫。無法透過此端點輸入自訂提示詞、網址或私人表格。
