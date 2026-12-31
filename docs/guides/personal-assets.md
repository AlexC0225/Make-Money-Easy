# 試算表資產

從本機開啟[資產總覽](http://127.0.0.1:5173/investments)，首次預設查看 CCC。切換到 YA 可以單獨檢視另一份帳戶。同一個分頁會記住上次選擇。「一起」並排顯示兩人的資產，按股票代碼及幣別對齊持股。兩人的股數、市值、現金、總資產與各項占比互相獨立。「只看共同持股」只篩選下方明細，分母仍是各自的總資產。

點選持股即可查看[技術觀察與持有計畫](investment-analysis.md)，無需填寫資料。選「編輯計畫」並儲存後，才會寫入 `data/private/holding-plans.json`，按帳戶、幣別和代碼區分，更新時保留舊版供回顧。若其後明確觀察到零股，再次持有時不會自動沿用先前的計畫。其他分頁已修改計畫或試算表剛同步時，系統會拒絕舊版本的寫入。計畫版本和股數紀錄分開保存。

## 更新資料

- Windows 工作排程器的 `MME-Personal-Assets` 每天台灣時間 22:00 在本機讀取試算表。Windows 需維持該帳號登入、網路可用，Codex 與 Google Drive 的授權需有效。工作使用一般使用者權限，錯過執行時間會嘗試補跑，執行失敗每隔 10 分鐘重試，最多重試 2 次。
- 在專案根目錄執行 `python -m scripts.sync_personal_assets` 可立即同步。完成後頁面會在重新聚焦或下一分鐘讀取最新快照。「重新讀取本機快照」只向本機 API 查詢。
- 也可在 Google 試算表選「檔案 → 下載 → Microsoft Excel」，在本機頁面展開「手動更新試算表資產」，選取最新 .xlsx 檔後按「匯入並更新兩人資產」。每次匯入會取代上一次的本機快照。下一次自動同步會再讀取 Google 試算表。
- Excel 檔上限 5 MB。匯入只讀取已計算的值，不執行公式、巨集或更新外部連結。若匯出檔缺少公式結果，可改由 Codex 讀取 Google 試算表。Excel 檔不提供可靠的雲端修改時間，畫面僅顯示匯入時間。
- 匯入或原表最後修改距今超過 48 小時會提醒檢查。原表的修改時間不代表每一筆股價的報價時間。

## 畫面和試算表不一致時

先查看資產頁的最後更新時間。若在同步完成後才編輯試算表，可手動同步或等到隔晚。確認目前切換到正確帳戶，同一個帳戶跨銀行的同一商品會合計。一人填零不會清除另一人的部位。

在 PowerShell 查看排程及上次執行狀態。這兩個查詢不會新增股數紀錄。

```powershell
Get-ScheduledTaskInfo -TaskName 'MME-Personal-Assets'
python -m scripts.sync_personal_assets --status
```

排程的 `LastTaskResult` 為 0 表示程式正常結束。狀態檔 `data/private/sheet-sync-status.json` 只保留最近一次本機連接器執行結果，時間為 UTC。比較 `checked_at`、`imported_at`、`modified_time` 與畫面上的台北時間時，須加 8 小時。Excel 和直接匯入 JSON 有獨立的匯入時間。

資產 API 會在 `sync` 顯示最近一次嘗試的狀態與時間，不回傳連接器詳細錯誤。若 `failed` 為真，表示這次失敗發生在目前快照之後。此時仍可看舊快照，持股檢查會暫停判定個人退出條件。較新的成功匯入可解除失敗提醒。未有同步嘗試記錄時不附 `sync`。

| 狀態或錯誤 | 處理 |
| --- | --- |
| `ok` | 核對匯入及來源修改時間。若 `stale` 為 true，檢查原表最近一次更新 |
| `source_not_configured`、`invalid_source` | 檢查本機來源設定及試算表 ID |
| `codex_unavailable`、`connector_unavailable`、`connector_error` | 確認本機能執行 Codex CLI，且支援下述 App Server 介面 |
| `interaction_required`、`sheets_unavailable` | 以同一 Windows 帳號開啟 Codex，確認 Google Drive 連接器已授權且能讀取該試算表 |
| `source_changed_during_read` | 讀取期間表格版本改變，稍後重試 |
| `sheet_layout_changed`、`snapshot_validation_failed` | 核對分頁、欄名、計算結果、匯率和來源版本。保留前次成功快照 |
| `storage_unavailable` | 檢查 `data/private/` 寫入權限和可用空間 |

## 新電腦設定

1. 確認本機有 Python 3.11 以上、Codex CLI 與已授權的 Google Drive 連接器。先在 Codex 用相同的 Windows 帳號確認可以唯讀開啟試算表。
2. 在專案根目錄的 `data/private/sheet-source.json` 放入 `{"spreadsheet_id":"替換為你的試算表ID"}`。取網址中 `/d/` 和 `/edit` 之間的字串。請勿填入密碼、權杖或共用連結。
3. 先執行 `python -m scripts.sync_personal_assets` 核對一次。確認時區為台北後執行 [安裝腳本](../../scripts/install_asset_sync.ps1)。腳本會拒絕覆蓋同名工作。既有電腦若改了專案位置，需在工作排程器更新「開始位置」。
4. 用 `Start-ScheduledTask -TaskName 'MME-Personal-Assets'` 實際跑一次，核對狀態和畫面。任務及來源設定不隨 Git 移轉。原雲端對話任務可能無法存取本機資料夾，請保持停用，避免重複寫入。

本機程式透過 [Google Sheets 連接器](../../backend/integrations/google_sheets.py) 啟動短暫的 `codex app-server --stdio`，先核對工作表中繼資料，再按下表範圍讀取未格式化數值。只會呼叫兩個讀取工具，不會開始模型對話、寫入雲端、核准額外權限或保存整份原始表格。Codex 的 App Server 介面仍可能變動，升級後可用上述手動方式驗證。

## 股數紀錄

每次 Google 試算表或 Excel 匯入成功，都會將當下的股數附加到本機快照內的 `_share_history`，包括股數未改變的情況。兩人的部位各自記錄。歷史只含帳戶、標的代號與幣別、股數、匯入時間，以及可取得的原表修改時間。這些時間代表觀察時間，無法代替實際成交時間。現金、報價和市值仍只保留最新快照。

舊快照會在首次寫入前成為基準，保留原時間及當時已知的正股數持倉。匯入失敗不會新增紀錄。Windows 匯入程式與 Docker 後端使用同一個短暫的 `portfolio.lock` 目錄協調寫入，將資產與股數紀錄一起原子替換。歷史留在本機，既有資產 API 不會傳回它。

相鄰兩次觀察都明確列出數量時才計算淨增減。填零代表股數歸零，整列缺少則顯示「未列出」。淨變化可能包含移轉、配股、拆併股或資料更正，無法還原期間內的每筆買賣、成交成本或損益。手動匯入較舊的 Excel 檔也可能造成表面上的變化。

首頁「持股動態」只在本次同步發現所選帳戶的股數變化時顯示摘要。首次同步只建立基準。歷次變化自動保留在[股數紀錄](http://127.0.0.1:5173/investments?view=history)，無需逐筆確認。

想記下原因時，按「編輯註記（選填）」選擇買進、賣出、移轉、拆併股或配股、資料更正。選「不加註記」可移除註記。選取後自動儲存至 `data/private/share-annotations.json`，不改動歷史股數或 Google 試算表。

## 試算表欄位

| 分頁 | 讀取範圍 | 使用方式 |
| --- | --- | --- |
| CCC 現金、YA 現金 | A1:E120 | 第 2 列為銀行、幣別、金額、支出、結算 |
| CCC 證券、YA 證券 | A1:F200 | A1 是資產歸屬，第 2 列為銀行、幣別、股票、單價、持有數量、金額 |
| 匯率 | A1:A2 | 標題 USD/TWD，第二列是每美元可換得的台幣 |

使用所有銀行的結算餘額。支出在原表已帶正負號，結算留白時使用「金額加支出」。證券依幣別區分台股與美股，保留股票代碼的前置零與美股小數股，同一人不同銀行的同標的部位才會相加。股數為零不列入持倉。匯入檢查股數乘單價是否符合列上金額，並要求能辨識完整的明細結尾。新增欄位、更名或超出範圍時須同步調整匯入程式和 Codex 讀取範圍。

每人各自以台幣計算。現金等於台幣現金加上美元現金乘匯率。總資產包含現金與所有持股市值。現金水位為現金除以總資產。美元曝險包含美元現金與美元計價持股，未穿透 ETF 成分或避險安排。原表的調整後合計及百分比不參與計算。表內價格不視為進場成本，未提供的成本、成交日期或買入理由不會自動填入。

## 本機儲存與權限

Google Drive 授權由 Codex 使用，應用程式不保存 Google 登入憑證。連接器讀取時使用 UNFORMATTED_VALUE，將回傳的 modified_time 與 valueRanges 交給 `python -m scripts.import_personal_assets` 的標準輸入，或搭配 `--input` 指定暫存 JSON 路徑。不要將明細放在命令列、日誌或 Git。匯入後應清除該次暫存檔。

兩份資料一起驗證，驗證失敗會保留先前的快照。本機檔案 `data/private/portfolio.json` 包含每人的各幣別現金總額及個股持有明細，不保存銀行名稱或原始工作簿。這個目錄已排除於 Git 及 Docker 建置內容，檔案本身未加密，請保護本機使用者帳戶。切換到共用模式後，個人快照 API 不再提供存取。詳見[本機單人工作區](../operations/local-mode.md)。

持股連結只帶入代碼。美股行情與事件排程會依代碼向公開來源查詢，最新本機快取保存於 `data/private/us-monitor.json`。查詢不傳送帳戶、股數、現金或個人計畫。台股持股價格檢查讀取本機日線，公告採整批資料。這些資產不會寫入模擬帳戶、建立委託或更動你的試算表。
