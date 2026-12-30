"""Read the local daily research queue. Only --code SYMBOL --ai can request inference."""
import argparse
import json
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

if __package__:
    from .research_holding import LocalOnly, render_public
else:
    from research_holding import LocalOnly, render_public


def request(path, payload=None):
    req = Request('http://127.0.0.1:5173/api/v1/selection' + path,
                  headers={'X-MME-Request': '1', 'Content-Type': 'application/json'},
                  data=json.dumps(payload).encode() if payload is not None else None)
    with build_opener(ProxyHandler({}), LocalOnly).open(req, timeout=180) as response:
        return json.load(response)


def _rate(value):
    return '—' if value is None else f'{value:+.2%}'


def _outcomes(state, key):
    if not state['validation_current']:
        return ['本批需重新驗證']
    stage = state['validation']['out_of_sample']
    lines = []
    for days, stat in stage['routes'][key].items():
        status = '' if stat['sufficient'] else '　樣本不足'
        lines.append(f"  {days} 日　{stat['count']} 筆 / {stat['days']} 個訊號日　"
                     f"平均淨報酬 {_rate(stat['mean'])}　基準 {_rate(stat['benchmark'])}　"
                     f"超額 {_rate(stat['excess'])}　缺價 {stat['missing']}　未到期 {stat['pending']}{status}")
    return lines


def render(state, route=None):
    if not state['batch_id']:
        return state['message']
    lines = [f"{state['as_of']}　{state['owner']}　上市 {state['universe']} → 合格 {state['eligible']} "
             f"→ 跨路線去重 {state['shortlisted']} → 優先研究 {len(state['queue'])}",
             *state['notices'], '建議優先讀原文　' + ('、'.join(state['focus']) or '無需優先處理')]
    if state['validation_current']:
        out = state['validation']['out_of_sample']
        lines.append(f"\n樣本外　{out['start']} ～ {out['end']}　訊號可能重疊，未合成投組績效")
    for key, stats in state['routes'].items():
        if route and route != key:
            continue
        lines.append(f"{stats['label']}　可評估 {stats['evaluated']}　符合 {stats['qualified']}　入列 {stats['ranked']}")
        lines.extend(_outcomes(state, key))
        if route:
            lines.extend(f"  {reason}　{count} 檔" for reason, count in stats['excluded'].items())
    lines.append('\n' + (state['routes'][route]['label'] + '排名' if route else '優先研究清單'))
    items = [c for c in state['candidates'] if c['code'] in state['queue']]
    if route:
        ranks = {c['code']: h['rank'] for c in state['candidates'] for h in c['hits'] if h['route'] == route}
        items = sorted((c for c in state['candidates'] if c['code'] in ranks), key=lambda c: ranks[c['code']])
    if not items:
        lines.append('目前沒有符合條件的公司。')
    for item in items:
        lines.append(f"{item['priority']}　{item['code']} {item['name']}　" + '、'.join(item['why']))
        for hit in item['hits']:
            if not route or route == hit['route']:
                label = state['routes'][hit['route']]['label']
                lines.append(f"  {label} #{hit['rank']}　{hit['score']:.2f} 分　" + '。'.join(hit['reasons']))
                lines.extend('  留意　' + risk for risk in hit['risks'])
    return re.sub(r'[\x00-\x09\x0b-\x1f\x7f-\x9f]', '', '\n'.join(lines))


def main():
    parser = argparse.ArgumentParser(description='台股五路選股、樣本外驗證及優先研究清單')
    parser.add_argument('owner', choices=('CCC', 'YA'))
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--refresh', action='store_true', help='更新公開報表並重新選股及驗證')
    action.add_argument('--validate', action='store_true', help='只用既有報表與行情重新驗證')
    detail = parser.add_mutually_exclusive_group()
    detail.add_argument('--route', choices=('growth', 'industry', 'event', 'momentum', 'pattern'))
    detail.add_argument('--code', help='查閱本批優先清單中一檔的公開資料')
    parser.add_argument('--ai', action='store_true', help='明確要求 ChatGPT 整理一家公司，會使用方案額度')
    args = parser.parse_args()
    if args.ai and not args.code:
        parser.error('--ai 必須指定單一 --code')
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='replace')
    try:
        path = '/refresh' if args.refresh else '/validate' if args.validate else ''
        state = request(path + '?owner=' + args.owner, {} if path else None)
        if not args.code or not state['batch_id']:
            print(render(state, args.route))
            return 0 if state['batch_id'] else 2
        payload = dict(owner=args.owner, batch_id=state['batch_id'], code=args.code)
        report = request('/research', payload)
        if args.ai and report['analysis']['status'] == 'preview':
            report = request('/research', dict(payload, generate=True, expected_revision=report['revision']))
        print(report['symbol'], render_public(report))
        return 0 if report['analysis']['status'] in ('preview', 'generated', 'cached') else 2
    except HTTPError as exc:
        detail = json.load(exc).get('detail') if exc.code in (409, 503) and exc.headers.get_content_type() == 'application/json' else None
        print(detail or f'HTTP {exc.code}　請確認本機單人模式及查詢條件。', file=sys.stderr)
    except (URLError, OSError, ValueError, KeyError):
        print('無法取得選股結果，請檢查本機服務。', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
