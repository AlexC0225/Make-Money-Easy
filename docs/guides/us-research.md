# 美股收盤追蹤與個股研究

## 每天自動核對的範圍

個人模式的排程會合併美股持股、關注清單與當日異動股，同一代碼只查一次。服務啟動後首次檢查，往後每 15 分鐘檢查哪些來源需要更新。無需 Yahoo 帳號、API 金鑰或語言模型。送往 Yahoo Finance 的查詢只包含公開代碼與固定行情參數，省略帳戶、股數、現金、試算表及個人筆記。

| 檢查 | 資料與限制 |
| --- | --- |
| 市場異動 | 取 Yahoo Finance [漲幅榜](https://finance.yahoo.com/markets/stocks/gainers/)及[成交活躍榜](https://finance.yahoo.com/markets/stocks/most-active/)各前 20 檔。僅留已核對紐約收盤的上漲股，按當日量相對三個月均量、漲幅排序，去重後最多查 10 檔。名單只涵蓋兩個榜單的一部分。 |
| 量價 | 逐檔讀取美元計價的股票或 ETF 日線，最多保留最近 260 個連續交易日。量比用今日成交量除以前 20 日平均成交量。放量門檻為 1.5 倍，突破要求收盤高於前 20 日最高價。連續日線不足 21 筆就不判定。 |
| 公開事件 | 從 Yahoo Finance 日線讀取除息和拆併股，另每 4 小時查詢近期新聞。只保留最近 7 個紐約日、明確標註代碼的新聞標題。多家公司同列時，標題還需點名該代碼或公司。標題是查證線索，無法涵蓋所有重大公告。 |

美股收盤按紐約時區計算，正常收盤後等到 16:30，提早收盤日等到 13:30。若當日歷史欄位 `close` 尚未發布，只在同份資料中核對正常盤結束時間、收盤後 5 分鐘內的報價時間、相同成交量及合理高低價後，才讀取正常盤 `regularMarketPrice`。不採盤後價、前日價格或推算值。

本機交易日曆涵蓋 2024 至 2029 年，依據 NYSE 的 [2024 年公告](https://ir.theice.com/press/news-details/2021/NYSE-Group-Announces-2022-2023-and-2024-Holiday-and-Early-Closings-Calendar/default.aspx)、[2025 至 2027 年公告](https://ir.theice.com/press/news-details/2024/NYSE-Group-Announces-2025-2026-and-2027-Holiday-and-Early-Closings-Calendar/default.aspx)、[2025 年 1 月 9 日臨時休市公告](https://ir.theice.com/press/news-details/2024/The-New-York-Stock-Exchange-Will-Close-Markets-on-January-9-to-Honor-the-Passing-of-Former-President-Jimmy-Carter-on-National-Day-of-Mourning/default.aspx)和[休市與提早收盤表](https://www.nyse.com/trade/hours-calendars)。遇到日曆未涵蓋的年份時，自動追蹤會標為無法核對。未收錄的臨時休市可能顯示為缺日。

本機快取位於 `data/private/us-monitor.json`。日常檢查頁只讀取快取，資料時間與排程檢查時間分開。當日來源失效時，保留上次成功時間與先前日線供核對未解除的風險，暫停產生新的量價判斷。異動榜失效時仍可檢查持股和關注標的，不沿用過期榜單。看到「未核對」表示資料缺口仍在，不能據此斷定沒有風險或事件。

## 主動查詢單一標的

在「美股研究」輸入代碼，或從美股持股開啟 `/research?view=us&symbol=AAPL`。連結只預填代碼。選擇行情來源與策略可查看單檔條件。按「前往策略驗證」後以美元現金試算。CSV 只供當次讀取，前往驗證時須重新選檔。回測持倉與券商持倉分開，不會讀取帳戶交易、寫入模擬帳簿、建立排程或送出委託。

### 兩種行情來源

- **Yahoo Finance** 由伺服器向公開 chart 端點請求該代碼近兩年的日線。外部請求僅用代碼與查詢參數，無需 Yahoo 帳號。只接受代碼相符、美元、紐約時區的股票或 ETF 資料。來源可能延遲、限流、變更格式或中斷，此時畫面會提示改用 CSV，不會代入其他市場的同名代碼。`BRK.B` 會轉成 `BRK-B`。
- **CSV** 可在無外部網路的環境使用。選取單一美股的 UTF-8 逗號分隔檔，最多 1 MB，最多 1,500 筆。下列僅示範格式，數字為虛構。

```csv
Date,Open,High,Low,Close,Volume,Symbol,Currency
2024-01-02,100,103,99,102,120000,AAPL,USD
2024-01-03,102,104,101,103,93000,AAPL,USD
```

日期使用紐約當地的 YYYY-MM-DD。欄名忽略大小寫，`Symbol` 與 `Currency` 兩欄選填，有這些欄時會核對代碼與 USD。若省略，使用者需自行確認檔案標的與計價幣別。只上傳日線，請勿上傳含個資的券商對帳單。檔案會傳給本站後端計算，不會轉交 Yahoo 或寫入資料庫。收盤讀取 `Close`，其他欄位如 `Adj Close` 不參與分析。

單檔研究獨立讀取歷史資料。Yahoo 排除紐約當日與未來資料，所以當天收盤後可能比自動追蹤少一筆。CSV 若含當日、未來或週末日期會拒絕整份檔案。日線按日期重排，不接收重複日期、缺漏或不合理的價格及非正整數成交量。單檔圖表只使用來源提供的日線，無法保證最後一筆是最新收盤。

## 訊號與回測

與台股使用相同的[三套收盤規則](selection-rules.md)，以美元計價，按整股模擬。驗證時以選定帳戶的美元現金為本金，也能指定手動金額。台幣現金、美股市值均不計入。

回測日期可留白，預設使用全部可回測區間。起始日當天或之後的第一筆日線為回測起點，截止日當天或之前的最後一筆為終點。圖表保留起點前的日線，剔除所有截止日後資料。若起點前不足所選策略需要的 21、200 或 253 筆暖身資料，需延後起點或提供更長的日線。Yahoo 的查詢範圍固定為近兩年，調整起訖日期不會延伸來源歷史。

回測會核對暖身期與回測期。缺少交易日、含已知休市日的行情，或日曆未涵蓋且無法確認平日空缺是否休市時，本次驗證中止並指出日期。已知休市與週末可以略過。日曆未涵蓋年份仍可使用連續的平日日線，無法確認當年所有交易日。

每次回測從空手開始，起點前一筆收盤可產生首個訊號，次一交易日開盤才模擬成交。只做多，每次以可用現金買入能負擔的最大整股數，持有時不加碼，退出時全數賣出。買入持有基準從回測起點開盤進場。兩者期末均按最後一日收盤估值，不強制平倉，不替最後一日訊號虛構成交。策略報酬為期末權益相對起始資金的變化，最大回撤按每日收盤權益相對歷史高點的最大跌幅表示，起始資金也列入高點。

預設資金 10,000 美元，每邊手續費 0 基點、滑價 5 基點，均是可調整的試算假設。每基點等於 0.01%。買入調高開盤價、賣出調低開盤價，再按成交金額收費，計算中不按美分取整。未納入最低費用、任何稅費、換匯、股息、額外拆股處理、成交量限制或部分成交。價格調整與來源修訂會影響結果。單股回測有選樣偏差，無法據此判斷未來績效。

## API 與驗證

`POST /api/v1/us-research/analyze` 沿用本站驗證與 `X-MME-Request: 1`。`strategy` 可選 `sma200_trend`、`donchian_20_10`、`momentum_12_1`。改用 CSV 時傳入 `source: "csv"` 與 `csv_text`，不會向外查詢。

```json
{"symbol":"AAPL","source":"yahoo","strategy":"sma200_trend","cash_scope":"CCC","fee_bps":0,"slippage_bps":5}
```

可選填 `start_date` 與 `end_date`，日期格式 YYYY-MM-DD。回應包含來源、美元日線與均線、進場條件、回測持倉及 `performance`，其中報酬與回撤為小數比率。資料不符回傳 400，來源暫不可用回傳 502。API 與瀏覽器測試使用合成行情，不依賴外部帳號或真實持股。

- 自動追蹤與市場摘要測試可執行 `python -m pytest tests/market/test_us_monitor.py tests/market/test_market_pulse.py`。
- API 測試可執行 `python -m pytest tests/market/test_us_research.py`。
- 已安裝 Playwright 的環境可設定 `MME_RUN_BROWSER_TESTS=1` 與 `MME_BROWSER_CHANNEL=msedge`，執行 `python -m pytest tests/browser/market/test_us_research_browser.py`。
