"""Daily cross-sectional screens shared by research and historical replay."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from math import isfinite
import re
from statistics import median
from zoneinfo import ZoneInfo


ROUTES = {
    'growth': '基本面成長',
    'industry': '產業趨勢',
    'event': '事件驅動',
    'momentum': '動能交易',
    'pattern': '技術型態',
}
_LIMIT = 20
_TAIPEI = ZoneInfo('Asia/Taipei')


@dataclass(frozen=True, slots=True)
class _Price:
    close: float
    change20: float
    change60: float
    ma20: float
    ma60: float
    volume_ratio: float
    ceiling: float
    floor: float


@dataclass(frozen=True, slots=True)
class _Sector:
    count: int
    change20: float
    breadth: float


@dataclass(frozen=True, slots=True)
class _Excluded:
    reason: str
    missing: bool = False


def _price(bars, as_of):
    # Continuity, price validity and liquidity are checked once upstream.
    if len(bars) < 65 or bars[-1].trade_date != as_of:
        return None
    previous = bars[-21:-1]
    close = bars[-1].close_price
    base20, base60 = bars[-21].close_price, bars[-61].close_price
    return _Price(
        close, (close - base20) / base20, (close - base60) / base60,
        sum(b.close_price for b in bars[-20:]) / 20,
        sum(b.close_price for b in bars[-60:]) / 60,
        bars[-1].volume * 20 / sum(b.volume for b in previous),
        max(b.high_price for b in previous), min(b.low_price for b in previous),
    )


def _sector(prices):
    return _Sector(len(prices), median(p.change20 for p in prices),
                   sum(p.close > p.ma20 for p in prices) / len(prices))


def _points(weight, ratio):
    return weight * max(0.0, min(1.0, ratio))


def _hit(score, reasons, risk):
    return dict(score=round(score, 2), reasons=reasons, risks=[risk])


@lru_cache(maxsize=2048)
def _timestamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError('Missing time zone')
    return stamp.astimezone(_TAIPEI)


def _available(row, code, as_of):
    """Reject rows that had not actually been collected by the Taipei cutoff."""
    if not row or row.get('symbol', code) != code:
        return False
    try:
        published = date.fromisoformat(row['published'])
        fetched = _timestamp(row['fetched_at'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return published <= fetched.date() <= as_of


def _growth(code, reports, as_of):
    monthly = reports.get('revenue', {}).get(code)
    income = reports.get('income', {}).get(code)
    if not _available(monthly, code, as_of):
        return _Excluded('缺可核對月營收', missing=True)
    if not _available(income, code, as_of):
        return _Excluded('缺可核對損益表', missing=True)
    use_gross = income.get('operating_income') is None
    try:
        yoy, mom = float(monthly['yoy']), float(monthly['mom'])
        profit = float(income['gross_profit' if use_gross else 'operating_income'])
        revenue = float(income['revenue'])
        if revenue <= 0 or not all(map(isfinite, (yoy, mom, revenue, profit))):
            raise ValueError
    except (KeyError, TypeError, ValueError, OverflowError):
        return _Excluded('營收比較基期或獲利欄位不足', missing=True)
    margin = profit / revenue
    if yoy < 0.15:
        return _Excluded('月營收年增未達 15%')
    if mom <= 0:
        return _Excluded('月營收未較上月成長')
    label, floor, cap = ('毛利率', 0.20, 0.40) if use_gross else ('營益率', 0.05, 0.20)
    if margin < floor:
        return _Excluded(f'{label}未達 {floor:.0%}')
    score = _points(50, yoy / 0.60) + _points(20, mom / 0.20) + _points(30, margin / cap)
    return _hit(score, [
        f'{monthly.get("period", monthly["published"])} 月營收年增 {yoy:.2%}、月增 {mom:.2%}',
        f'{income.get("period", income["published"])} 損益表{label} {margin:.2%}',
    ], '缺營業利益，僅檢查毛利率，需另查費用。' if use_gross else
        '單月可能受低基期或季節性影響，報表比率無法證明單季改善。')


def _industry(price, name, sector, benchmark):
    if sector is None:
        return _Excluded('缺明確產業別', missing=True)
    if sector.count < 3:
        return _Excluded('同產業有效樣本少於 3 檔', missing=True)
    excess = sector.change20 - benchmark
    if sector.change20 <= 0 or excess < 0.01 - 1e-12:
        return _Excluded('產業中位報酬未轉正或領先不足 1 個百分點')
    if sector.breadth < 0.60:
        return _Excluded('產業站上 20 日線比率未達 60%')
    if price.close <= price.ma20 or price.change20 < sector.change20:
        return _Excluded('個股未站上 20 日線或落後產業中位數')
    score = (_points(35, excess / 0.12) + _points(30, sector.breadth)
             + _points(35, (price.change20 - sector.change20) / 0.20))
    return _hit(score, [
        f'{name} {sector.count} 檔近 20 日報酬中位數 {sector.change20:.2%}，全池 {benchmark:.2%}',
        f'產業 {sector.breadth:.1%} 站上 20 日線，個股站上且近 20 日報酬 {price.change20:.2%}',
    ], '產業統計只涵蓋通過資料和流動性檢查的股票，樣本少時易受單一公司影響。')


def _momentum(price, benchmark):
    excess = price.change20 - benchmark
    if price.change20 < 0.05 or price.change60 <= 0:
        return _Excluded('20 日報酬未達 5% 或 60 日報酬未轉正')
    if excess < 0.03 - 1e-12:
        return _Excluded('20 日報酬領先全池中位數不足 3 個百分點')
    if not price.close > price.ma20 > price.ma60:
        return _Excluded('收盤、20 日線、60 日線未依序由高到低排列')
    if price.volume_ratio < 1.2:
        return _Excluded('當日量未達前 20 日均量的 1.2 倍')
    score = (_points(45, excess / 0.20) + _points(30, price.change60 / 0.40)
             + _points(25, price.volume_ratio / 2.5))
    return _hit(score, [
        f'近 20 日報酬 {price.change20:.2%}，領先全池中位數 {excess * 100:.2f} 個百分點',
        f'近 60 日報酬 {price.change60:.2%}，收盤高於 20 日線，20 日線高於 60 日線',
        f'成交量為前 20 日均量的 {price.volume_ratio:.2f} 倍',
    ], '短線放量可能伴隨反轉，需留意相對強度回落。')


def _pattern(price):
    width = (price.ceiling - price.floor) / price.floor
    if width > 0.15:
        return _Excluded('前 20 日區間寬度超過 15%')
    if price.close <= price.ceiling or price.close <= price.ma60:
        return _Excluded('收盤未同時突破前 20 日高點及站上 60 日線')
    if price.volume_ratio < 1.5:
        return _Excluded('當日量未達前 20 日均量的 1.5 倍')
    breakout = (price.close - price.ceiling) / price.ceiling
    score = (_points(40, 1 - width / 0.15) + _points(35, price.volume_ratio / 3)
             + _points(25, breakout / 0.08))
    return _hit(score, [
        f'前 20 日區間 {price.floor:g} 至 {price.ceiling:g}，寬度 {width:.2%}',
        f'收盤 {price.close:g} 高出區間上緣 {breakout:.2%} 且站上 60 日線',
        f'成交量為前 20 日均量的 {price.volume_ratio:.2f} 倍',
    ], f'收盤若跌回 {price.ceiling:g} 或以下，突破條件失效。')


# A description may contain boilerplate or historical claims. Only the subject
# can establish a catalyst. An adverse update on the same symbol vetoes it.
_CATALYSTS = {
    '取得訂單或得標': re.compile(
        r'得標|中標通知書|(?:接獲|取得|獲得)(?:正式|重大|採購|大額)*訂單|簽訂(?:重大)?銷售合約'
    ),
    '產品取得許可': re.compile(r'(?:取得|獲得|獲發).{0,30}(?:藥品|醫療器材)許可證'),
    '正式量產': re.compile(r'正式量產'),
    '上修財測': re.compile(r'上修(?:本年度|年度|全年)?(?:財務預測|財測)'),
}
_UNCERTAIN = re.compile(
    r'擬|預計|預期|預定|預估|可能|有意|將|傳聞|報導|法說|申請|待核|未|無法|不實|疑問|資格|變更|展延|[?？]'
)
_ADVERSE = re.compile(
    r'取消|終止|解除|撤銷|撤回|暫停|失效|廢止|解約|下修|澄清|更正|否認|未得標|未獲准|不予|並非|非得標|不再'
)
_CONTRADICTION = re.compile(
    r'(?:未|無法|否認|並非|不予).{0,10}(?:得標|訂單|簽約|簽訂|許可證|量產|上修)'
    r'|(?:取消|終止|解除|撤銷|廢止).{0,10}(?:得標|訂單|合約|契約|許可證|量產)'
    r'|(?:訂單|合約|契約|許可證|量產).{0,8}(?:取消|終止|解除|撤銷|廢止)'
)


def _event(code, price, reports, as_of):
    reviewed = False
    matches = []
    for row in reports.get('disclosures', {}).get(code, []):
        if not _available(row, code, as_of):
            continue
        try:
            stamp = _timestamp(row['announced_at'])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        age = (as_of - stamp.date()).days
        if not (0 <= age < 7 and stamp.date() <= date.fromisoformat(row['published'])
                and stamp <= _timestamp(row['fetched_at'])):
            continue
        subject = ''.join(str(row.get('subject') or '').split())
        if not subject:
            continue
        reviewed = True
        description = ''.join(str(row.get('description') or '').split())
        if _ADVERSE.search(subject) or _CONTRADICTION.search(description):
            return _Excluded('近 7 日另有反向或待核對訊息')
        if _UNCERTAIN.search(subject):
            continue
        for category, pattern in _CATALYSTS.items():
            if pattern.search(subject):
                matches.append((stamp, subject, category, age))
                break
    if not reviewed:
        return _Excluded('近 7 日無可核對公告', missing=True)
    if not matches:
        return _Excluded('公告主旨未明確符合催化條件')
    stamp, subject, category, age = max(matches)
    score = (_points(60, (7 - age) / 7) + _points(20, price.change20 / 0.15)
             + _points(20, price.volume_ratio / 2))
    return _hit(score, [
        f'{stamp:%Y-%m-%d %H:%M:%S}（台北）{category}',
        subject[:120] + ('…' if len(subject) > 120 else ''),
        f'同期近 20 日報酬 {price.change20:.2%}，量為前 20 日均量的 {price.volume_ratio:.2f} 倍',
    ], '需查公告全文、實際金額與生效條件，量價可能早於公告，無法歸因。')


def screen(stocks: dict[str, dict], reports: dict, as_of: date) -> dict:
    """Screen a point-in-time, liquid universe of stocks with 65 ordered daily bars each."""
    results = {route: dict(evaluated=0, qualified=0, excluded={}, rows=[]) for route in ROUTES}
    prices, industries = {}, {}
    groups = defaultdict(list)
    for code, stock in stocks.items():
        price = _price(stock['bars'], as_of)
        if price is None:
            continue
        prices[code] = price
        name = (stock.get('industry') or '').strip()
        if name not in ('', '其他', '其他業', '未分類', '未知'):
            industries[code] = name
            groups[name].append(price)
    sectors = {name: _sector(group) for name, group in groups.items()}
    benchmark = median(p.change20 for p in prices.values()) if prices else None

    def record(route, code, outcome):
        result = results[route]
        if isinstance(outcome, _Excluded):
            counts = result['excluded']
            counts[outcome.reason] = counts.get(outcome.reason, 0) + 1
            if outcome.missing:
                return
        else:
            result['rows'].append(dict(code=code, **outcome))
        result['evaluated'] += 1

    for code in stocks:
        price = prices.get(code)
        if price is None:
            for route in ROUTES:
                record(route, code, _Excluded('缺截至評估日的 65 日行情', missing=True))
            continue
        name = industries.get(code)
        record('growth', code, _growth(code, reports, as_of))
        record('industry', code, _industry(price, name, sectors.get(name), benchmark))
        record('event', code, _event(code, price, reports, as_of))
        record('momentum', code, _momentum(price, benchmark))
        record('pattern', code, _pattern(price))

    for result in results.values():
        rows = result['rows']
        result['qualified'] = len(rows)
        result['rows'] = sorted(rows, key=lambda row: (-row['score'], row['code']))[:_LIMIT]
    return results
