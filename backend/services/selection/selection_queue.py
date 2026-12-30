"""Local, account-specific ordering. Never persisted with the public market batch."""
from sqlalchemy import select

from backend.config import get_settings
from backend.db.models.stock import Stock
from backend.db.models.watchlist import ResearchExclusion, WatchlistItem
from backend.services.portfolio import personal_assets
from backend.services.selection import selection_engine
from backend.services.portfolio.holding_technicals import holding_technicals


def _holdings(owner):
    try:
        saved = personal_assets.read_assets()
        if saved['snapshot']:
            positions = saved['snapshot']['summaries'][owner]['positions']
            return {p['symbol'] for p in positions if p['currency'] == 'TWD'}, (
                '持股快照超過 48 小時，請先核對部位。' if saved['stale'] else None)
    except (OSError, personal_assets.AssetError, KeyError, TypeError):
        return set(), '無法讀取持股，暫時只依關注與市場排序。'
    return set(), '尚未匯入持股，暫時只依關注與市場排序。'


def _supported(validation, route):
    # Fixed 20-session horizon, selected before inspecting returns.
    result = validation['out_of_sample']['routes'][route]['20']
    return (result['sufficient'] and result['non_overlapping_windows'] >= 2
            and result['mean'] is not None and result['mean'] > 0
            and result['excess'] is not None and result['excess'] > 0)


def _order(item):
    best_rank = min((hit['rank'] for hit in item['hits']), default=999)
    return (item['priority'], not item['warning'], not item['update'], not item['supported'],
            not item['new_signal'], -len(item['hits']), best_rank, item['code'])


def prioritize(batch, validation, held, watching, hidden, technicals):
    companies = batch['companies']
    evidence = set(batch['evidence'])
    candidates = []
    for code in set(companies) | held | watching:
        owned, watched = code in held, code in watching
        if code in hidden and not owned:
            continue
        tech = technicals.get(code, {})
        warning = tech.get('level') == 'warning' and tech.get('as_of') == batch['as_of']
        update = batch['changes'].get(code)
        dropped = batch['dropped'].get(code, [])
        company = companies.get(code)
        if not company and not (warning or update or dropped):
            continue
        hits = company['hits'] if company else []
        new = any(h['new'] for h in hits)
        backed = [h for h in hits if validation and _supported(validation, h['route'])]
        personal_alert = warning or update or dropped or new
        priority = 'P0' if owned and personal_alert else 'P1' if watched and personal_alert else 'P2'
        reasons = [tech['explanation']] if warning else []
        if update:
            reasons.append(update)
        if dropped:
            reasons.append('退出前 20 名｜' + '、'.join(dropped))
        if new:
            reasons.append('新進策略前 20 名')
        for hit in backed:
            label = batch['routes'][hit['route']]['label']
            sample = validation['out_of_sample']['routes'][hit['route']]['20']
            reasons.append(f"{label} 20 日樣本外平均淨報酬 {sample['mean']:+.2%}，同期基準 {sample['benchmark']:+.2%}")
        if not reasons:
            reasons.append('符合選股條件，待後續證據')
        candidates.append(dict(
            code=code, hits=hits, name=company['name'] if company else tech.get('name') or code,
            industry=company['industry'] if company else None,
            close=company['close'] if company else tech.get('close') if tech.get('as_of') == batch['as_of'] else None,
            held=owned, watching=watched, warning=warning, update=update, new_signal=new,
            priority=priority, why=reasons, supported=bool(backed), has_evidence=code in evidence,
            new_supported=any(h['new'] for h in backed),
        ))
    candidates.sort(key=_order)
    queue = [c['code'] for c in candidates[:10]]
    # A technical alert alone is not a reason to ask a language model about unchanged documents.
    focus = [c['code'] for c in candidates[:10] if c['has_evidence'] and
             (c['update'] or c['new_supported'])][:3]
    return candidates, queue, focus


def view(db, member_id, owner, batch, validation):
    if not batch:
        return dict(owner=owner, batch_id=None, message='尚無選股紀錄，請更新選股。')
    notices = []
    stale = selection_engine.freshness(batch)
    if stale:
        notices.append(stale)
    if not batch['eligible']:
        notices.append('沒有股票具備至少 21 筆完整日線，且近 20 日每日成交額達 1 億元。請檢查行情涵蓋範圍。')
    else:
        for info in batch['routes'].values():
            if not info['evaluated']:
                notices.append(f"{info['label']}缺少可評估股票，需要 {info['minimum_history']} 筆連續日線。")
    if batch['confirmed'] < batch['universe']:
        notices.append(f"有 {batch['universe'] - batch['confirmed']} 檔缺可用的當日行情。")
    feeds = {'revenue': '月營收', 'income': '損益表', 'disclosures': '公告'}
    for key, label in feeds.items():
        if batch['feeds'].get(key) == 'failed':
            notices.append(f'{label}最近抓取失敗，僅使用時效內存檔。')
        elif not batch['sources'][key]:
            notices.append(f'缺少符合本次時間範圍的{label}，無法推論沒有相關事件。')
    settings = get_settings()
    comparable = validation and validation.get('batch_id') == batch['batch_id'] and (
        validation['costs']['fee_rate'], validation['costs']['tax_rate']
    ) == (settings.default_fee_rate, settings.default_tax_rate)
    if validation and not comparable:
        notices.append('歷史驗證的日期或成本與本批不同，請重新驗證。')
    held, issue = _holdings(owner)
    if issue:
        notices.append(issue)
    def codes(model):
        return set(db.scalars(select(Stock.code).join(model).where(model.user_id == member_id)))
    watching, hidden = codes(WatchlistItem), codes(ResearchExclusion)
    technicals = holding_technicals(db, sorted(held | (watching - hidden)))
    candidates, queue, focus = prioritize(batch, validation if comparable else None, held, watching, hidden, technicals)
    public = {k: v for k, v in batch.items() if k not in ('companies', 'changes', 'dropped', 'evidence')}
    return dict(**public, owner=owner, candidates=candidates, queue=queue, focus=[] if stale else focus,
                validation=validation, validation_current=bool(comparable), stale=bool(stale), notices=notices)
