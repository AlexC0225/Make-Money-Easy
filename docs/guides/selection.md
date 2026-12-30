# 每天 10 至 15 分鐘的盤後檢查

從[資產總覽](http://127.0.0.1:5173/investments)選 CCC、YA 或一起，按「查看今日盤後」。也能從「市場探索」進入[今日盤後](http://127.0.0.1:5173/research?view=market)。先核對收盤日和資料缺口。若今天沒有需要處理的變化，可以在摘要結束。

1. **持股約 3 分鐘**。優先看跌破前 20 日低點的台股，再對照原先買入理由與失效條件。缺少資料的部位另列。這個提醒與三套進出場規則分開，美股按需查詢。
2. **事件約 4 分鐘**。先看今天與持股、關注相關的摘要。進入[公司事件](http://127.0.0.1:5173/research?view=disclosures)可切換全部公告，依關鍵字和分類篩選最近七天已收錄的重大訊息。分類由標題判斷，重要內容請回到來源核對。若來源中斷，仍可查看本機已收錄的資料。清單為空不能推論沒有事件。
3. **機會約 5 分鐘**。先看[今日機會](http://127.0.0.1:5173/research?view=candidates)前三檔，點選後對照數值、退出條件、個股日線、基本面和事件。可以只加入關注，稍後再[驗證](strategy-validation.md)。查閱公開資料與執行規則均不呼叫模型。可選的單檔整理需另行點選。

## 如何核對股票數

- [資料範圍](http://127.0.0.1:5173/research?view=coverage)列出台股啟用主檔，可查代碼、名稱、產業、最近交易日與連續有效日數。有一筆日線就屬於已收錄，能判讀還要符合至少一套[暖機條件](selection-rules.md)。這裡不含按需查詢的美股。
- [產業強弱](http://127.0.0.1:5173/research?view=industry)以相鄰兩個交易日可比較的上市普通股為基礎，按單日漲跌幅中位數排序。點產業即可在原頁看成分，包含沒入選與有資料缺口的標的。
- 自動選股限符合規則日數需求的上市普通股，近 20 個交易日每天成交額均須達新台幣一億元。每檔可能符合多套規則，總數按代碼去重。單檔判讀與個股回測沒有這項流動性門檻，回測會另查指定期間。
- 今日機會先考慮有異動的持股、已關注標的、新進排名，再看符合規則數與最佳名次。個人排除清單不隱藏既有持股。單選規則時依該規則排名。頁面分開顯示全市場符合數、目前條件與顯示筆數，可展開整份結果。前三檔是閱讀順序，逐日驗證則是每套各取前 20 名。

## 進階用途與資料存放

網頁的資金模擬集中在「策略驗證」。背景排程另為公開排名保存固定期間的事件研究。它追蹤每筆訊號在 5 和 20 個交易日後的表現，不處理多筆同時占用同一份資金。共用研究使用一致的公開本金，個人要求的試算金額只回傳給該次請求。

- 同日基準為訊號日合格池在相同期間與成本下可計算的等權平均。每筆訊號配對自己的同日基準，再比較所有已完成訊號的平均。勝率只計淨報酬大於零的比例。
- 跨樣本邊界或未到期的觀察列入 `pending`，進出日缺價或資金不足列入 `missing`。不會改用其他日期成交。個股覆蓋率為成功計算筆數除以已到期筆數。基準覆蓋率使用有成熟訊號日的合格池檔次。
- 至少 30 筆、10 個不同訊號日，兩種覆蓋率均達 90% 才顯示樣本達標。原始筆數可能包含同一檔多日重複入選，另提供不重疊的期間數。這些門檻用於避免少量資料誤導，沒有做顯著性檢定。
- 訊號可能重疊，不能將逐筆報酬連乘、換算年化或當成帳戶績效。需要資金限制、部位與回撤時，另用[逐日策略驗證](strategy-validation.md)。採現有商品主檔與產業分類會有存活者及分類偏差。日線未另還原除權息與拆併股，也沒有模擬漲跌停排隊、成交深度及衝擊成本。

## 排程、保存與故障處理

台北時間每天 21:30 保存證交所月營收、上市一般業損益表與重大訊息。本機模式 21:40 再確認這三個整批來源並選股、驗證。來源有短期快取。單一報表失敗會留下提示並使用仍在時效內的存檔，沒有合適版本就略過該項。22:00 個人試算表由 [Windows 工作排程器](personal-assets.md) 更新。下次讀取清單時才會在本機比對最新持股。

每日公開結果與成本保存在 `data/research_archive/selection.sqlite3`，按規則版本及交易日保存。同交易日再次執行會取代當日結果，舊工作較晚完成也不會蓋過新工作。只有市場結果落盤，個人排序在讀取時建立。單檔研究快取位於 `data/private/research/`，對外僅提供選定的公司代碼與公開材料。兩個資料夾和授權憑證均不應提交 Git。修改規則或回放定義時，應一起更新 `selection_store.VERSION` 和規則文件。

行情或報表中斷時，請先查看來源日期和[行情回填進度](../operations/listed-history.md)。需要更新排名，可在「為什麼先看這幾檔？」按「更新盤後資料」。每日公開批次只保留每套前 20 名。單檔來源整理限該帳戶當批優先研究清單內的標的，最多十檔。其他標的仍可直接閱讀基本面與公告。

## 進階命令

```powershell
python -m scripts.selection CCC
python -m scripts.selection YA --refresh
python -m scripts.selection CCC --validate
python -m scripts.selection YA --route donchian_20_10
```

所有端點位在 `/api/v1/selection`，僅限本機單人模式。寫入或觸發運算需要 `X-MME-Request: 1`。回應包含帳戶相關排序，請勿公開分享。

| 請求 | 用途 |
| --- | --- |
| `GET ?owner=CCC` | 讀取當批與該帳戶排序。第一次可能只有提示及空的 batch_id |
| `POST /refresh?owner=YA` | 更新公開報表並重建當批與驗證 |
| `POST /validate?owner=CCC` | 使用帳戶台幣現金驗證，亦可指定 cash_scope 或 initial_cash |
| `POST /research` | JSON 提交 owner、batch_id、code 先讀原文。需要整理時加 generate 為 true 與原文的 expected_revision |

伺服器不接受額外提示文字或外部文件。排程、更新選股、驗證與單純閱讀均不會啟動模型。

## 驗收

在裝好專案測試依賴的環境執行下列指令。PostgreSQL 案例使用 `MME_TEST_POSTGRES_URL` 指定的隔離測試資料庫。未指定時會略過 PostgreSQL 案例，仍會執行 SQLite 案例。

```powershell
python -m pytest tests/selection/test_selection.py tests/selection/test_selection_market.py tests/selection/test_selection_rules.py tests/selection/test_selection_validation.py tests/accounts/test_authorization_matrix.py
```

[瀏覽器測試](../../tests/browser/selection/test_selection_browser.py) 使用合成資料與替代模型回應。需要 Node、前端依賴、Playwright 和本機瀏覽器。Windows 已有 Edge 時可執行以下指令。

```powershell
$env:MME_RUN_BROWSER_TESTS = '1'
$env:MME_BROWSER_CHANNEL = 'msedge'
python -m pytest tests/browser/selection/test_selection_browser.py
```

驗收時確認兩個帳戶依持股調整閱讀順序、空清單仍可檢視資料範圍、過期資料無法送模型、只在單檔確認後才有一次模型請求。其餘操作都應為零次。
