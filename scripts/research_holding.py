"""Local one-company review via the MME loopback proxy. Uses only the standard library."""
import argparse
import json
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(payload):
    request = Request('http://127.0.0.1:5173/api/v1/personal-assets/research',
                      headers={'X-MME-Request': '1', 'Content-Type': 'application/json'},
                      data=json.dumps(payload).encode())
    with build_opener(ProxyHandler({}), LocalOnly).open(request, timeout=180) as response:
        return json.load(response)


def render(report):
    # Include the public sources and local checks, never print private notes or balances.
    review = report['review']
    technical = review['technical']
    lines = [f"{report['owner']} · {report['symbol']}　{review['thesis_status']}",
             f"技術觀察　{technical['status']}　{technical.get('explanation', '')}"]
    if review['planned_response']:
        choices = dict(trim='部分減碼，保留核心部位', exit='全數退出', hold='繼續持有')
        lines.append('原定計畫　' + choices[review['planned_response']])
    for check in review['checks']:
        lines.append(f"計畫核對　{check['term']}　{check['status']}　{' '.join(check['references'])}")
    return '\n'.join(lines + [render_public(report)])


def render_public(report):
    lines = []
    for doc in report['documents']:
        lines += ['', f"[{doc['id']}] {doc['announced_at'] or doc['published']}　{doc['source']}",
                  doc['text'] + ('（節錄）' if doc['truncated'] else '')]
    lines += report['limitations']
    analysis = report['analysis']
    if analysis['status'] == 'preview':
        lines.append('目前只查公開資料。加上 --ai 可要求 ChatGPT 整理，會使用方案額度。')
    elif 'findings' in analysis:
        lines += ['', ('已保存的研究' if analysis['status'] == 'cached' else '本次生成') +
                  f"　{analysis['model']}　{analysis['generated_at']}"]
        for item in analysis['findings']:
            lines += [f"[{item['ref']}] {item['topic']}・{item['nature']}　「{item['quote']}」",
                      item['observation'], '下次查核　' + item['follow_up']]
        lines.append('已核對引用文字。解讀由模型生成，請對照原文及持有計畫。')
    else:
        lines.append(analysis['message'])
    return re.sub(r'[\x00-\x09\x0b-\x1f\x7f-\x9f]', '', '\n'.join(lines))


def main():
    parser = argparse.ArgumentParser(description='查看一個帳戶的一檔現有持股')
    parser.add_argument('owner', choices=['CCC', 'YA'])
    parser.add_argument('symbol', type=str.upper)
    parser.add_argument('--currency', choices=['TWD', 'USD'])
    parser.add_argument('--ai', action='store_true', help='按需透過 ChatGPT 方案整理公開資料')
    args = parser.parse_args()
    currency = args.currency or ('USD' if re.match('[A-Z]', args.symbol) else 'TWD')
    try:
        report = fetch(dict(owner=args.owner, symbol=args.symbol, currency=currency, generate=args.ai))
        print(render(report))
        return 0 if report['analysis']['status'] in ('preview', 'generated', 'cached') else 2
    except HTTPError as exc:
        message = {404: '該帳戶目前沒有這筆持股。', 409: '資料已變動，請重新查詢。',
                   422: '請檢查標的代碼與幣別。'}.get(exc.code, '確認本機單人模式及服務是否正常。')
        print(f'HTTP {exc.code}　{message}', file=sys.stderr)
    except (URLError, OSError, ValueError, KeyError):
        print('無法讀取本機研究結果，請確認服務狀態。', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
