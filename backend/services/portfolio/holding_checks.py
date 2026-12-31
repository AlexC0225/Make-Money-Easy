"""Account-specific observations assembled at read time. No order or portfolio writes."""
from hashlib import sha256
from math import fsum

from backend.services.market import daily_data_readiness
from backend.services.market.us_daily import NY
from backend.services.portfolio import holding_markets, holding_plans, personal_assets as assets


RULES = {'low10': ('前 10 日低點', 11), 'low20': ('前 20 日低點', 21), 'sma200': ('200 日均線', 200)}
LEVELS = {'low10': 'support10', 'low20': 'support20', 'sma200': 'sma200'}
DAILY_MOVE = 0.05
CONCENTRATION = 0.20
ACCOUNT_SOURCE = '本機試算表快照'
PLAN_SOURCE = '本人確認的持有計畫'


def _item(row, kind, state, key, title, detail, next_check, source, as_of):
    identity = '|'.join((row['owner'], row['currency'], row['symbol'], kind, key))
    row['items'].append(dict(id=sha256(identity.encode()).hexdigest()[:24], kind=kind, state=state,
                             title=title, detail=detail, next_check=next_check, source=source, as_of=as_of))


def _gap(row, key, message, source, as_of=None):
    row['gaps'].append(message)
    _item(row, 'gap', 'unknown', key, '資料待核對', message, '取得完整資料後再核對。', source, as_of)


def _threshold(bars, rule):
    size = RULES[rule][1]
    if len(bars) < size:
        return None
    if rule == 'sma200':
        return fsum(b.close_price for b in bars[-size:]) / size
    return min(b.low_price for b in bars[-size:-1])


def _episode(bars, rule):
    """A rolling low falls after a break. Keep the original breach visible until recovery."""
    active = triggered_on = None
    for end in range(RULES[rule][1], len(bars) + 1):
        threshold = _threshold(bars[:end], rule)
        latest = bars[end - 1]
        if active and latest.close_price >= (threshold if rule == 'sma200' else active[1]):
            active = None
        if latest.close_price < threshold:
            triggered_on = triggered_on or latest.trade_date.isoformat()
            active = active or (triggered_on, threshold)
        else:
            triggered_on = None
    return active, triggered_on


def _price_checks(row, evidence, trusted, shares):
    bars = evidence.bars
    rule = row['exit_rule']
    if not bars:
        _gap(row, 'price', evidence.issue, evidence.source, evidence.expected)
    else:
        row.update(as_of=bars[-1].trade_date.isoformat(), close=bars[-1].close_price)
        needed = max(21, RULES[rule][1]) if rule else 21
        if len(bars) < needed:
            _gap(row, 'history', f'有 {len(bars)} 筆連續收盤，完成所有價格檢查需 {needed} 筆。',
                 evidence.source, row['as_of'])
    # For simultaneous price alerts, lead with the specific level that was crossed.
    _check_thresholds(row, evidence, trusted)
    if bars and len(bars) >= 2:
        delta = row['close'] - bars[-2].close_price
        change = delta / bars[-2].close_price
        row['change_pct'] = change
        if trusted:
            row['impact_estimate'] = round(delta * shares, 8)
        if abs(change) >= DAILY_MOVE:
            _item(row, 'price', 'new', 'move:' + row['as_of'], f'單日漲跌 {change:+.2%}',
                  f"單日 {change:+.2%}，前收 {bars[-2].close_price:g}，本次收盤 {row['close']:g} {row['currency']}。",
                  '核對公告、除權息及拆併股後再判讀。', evidence.source, row['as_of'])


def _check_thresholds(row, evidence, trusted):
    bars, rule = evidence.bars, row['exit_rule']
    observed = bars or evidence.previous
    if not observed:
        return
    day = observed[-1].trade_date.isoformat()
    close = observed[-1].close_price
    for name in ('low20', 'low10', 'sma200'):
        if name == 'sma200' and rule != name:
            continue
        label = RULES[name][0]
        threshold = _threshold(observed, name)
        if threshold is None:
            continue
        if bars:
            row[LEVELS[name]] = threshold
        if name == rule and bars and trusted:
            row['exit_threshold'] = threshold
            row['exit_status'] = 'triggered' if close < threshold else 'clear'
        active, triggered_on = _episode(observed, name)
        if not active:
            continue
        start, support = active
        state = 'new' if bars and day == start else 'ongoing'
        key = name + ':' + start
        if name == rule and row['exit_status'] == 'triggered':
            state = 'new' if triggered_on == day else 'ongoing'
            _item(row, 'exit', state, f"{name}:{triggered_on}:{row['plan_version']}", '已觸發退出條件',
                  f'收盤 {close:g} 低於已確認的{label} {threshold:g}。',
                  '核對持有計畫及原始行情，系統不會下單。', evidence.source, day)
        elif name != 'sma200':
            if close < threshold:
                title = f'跌破{label}'
                detail = f'收盤 {close:g} 低於{label} {threshold:g}。'
            else:
                title = f'尚未回到 {support:g}'
                detail = f'{start} 跌破當時的{label} {support:g}，最近收盤 {close:g}。'
            if not bars:
                title = '上次核對時' + title
                detail += '缺少最新行情，尚無法確認現況。'
            _item(row, 'price', state, key, title, detail, '確認下次收盤能否收復原低點。', evidence.source, day)
        else:
            _item(row, 'price', 'ongoing', key, f'最近核對時低於{label}', f'收盤 {close:g}，均線 {threshold:g}。',
                  '取得最新資料後再核對計畫。', evidence.source, day)


def _event_checks(row, evidence, today):
    if evidence.event_issue:
        _gap(row, 'event', evidence.event_issue, evidence.event_scope, evidence.event_as_of)
    seen = set()
    for event in evidence.events:
        key = event['key'] + ':' + event['text']
        if key in seen:
            continue
        seen.add(key)
        published = event['published']
        state = 'new' if published == today else 'review'
        _item(row, 'event', state, key, event['text'], evidence.event_scope,
              '核對原文、後續更正和持有理由。', event['source'], published)


def _check(owner, summary, position, entry, evidence, imported_at, account_issue, today):
    plan = (entry or {}).get('plan', {})
    rule = plan.get('exit_rule')
    weight = float(position['weight'])
    row = dict(owner=owner, symbol=position['symbol'], currency=position['currency'], weight=weight,
               source=evidence.source, instrument_type=evidence.instrument_type, expected_date=evidence.expected,
               as_of=None, close=None, change_pct=None,
               support10=None, support20=None, sma200=None, impact_estimate=None,
               event_scope=evidence.event_scope, event_as_of=evidence.event_as_of, plan_version=(entry or {}).get('version'),
               exit_rule=rule, exit_status='unknown' if rule else 'unconfirmed', exit_threshold=None, items=[], gaps=[])
    if account_issue:
        _gap(row, 'snapshot', account_issue, ACCOUNT_SOURCE, imported_at)
    if entry is None:
        row['exit_status'] = 'unknown'
        _gap(row, 'plan', '個人計畫無法讀取，暫停退出規則判斷。', PLAN_SOURCE)
    if summary['total_twd'] <= 0:
        _gap(row, 'allocation', '總資產非正值，無法核對部位比重。', ACCOUNT_SOURCE, imported_at)
    elif weight >= CONCENTRATION:
        _item(row, 'allocation', 'review', 'concentration', f'單檔占帳戶 {weight:.2%}',
              '占含現金總資產達 20%，僅反映這次快照。', '核對這筆部位是否符合預期配置。',
              ACCOUNT_SOURCE, imported_at)
    _price_checks(row, evidence, not account_issue, float(position['shares']))
    _event_checks(row, evidence, today)
    if plan and any(plan.get(field) for field in ('reasons', 'thesis', 'review', 'invalidation')):
        _item(row, 'plan', 'review', entry['version'], '已記錄持有理由',
              '、'.join(plan['reasons']) or '已記錄個人條件。', '對照計畫中的理由、檢查點與失效條件。',
              PLAN_SOURCE, entry['version'])
    if row['exit_status'] == 'triggered':
        row.update(level='warning', status='已觸發退出條件')
    elif row['gaps']:
        row.update(level='unknown', status='部分資料待核對')
    elif any(i['kind'] in ('price', 'allocation', 'event') for i in row['items']):
        row.update(level='warning', status='有待留意項目')
    else:
        row.update(level='normal', status='目前未見價格或配置警訊')
    return row


def read_checks(db):
    snapshot, plans = holding_plans.current(allow_unavailable=True)
    if not snapshot:
        return dict(imported_at=None, checks={})
    stamp = snapshot['imported_at']
    sync = assets.sync_attempt(snapshot)
    account_issue = None
    if sync and sync['failed']:
        account_issue = '最近一次同步失敗，沿用上次成功快照。'
    elif sync and sync['status'] == 'unknown':
        account_issue = '最近一次同步紀錄無法確認，沿用上次成功快照。'
    elif assets.snapshot_stale(snapshot):
        account_issue = '試算表或快照已超過 48 小時。'
    now = daily_data_readiness.market_now()
    positions = [(owner, summary, pos) for owner, summary in snapshot['summaries'].items()
                 for pos in summary['positions']]
    tw = {p['symbol'] for _, _, p in positions if p['currency'] == 'TWD'}
    us = {p['symbol'] for _, _, p in positions if p['currency'] == 'USD'}
    long_rule = any((plans or {}).get(holding_plans.key(o, p), {}).get('plan', {}).get('exit_rule') == 'sma200'
                    for o, _, p in positions if p['currency'] == 'TWD')
    evidence = dict(TWD=holding_markets.taiwan_evidence(db, tw, now, 260 if long_rule else 90),
                    USD=holding_markets.us_evidence(us, now))
    today = dict(TWD=now.date().isoformat(), USD=now.astimezone(NY).date().isoformat())
    checks = {}
    for owner, summary, position in positions:
        code = holding_plans.key(owner, position)
        currency = position['currency']
        facts = evidence[currency][position['symbol']]
        entry = plans.get(code, {}) if plans is not None else None
        checks[code] = _check(owner, summary, position, entry, facts, stamp, account_issue, today[currency])
    return dict(imported_at=stamp, checks=checks)
