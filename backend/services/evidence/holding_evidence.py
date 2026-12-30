"""Assemble cited public information without importing any portfolio or trading code."""
from datetime import date
import hashlib
import json

from backend.services.evidence.listed_disclosures import DisclosureUnavailable, listed_disclosures
from backend.services.evidence.listed_income import IncomeUnavailable, listed_income
from backend.services.evidence.listed_revenue import RevenueUnavailable, listed_revenues

MAX_NOTICES = 4
EXCERPT_LIMIT = 3200


def _growth(value):
    return '無可比基期' if value is None else f'{value:+.2%}'


def _monthly(report, row):
    text = (f"{row['name']}（{row['industry']}）{report['period']} 月營收 {row['revenue']:,} 千元，"
            f"年增率 {_growth(row['yoy'])}，月增率 {_growth(row['mom'])}。")
    for label, field in [('去年同期', 'prior_year_revenue'), ('上月', 'prior_month_revenue')]:
        if row[field] is not None:
            text += f"{label}營收 {row[field]:,} 千元。"
    return dict(kind='revenue', published=report['published'], source=report['source'], text=text)


def _taiwan(symbol, issues):
    from backend.services.evidence.research_archive import recent_disclosures

    documents = []
    try:
        report = listed_revenues()
        monthly = next((row for row in report['rows'] if row['symbol'] == symbol), None)
        if monthly:
            documents.append(_monthly(report, monthly))
            if report['stale']:
                issues.append('本期月營收尚未齊全，僅列出上期資料。')
        else:
            issues.append('最新上市公司營收報表沒有此標的。')
    except RevenueUnavailable:
        issues.append('無法核對最新月營收。')

    try:
        report = listed_income()
        row = next((row for row in report['rows'] if row['symbol'] == symbol), None)
        if row:
            documents.append(dict(kind='income', published=report['published'], source=report['source'],
                                  text=row['text']))
        else:
            issues.append('上市一般業損益表沒有此標的，金融業或 ETF 等商品可能不適用。')
    except IncomeUnavailable:
        issues.append('無法核對最新一般業損益表。')

    notices = {}
    try:
        daily = listed_disclosures()
        for row in daily['rows']:
            if row['symbol'] == symbol:
                notices[row['announced_at'], row['subject']] = dict(
                    row, source=daily['source'], published=daily['published'])
    except DisclosureUnavailable:
        issues.append('未取得最新公告批次，歷史公告可能不完整。')
    for row in recent_disclosures(symbol):
        if row['symbol'] == symbol:
            notices.setdefault((row['announced_at'], row['subject']), row)
    if not notices:
        issues.append('已收集的公告中找不到這家公司，無法推論近期沒有事件。')
    if len(notices) > MAX_NOTICES:
        issues.append(f'只列出發言時間最近的 {MAX_NOTICES} 則公告。')
    for key in sorted(notices, reverse=True)[:MAX_NOTICES]:
        row = notices[key]
        documents.append(dict(kind='disclosure', published=row['published'], source=row['source'],
                              announced_at=row['announced_at'],
                              text=f"{row['name']}｜{row['subject']}\n{row['description']}"))
    return documents


def public_material(currency, symbol):
    issues = []
    if currency == 'TWD':
        documents = _taiwan(symbol, issues)
    elif currency == 'USD':
        from backend.services.evidence.sec_evidence import SECUnavailable, sec_evidence

        try:
            documents = sec_evidence(symbol)
            if not documents:
                issues.append('SEC 資料中沒有可核對的公司營收申報，ETF 等標的可能不適用。')
        except SECUnavailable:
            documents = []
            issues.append('無法取得 SEC 公司申報，請確認已設定 MME_SEC_USER_AGENT 聯絡資訊及來源可用。')
    else:
        raise ValueError('Unsupported market')

    # Explicit field allowlist. Fetched-at changes must not force another paid inference.
    refs = []
    for index, doc in enumerate(documents, start=1):
        text = doc['text']
        refs.append(dict(id=f'D{index}', kind=doc['kind'], source=doc['source'],
                         published=date.fromisoformat(doc['published']).isoformat(),
                         announced_at=doc.get('announced_at'), text=text[:EXCERPT_LIMIT],
                         truncated=len(text) > EXCERPT_LIMIT))
    return refs, issues


def revision(currency, symbol, refs):
    # TWSE may reissue the identical income statement on every trading day.
    # Period and numbers are in the document, so a fresh export alone is not new evidence.
    material = [dict(doc, published=None) if doc['kind'] == 'income' else doc for doc in refs]
    encoded = json.dumps([currency, symbol, material], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(encoded.encode()).hexdigest()
