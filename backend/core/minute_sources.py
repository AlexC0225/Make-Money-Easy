"""Public documentation inventory; not account, retention, or sharing permission."""

FUGLE_HISTORY = 'https://developer.fugle.tw/docs/data/http-api/historical/candles/'
FUGLE_PRICING = 'https://developer.fugle.tw/docs/pricing/'
FUGLE_TERMS = 'https://developer.fugle.tw/docs/data/intro/'
SHIOAJI_HISTORY = 'https://sinotrade.github.io/zh/tutor/market_data/historical/'
SHIOAJI_LIMITS = 'https://sinotrade.github.io/zh/tutor/limit/'
SHIOAJI_TIME = 'https://github.com/Sinotrade/Shioaji/blob/master/plugins/shioaji/skills/shioaji/references/MARKET_DATA.md'
TWSE_FILES = 'https://eshop.twse.com.tw/zh/product/detail/0000000063ce6ab00163d860b694000a'


def _field(value, source_url):
    return {'value': value, 'source_url': source_url}


def minute_source_catalog():
    sources = [
        {'id': 'fugle', 'name': 'Fugle 歷史行情', 'fields': {
            'history_range': _field('分鐘文件列自 2023-05-23；首頁 FAQ 仍有近 30 日描述，實際帳戶覆蓋未驗證。', FUGLE_HISTORY),
            'frequency': _field('1、3、5、10、15、30、60 分鐘；單次區間須小於一年。', FUGLE_HISTORY),
            'stock_scope': _field('上市櫃個股、ETF、指數與興櫃；個別股票與下市標的仍需驗證。', FUGLE_PRICING),
            'timezone': _field('範例含 +08:00；分鐘起訖及收盤邊界尚待確認。', FUGLE_HISTORY),
            'adjustment': _field('adjusted 僅日／週／月有效；分鐘企業行動處理未確認。', FUGLE_HISTORY),
            'rate_limits': _field('個人各方案歷史行情均 60 次／分鐘；實際帳戶額度另驗證。', FUGLE_PRICING),
            'retention_permission': _field('本工作區的長期保存與備份權限未確認；API 可讀取不代表可永久保存。', FUGLE_TERMS),
            'member_sharing_permission': _field('固定成員共用未確認；個人方案不等於團隊授權。', FUGLE_TERMS),
            'cost_conditions': _field('個人基本免費、開發者 NT$1,499／月、進階 NT$2,999／月；本用途成本與方案未選定。', FUGLE_PRICING),
        }},
        {'id': 'shioaji', 'name': '永豐 Shioaji', 'fields': {
            'history_range': _field('股票歷史自 2020-03-02；單次最多 30 天，非僅近 30 天。', SHIOAJI_HISTORY),
            'frequency': _field('歷史 1 分鐘 K 棒；實際帳戶與標的樣本未驗證。', SHIOAJI_TIME),
            'stock_scope': _field('上市／上櫃證券合約；興櫃與下市覆蓋未確認。', SHIOAJI_HISTORY),
            'timezone': _field('歷史 ts 為台灣牆鐘奈秒、右標區間；13:30 收盤集合競價需另處理。', SHIOAJI_TIME),
            'adjustment': _field('公開 kbars 參數沒有調整選項；不能因此認定價格已還原或未還原。', SHIOAJI_HISTORY),
            'rate_limits': _field('基礎每日 500MB；行情合計 50 次／10 秒，盤中 kbars 上限 270 次；超額可能空值。', SHIOAJI_LIMITS),
            'retention_permission': _field('官方有本地快取指引；本工作區長期保存與備份權限未確認。', SHIOAJI_LIMITS),
            'member_sharing_permission': _field('固定成員共用範圍未確認，須由既有帳戶確認適用條款。', SHIOAJI_LIMITS),
            'cost_conditions': _field('需要永豐帳戶與行情權限；本用途資料費與成員共用費用未確認。', 'https://sinotrade.github.io/zh/tutor/prepare/open_account/'),
        }},
        {'id': 'twse_trade_file', 'name': 'TWSE 成交檔', 'fields': {
            'history_range': _field('自 2006-01-01；不提供最近一年，產製至少七工作天。', TWSE_FILES),
            'frequency': _field('逐筆成交檔，並非現成分鐘 API；需另定義聚合規則。', TWSE_FILES),
            'stock_scope': _field('集中市場；不得推定涵蓋上櫃。', TWSE_FILES),
            'timezone': _field('檔案有交易日及成交時間；解碼時區與邊界需以格式及合法樣本確認。', TWSE_FILES),
            'adjustment': _field('有錯帳處理說明；企業行動價格調整仍須確認。', TWSE_FILES),
            'rate_limits': _field('訂購／檔案交付，沒有本案可用的即時 API 額度。', TWSE_FILES),
            'retention_permission': _field('限採購主體內部使用；保存期限與備份範圍未確認。', TWSE_FILES),
            'member_sharing_permission': _field('不得提供第三者；固定成員是否屬於同一內部授權未確認。', TWSE_FILES),
            'cost_conditions': _field('全部股票 NT$10,000／資料月份；未選定月份、預算或採購主體。', TWSE_FILES),
        }},
    ]
    return [{**source, 'verification': 'documentation_only', 'checked_on': '2026-10-26'} for source in sources]
