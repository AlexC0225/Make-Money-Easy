"""Linux container integration from public prompt through the real ChatGPT transport, offline."""
import json
import sys
import time

import httpx
import pytest

from backend.services.evidence import public_analysis
from scripts.research_holding import render
from tests.accounts.test_local_mode import workspace, connect


@pytest.mark.skipif(sys.platform != 'linux', reason='Docker OAuth session uses Linux file locks')
@pytest.mark.parametrize('mode', ['valid', 'wrong_quote', 'cut_stream', 'rate_limit'])
def test_container_research_uses_only_public_fields_and_never_retries(tmp_path, monkeypatch, mode):
    from backend.integrations import chatgpt as mme_chatgpt
    from backend.integrations.chatgpt.session import Session, PERMISSION

    session = Session(tmp_path)
    session.save(dict(host='fake-host', grant=dict(access='fixture-access', scope=PERMISSION, expires=time.time()+3600)))
    monkeypatch.setattr(public_analysis, '_SESSION', session.file)
    monkeypatch.setattr(mme_chatgpt, 'Session', lambda: session)
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-never-read')
    monkeypatch.delenv('MME_CHATGPT_MODEL', raising=False)
    events = []

    def respond(request):
        events.append(request.url.path)
        assert request.headers['Authorization'] == 'Bearer fixture-access'
        if request.url.path == '/v1/models':
            return httpx.Response(200, json={'models': [{'slug': 'local-mock', 'visibility': 'list'}]})
        assert str(request.url) == 'https://api.openai.com/v1/responses'
        data = json.loads(request.content)
        assert data['stream'] is True and data['store'] is False
        assert '測試營收' in data['input'][0]['content']
        assert 'fake-personal' not in data['input'][0]['content']
        if mode == 'rate_limit':
            return httpx.Response(429, json={'error': {'message': 'message-must-not-be-echoed'}})
        quote = '未揭露的文字' if mode == 'wrong_quote' else '測試營收持平'
        result = dict(findings=[dict(ref='D1', quote=quote, topic='營收', nature='公告事實',
                                     observation='本月營收持平。', follow_up='下次查看毛利率。')])
        delta = dict(type='response.output_text.delta', delta=json.dumps(result))
        body = 'data: ' + json.dumps(delta) + '\n\n'
        if mode != 'cut_stream':
            body += 'data: {"type":"response.completed"}\n\n'
        return httpx.Response(200, text=body)

    monkeypatch.setattr(mme_chatgpt, 'http_client', lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    docs = [dict(id='D1', kind='revenue', text='測試營收持平。', published='2026-12-15', announced_at=None,
                 source='https://example.org', truncated=False, accidental_field='fake-personal')]
    assert public_analysis.connection_state() == 'configured'
    result = public_analysis.analyze(tmp_path / 'reports', 'TWD', '0001', docs, True)
    assert events == ['/v1/models', '/v1/responses']
    assert result['status'] == {'valid': 'generated', 'wrong_quote': 'unverified',
                                'cut_stream': 'unavailable', 'rate_limit': 'unavailable'}[mode]
    if mode == 'valid':
        assert result['model'] == 'local-mock'
        assert public_analysis.analyze(tmp_path / 'reports', 'TWD', '0001', docs, True)['status'] == 'cached'
        assert len(events) == 2
    else:
        assert not (tmp_path / 'reports').exists()
    report = dict(owner='YA', symbol='0001', review=dict(technical={'status': '待確認'}, thesis_status='待查',
                  planned_response=None, checks=[], plan='fake-personal'), documents=docs, analysis=result, limitations=[])
    text = render(report)
    assert '測試營收持平' in text
    for secret in ('fixture-access', 'fake-personal', 'sk-never-read', 'message-must-not-be-echoed'):
        assert secret not in text


@pytest.mark.skipif(sys.platform != 'linux', reason='Docker OAuth session uses Linux file locks')
def test_local_holding_preview_then_one_transport_429_then_clean_preview(workspace, tmp_path, monkeypatch):
    from backend.integrations import chatgpt
    from backend.integrations.chatgpt.session import Session, PERMISSION
    from backend.services.portfolio import personal_assets
    from tests.portfolio.test_holding_research import TICKER, URL, save_plan
    from tests.portfolio.test_personal_assets import example

    session = Session(tmp_path)
    session.save(dict(host='fake-host', grant=dict(access='fixture-access', scope=PERMISSION, expires=time.time()+3600)))
    monkeypatch.setattr(public_analysis, '_SESSION', session.file)
    monkeypatch.setattr(chatgpt, 'Session', lambda: session)
    monkeypatch.delenv('MME_CHATGPT_MODEL', raising=False)
    docs = [dict(id='D1', kind='revenue', published='2026-12-15', text='測試營收持平。',
                 announced_at=None, source='https://example.org', truncated=False)]
    monkeypatch.setattr('backend.api.routes.holding_research.public_material', lambda *args: (docs, []))
    requests = []

    def respond(request):
        requests.append(request.url.path)
        if request.url.path == '/v1/models':
            return httpx.Response(200, json={'models': [{'slug': 'mock', 'visibility': 'list'}]})
        payload = json.loads(request.content)
        prompt = payload['input'][0]['content']
        assert payload['stream'] is True and payload['store'] is False
        assert '測試營收持平' in prompt
        assert all(word not in prompt for word in ('私人假設', '祕密撤銷條件', 'YA', 'CCC', 'QQQ', 'shares', 'weight'))
        return httpx.Response(429, json={'error': {'message': 'private-provider-detail'}})

    monkeypatch.setattr(chatgpt, 'http_client', lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    stamp = personal_assets.import_google(example())['snapshot']['imported_at']
    with connect() as client:
        save_plan(client, **TICKER, stamp=stamp)
        first = client.post(URL, json=TICKER).json()
        assert not requests and first['analysis']['status'] == 'preview'
        result = client.post(URL, json=dict(TICKER, generate=True, expected_revision=first['revision']))
        assert result.json()['analysis']['status'] == 'unavailable'
        assert 'HTTP 429' in result.text and 'private-provider-detail' not in result.text
        assert client.post(URL, json=TICKER).json() == first
    assert requests == ['/v1/models', '/v1/responses']
    assert not list((personal_assets.SNAPSHOT_PATH.parent / 'research').glob('*.json'))
