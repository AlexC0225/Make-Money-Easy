# 台股歷史分鐘資料來源預研

初次查核：2026-10-24；公開文件複核：2026-10-26（Asia/Taipei）。範圍：#28–30 的來源選擇、授權前置與小樣本計畫。

本次只閱讀公開官方文件；未登入服務、讀取秘密、呼叫帶憑證行情 API、註冊、採購、聯絡供應商或下載行情樣本。這份筆記不代表 #28 的持久化、API、畫面與預檢已實作，也不代表 #29 已獲資料保存授權或 #30 已能回測。專案要求少數固定成員共用市場分析，資料來源及成本仍未選定，見 [spec](../../design/specs/stock-research-platform.md) 與 [#28 草稿](../../archive/ticket-drafts/stock-research-platform/issues/28-minute-data-capability-preflight.md)。

**建議先詢問 Fugle 免費個人方案與 Shioaji 既有帳戶的保存及成員共用條件，再決定來源。現在沒有任何候選可標為「已授權且可用」。** 免費 API 額度、技術快取建議與多人資料授權是三件不同的事。以下「確認」只指官方文件明載；實際帳戶權限與小樣本品質尚未驗證。

2026-10-26 複核：Fugle 歷史範圍、個人方案及使用規範，Shioaji 歷史查詢／限額，以及 TWSE 成交檔價格／使用限制仍支持以下記錄；沒有取得新的帳戶、保存或固定成員共用授權證據。本輪新增確認技術指標端點與原始分鐘 K 線的覆蓋限制須分開，詳見下文。複核僅讀公開文件，未做行情連線驗證。

## 1. 技術能力比較

### Fugle：historical candles 與 intraday candles

| 面向 | 官方文件確認的內容 | 尚待確認／實作注意 |
| --- | --- | --- |
| 歷史覆蓋與頻率 | Historical 支援 1/3/5/10/15/30/60 分 K；文件列分 K 自 2023-05-23 起，單次區間須小於一年。[歷史 API](https://developer.fugle.tw/docs/data/http-api/historical/candles/) | 不能將日 K 自 2010 年起的覆蓋套到分鐘資料；指定股票起始日與缺漏仍需查核。 |
| 股票範圍 | 歷史方案列上市櫃個股、ETF、指數與興櫃。[方案](https://developer.fugle.tw/docs/pricing/) | 不由即時標的清單推論權證、ETN、下市股票皆有完整分鐘歷史；逐類確認。 |
| 更新與空資料 | 歷史文件列交易日 16:30 前更新完成；查詢區間完全無資料回 404。[歷史 API](https://developer.fugle.tw/docs/data/http-api/historical/candles/) | 404 不能一律判定權限不足，也不能直接當成交量為零。 |
| 時間與調整 | 分 K 時間含 ISO 8601 時區；例為 +08:00。`adjusted` 只對日／週／月有效。[歷史 API](https://developer.fugle.tw/docs/data/http-api/historical/candles/) | 分鐘起訖、邊界成交歸屬、分鐘價格是否另有企業行動處理，需供應商確認；不可宣稱支援還原分鐘 K。 |
| 成交量 | 整股分 K 為張；興櫃為股；指數為成交金額。[歷史 API](https://developer.fugle.tw/docs/data/http-api/historical/candles/) | 資料模型需保留原單位，不能全欄位無條件乘 1,000。 |
| 日內接口 | Intraday 支援上述分鐘週期、盤中零股 `type=oddlot`；參數沒有歷史起訖日。整股量為張、興櫃及零股為股，範例含 +08:00。[日內 API](https://developer.fugle.tw/docs/data/http-api/intraday/candles/) | 此接口不能當多年歷史回補介面；未完成分鐘、無成交是否省略、缺棒與零量棒的契約仍待確認。 |

**官方頁面有覆蓋描述不一致：**歷史端點文件列 2023-05-23 起，但官方首頁 FAQ 的搜尋索引仍描述近三十日分 K。這可能是頁面更新不同步，本次未證明原因；需以供應商確認及所選帳戶的一個較舊交易日小查詢解決，不能自行選較有利的敘述當保證。[歷史端點](https://developer.fugle.tw/docs/data/http-api/historical/candles/)、[官方首頁 FAQ](https://developer.fugle.tw/)

2026-10-26 仍可在官方首頁的搜尋索引重現上述 FAQ 描述，直接讀首頁未取得可解析內文，故未將衝突標為已解決。另確認 `technical/rsi` 的分鐘指標只回傳近 30 日且不接受指定起訖；這是技術指標端點的限制，不能套用為 `historical/candles` 的歷史上限，也不能用它解釋首頁衝突已解決。[RSI 端點](https://developer.fugle.tw/docs/data/http-api/technical/rsi/)

Fugle 總體聲明另寫成交量值不含零股及鉅額，但日內端點明確有 `oddlot` 選項；因此應逐端點保存交易類別，不將一般行情聲明直接套到零股端點，也不將不同口徑的日量與分鐘量強制對平。[聲明](https://developer.fugle.tw/docs/data/intro/)、[日內 API](https://developer.fugle.tw/docs/data/http-api/intraday/candles/)

### Shioaji：historical `api.kbars()`

| 面向 | 官方文件確認的內容 | 尚待確認／實作注意 |
| --- | --- | --- |
| 歷史與市場 | 股票歷史起始列 2020-03-02；查詢接受 STK、TSE／OTC 合約，Kbars 單次不得超過 30 天。[歷史行情](https://sinotrade.github.io/zh/tutor/market_data/historical/) | 這是單次窗口，非只提供最近 30 天。興櫃、下市與變更代碼標的的完整覆蓋未證明。 |
| 頻率與時間 | 官方 repository 文件指定歷史 1 分 K；Python `ts` 為奈秒編碼，直接解碼是台灣牆鐘時間，應附 Asia/Taipei，不能先視為 UTC 再加八小時。[MARKET_DATA.md](https://github.com/Sinotrade/Shioaji/blob/master/plugins/shioaji/skills/shioaji/references/MARKET_DATA.md) | 與歷史教學頁籠統稱 Unix timestamp 相比，採更具體的行情時間說明；取得樣本後仍驗證開收盤時間。 |
| 分鐘區間 | 同一文件定義歷史棒為右標，一般區間 `[ts−1分鐘, ts)`；股票 13:30 收盤集合競價歸 13:30 棒，須單獨處理邊界。[MARKET_DATA.md](https://github.com/Sinotrade/Shioaji/blob/master/plugins/shioaji/skills/shioaji/references/MARKET_DATA.md) | `09:01` 棒完整後才能供策略讀取；不要因左移畫圖標籤而提前成交。 |
| 量與缺口 | 官方重聚範例以股票 tick 的張數加總 Volume、價格×量×1,000 算 Amount；部分回應可能含零量前值延續棒。[MARKET_DATA.md](https://github.com/Sinotrade/Shioaji/blob/master/plugins/shioaji/skills/shioaji/references/MARKET_DATA.md) | 這支持一般整股樣本的量單位；其他商品需各自驗證。零量延續棒不能當有成交或可成交的證據。 |
| 調整方式 | `kbars` 公開參數沒有 adjusted 選項。[歷史行情](https://sinotrade.github.io/zh/tutor/market_data/historical/) | 參數缺席不能證明 raw／還原方式；除權息、減資、分割前後的價量處理待確認。 |

歷史與即時 K 棒不可共用未區分的時間解碼：官方即時證券 KBar 說明為分鐘結束後推送，`time` 標示該棒起始時間；它不是上述歷史右標語意。[即時 KBar](https://sinotrade.github.io/zh/tutor/market_data/streaming/stocks/)

2026-10-24 查核的官方 `MARKET_DATA.md` 檔案 blob SHA 為 `b78a9132f4d709d6544390c02eb55969bdf35676`（透過 GitHub 唯讀工具取得）；2026-10-26 重讀仍明示台灣牆鐘、右標分鐘及收盤邊界規則，本輪工具未回傳 blob SHA，不冒稱版本未變。`master` URL 會改動，後續能力報告需記錄 SDK 版本、來源文件版本及實際回應觀察，不能將今日文件保證回推到過去 SDK／後端版本。

### TWSE：資訊服務與 Data E-Shop 成交檔

| 面向 | 官方文件確認的內容 | 尚待確認／實作注意 |
| --- | --- | --- |
| 來源類型 | TWSE 資訊服務包含集中市場歷史委託／成交／揭示資料，非現成免費分鐘 API。[資訊服務](https://www.twse.com.tw/zh/products/information/information.html) | 上櫃不能由 TWSE 集中市場覆蓋推論；另需 TPEx 或有該市場授權的供應商。 |
| 歷史區間 | 成交檔列 2006-01-01 起，**不提供最近一年**，客製產製至少七工作天。[成交檔](https://eshop.twse.com.tw/zh/product/detail/0000000063ce6ab00163d860b694000a) | 不適合作為最近一年盤中驗證的唯一來源；與其他來源接續須先核對口徑。 |
| 資料格式 | 2025-04-01 起格式為 68 bytes，含交易日、證券代號、買賣別、交易類別、12 碼成交時間、序號、價格、成交股數；類別區分普通、鉅額、零股。文件說明資料已經錯帳調整及綜合帳戶重分配。[官方格式 DOCX](https://eshop.twse.com.tw/uploadFile/upload/8a82e9e69c3aecea019da8f6cf7a0157.docx) | 此處錯帳調整不等於除權息還原。需確認買賣雙側去重鍵、時間編碼／時區、價格小數規則與調整政策；直接逐列加總可能有重複計量風險。 |
| 分鐘與缺口 | 商品是成交檔，非供應商預聚合分鐘 OHLCV。[成交檔](https://eshop.twse.com.tw/zh/product/detail/0000000063ce6ab00163d860b694000a) | 分鐘起訖、零成交分鐘、收盤撮合及可用時刻需自行定義並留版；無紀錄不等於傳輸缺口。 |
| 存取限制 | 500MB 以下以有限下載次數的網址遞送，較大檔案另行聯繫。[成交檔](https://eshop.twse.com.tw/zh/product/detail/0000000063ce6ab00163d860b694000a) | 沒有從此商品頁查得一般行情 API rate limit；不可杜撰每分鐘額度。 |

格式 DOCX 以公開網址讀入記憶體解析；沒有下載其連結的行情 Sample-mth。樣本可見不代表可提交到公開 repository；樣本留存、團隊使用與測試散布仍待授權確認。

## 2. 費用、憑證與保存／共用權限

| 候選 | 價格與技術存取 | 保存及少數固定成員共用 |
| --- | --- | --- |
| Fugle 基本／開發者／進階 | 官方列個人基本會員免費、開發者 NT$1,499/月或 14,990/年、進階 NT$2,999/月或 29,990/年；歷史 API 三級均 60/min，日內分別 60/600/2,000/min。[價格](https://developer.fugle.tw/docs/pricing/) 使用行情 API key，金鑰取得須同意使用規範。[金鑰](https://developer.fugle.tw/docs/key/) | 聲明限制轉接、轉讓、再授權、傳第三人等使用，並要求遵守交易所規範；也禁止多帳號規避額度。[聲明](https://developer.fugle.tw/docs/data/intro/) **未證明免費或付費個人方案允許本專案成員共用、永久原始資料庫、快照備份或對外 CI fixture。** 必須取得適用條款／書面確認；不能以付費升級推論共用權。 |
| Shioaji | 須永豐帳戶。[開戶](https://sinotrade.github.io/zh/tutor/prepare/open_account/) API Key/Secret 可分別設定行情、帳務、交易權限與 IP；不應向成員交付帳戶秘密。[金鑰](https://sinotrade.github.io/zh/tutor/prepare/token/) 首次正式環境流程列文件簽署與測試，行情唯讀開通是否有簡化程序需帳戶方確認。[前置作業](https://sinotrade.github.io/zh/tutor/prepare/terms/) | 官方建議歷史盤後查詢並自行快取，這支持本地快取的技術使用方式，**不是永久保存或多人再提供行情的完整授權**。[使用限制](https://sinotrade.github.io/zh/tutor/limit/) 首頁宣傳免費註冊，但未查得本用途的獨立歷史資料價目／共用合約；不可宣稱多人研究總成本必然為零。[官方總覽](https://sinotrade.github.io/zh/) |
| TWSE 成交檔 | 全部股票 NT$10,000／資料月份；不是 NT$10,000 買全部歷史。商品有訂購與遞送流程。[成交檔](https://eshop.twse.com.tw/zh/product/detail/0000000063ce6ab00163d860b694000a) | 商品明示僅限內部使用，不得提供第三者、擴大使用範圍、轉售或轉讓。[成交檔](https://eshop.twse.com.tw/zh/product/detail/0000000063ce6ab00163d860b694000a) 固定朋友、不同法人或不同帳戶不自動等於採購主體的「內部」；保存年限、備份、衍生結果展示與成員邊界需另確認。 |

Shioaji 技術限額：近 30 日 API 現貨成交為零時每日 500MB，有成交按級距到 2GB／10GB，開盤日 08:00 重置；行情查詢合計 50 次／10 秒，盤中 kbars 不超過 270 次。超額可能回空值或暫停服務，故空回應要先查 usage。這些是上限，不能以刻意交易提升額度或貼限連打作為資料方案。[官方限制](https://sinotrade.github.io/zh/tutor/limit/)

**合法免費的小樣本狀態：待確認。** Fugle 有免費入口，Shioaji 有本地快取指引，TWSE 有公開格式及樣本入口；目前均沒有足夠證據宣告「可免費長期保存且供本專案少數成員共用」。若既有合約已涵蓋此用途，可提供去除個資與秘密的相關條款／授權範圍，無需提供金鑰。

## 3. 可以交給使用者決定的選項

以下是下一步選擇，並非採購建議或授權判定。

| 選項 | 適用情境 | 接下來需要的資訊 |
| --- | --- | --- |
| A：先以 Fugle 免費方案申請確認（低成本優先） | 尚無券商 API，先研究近年上市櫃一般股票 | 是否已有 Fugle 會員／行情權限；免費歷史覆蓋衝突的確認；是否允許保存固定小樣本及指定成員在單一私有伺服器研究。 |
| B：以既有 Shioaji 帳戶申請確認 | 已有永豐帳戶，希望較長分鐘歷史 | 是否已開通行情 API；是否能使用僅行情權限；保存／多人範圍與任何資料費；不要求新開戶或下單換額度。 |
| C：評估 TWSE 採購／另議團隊授權 | 可接受舊資料、明確採購主體及較高成本 | 可接受的資料月份、採購預算與主體；固定成員是否在同一授權內部；上櫃及近一年缺口如何補足。 |
| D：暫不啟用真實分鐘來源 | 不新增費用、無現成合約或尚未決定 | #28 可先做能力報告與合成 fixture；#29 真實資料匯入與 #30 真實盤中回測保持未就緒。合成資料不當行情品質證據。 |

向使用者最少詢問三組資訊：

1. **來源與既有權限：**目前有 Fugle、永豐 Shioaji，或其他已授權歷史分鐘來源嗎？只需回答名稱、方案、權限狀態，不貼 API key／密碼。
2. **使用範圍：**幾位固定成員、是否同一公司／組織、是否收費、會否顯示／匯出原始行情？需要多久保存，允許雲端備份嗎？這決定供應商需要核准的範圍。
3. **研究與預算：**起始年月、上市／上櫃、先做多少檔；預算選零新增費用、每月上限，或一次性資料採購上限。若需多年完整市場含下市標的，另確認歷史 universe。

供應商確認文字可包含：「單一私有服務，固定 N 位成員，非公開發佈；保存原始分鐘資料、不可變快照及備份供重跑回測；成員可見哪些行情／圖表／衍生結果；是否可匯出；保存期限與停用後刪除要求；是否另需每人授權或企業合約。」本次沒有代發此詢問。

## 4. 授權確認後的小樣本預檢計畫（尚未執行）

只選一個來源，先以兩檔一般股票（上市一檔、上櫃一檔）各兩個完整歷史交易日驗證；日期與代碼在真正查詢前固定，並確認落於授權與可得範圍。額外缺口、零量、錯序、重複時間與限流案例先用清楚標為合成的 fixture，不為湊測試下載全市場。

- 記錄來源、端點、SDK／文件版本、查詢參數、取得時間、實際首末時間、股票／市場、價格調整狀態、量單位與授權依據；若准許保存，再存原始回應與 hash。
- 驗證 timezone、排序／重複、OHLC 一致性、負數量與空值；保存 bar_start、bar_end、label convention 及策略可讀取時間，分開一般分鐘與收盤集合競價。
- 以來源規則判斷無成交、來源延續零量棒、暫停交易及未解釋缺口；不能默認每檔每天必有相同棒數，也不能補平後假稱原始行情完整。
- 量額對帳先確認整股／零股／鉅額口徑；企業行動調整未知時，品質報告保留 unknown，不將跨事件價格視為已驗證。
- 遇 401/403、429、quota 或空結果時分類原因並停止無界重試；不以日線降級填入分鐘結果。
- 將技術、品質與授權分欄：`not_configured`、`permission_missing`、`insufficient_data`、`available` 必須有證據。只有來源、合法存取、保存／成員範圍、樣本及成本皆確認後，才可進 #29 的真實資料保存；#30 另驗證重跑一致與不讀未來資料。

以上為本專案建議的驗收設計，非供應商保證。當前結論仍為 **來源未選定、權限未核准、樣本未驗證**。
