from fastapi.testclient import TestClient
from fastapi.routing import APIRoute
import pytest

from backend.api.deps import require_admin, require_local_personal, require_member
from backend.api.routes.members import require_member_management
from tests.auth_helpers import TEST_PASSWORD
from tests.portfolio.test_member_portfolio import second_member


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)

# Explicit inventory: a new endpoint must declare its access boundary and add
# ownership assertions with its own feature tests before this matrix can pass.
LOCAL_ONLY_ENDPOINTS = [
    ('GET', '/desk/pulse'), ('GET', '/desk/opportunities'), ('POST', '/desk/scenario'),
    ('GET', '/desk/decisions'), ('POST', '/desk/decisions'),
    ('GET', '/desk/breakout/history'), ('GET', '/desk/breakout/forward'),
    ('GET', '/personal-assets/checks'), ('POST', '/personal-assets/plans/history'),
    ('GET', '/personal-assets/insights'), ('PUT', '/personal-assets/plan'),
    ('GET', '/personal-assets/research/status'), ('POST', '/personal-assets/research'),
    ('GET', '/personal-assets'), ('POST', '/personal-assets/import'),
    ('GET', '/personal-assets/history'), ('PUT', '/personal-assets/history/annotation'),
    ('GET', '/selection'), ('POST', '/selection/refresh'),
    ('POST', '/selection/validate'), ('POST', '/selection/research'),
    ('GET', '/backtests/{result_id}/reference'),
]
MEMBER_ENDPOINTS = [
    ('GET', '/market/revenue'), ('GET', '/market/disclosures'), ('GET', '/market/coverage'), ('GET', '/market/events'),
    ('GET', '/market/intraday'), ('GET', '/watchlist/quotes'),
    ('POST', '/us-research/analyze'), ('POST', '/us-research/quote'),
    ('GET', '/us-research/reference'),
    ('GET', '/market/breadth'), ('GET', '/technicals/{code}'), ('POST', '/backtests/prepare-history'),
    ('GET', '/trade-journal'), ('POST', '/trade-journal'), ('POST', '/trade-journal/{decision_id}/fills'),
    ('GET', '/strategy-validation/options'), ('GET', '/strategy-validation'), ('POST', '/strategy-validation'),
    ('GET', '/strategy-validation/{job_id}'),
    ('GET', '/strategy-validation/{job_id}/reference'), ('GET', '/strategy-validation/{job_id}/replay'),
    ('GET', '/strategy-validation/evidence/{strategy_name}'),
    ('GET', '/users/singleton'), ('GET', '/users/me'), ('GET', '/users/{user_id}'),
    ('GET', '/portfolio'), ('GET', '/portfolio/positions'), ('GET', '/portfolio/orders'),
    ('GET', '/portfolio/trades'), ('POST', '/portfolio/bootstrap'),
    ('GET', '/watchlist'), ('POST', '/watchlist'), ('DELETE', '/watchlist/{code}'),
    ('GET', '/watchlist/exclusions'), ('PUT', '/watchlist/exclusions/{code}'), ('DELETE', '/watchlist/exclusions/{code}'),
    ('GET', '/strategies/catalog'), ('GET', '/strategies/automation/{user_id}'),
    ('GET', '/strategies/research-capabilities'),
    ('GET', '/minute-data/capabilities'),
    ('GET', '/minute-data/preflights'), ('GET', '/minute-data/preflights/{report_id}'),
    ('GET', '/minute-data/syncs'), ('GET', '/minute-data/syncs/{sync_id}'),
    ('GET', '/minute-data/snapshots/{snapshot_id}'),
    ('PUT', '/strategies/automation/{user_id}'), ('POST', '/strategies/run'),
    ('GET', '/strategies/signals'), ('GET', '/backtests'), ('GET', '/backtests/{result_id}'),
    ('GET', '/backtests/compare'),
    ('POST', '/strategies/candidate-batches'), ('GET', '/strategies/candidate-batches'),
    ('GET', '/strategies/candidate-batches/{batch_id}'), ('GET', '/strategies/candidate-batches/{batch_id}/snapshot'),
    ('GET', '/strategies/candidate-batches/{batch_id}/backtest-context'),
    ('GET', '/backtests/{result_id}/snapshot'), ('POST', '/backtests/{result_id}/rerun'),
    ('POST', '/backtests/preflight'),
    ('POST', '/backtest-jobs'), ('GET', '/backtest-jobs'), ('GET', '/backtest-jobs/{job_id}'),
    ('POST', '/backtest-jobs/{job_id}/retry'),
    ('POST', '/backtests/run'), ('POST', '/jobs/run/automation'), ('GET', '/jobs/sync/targets'),
    ('GET', '/jobs/automation'), ('GET', '/jobs/automation/{run_id}'),
    ('GET', '/stocks'), ('GET', '/stocks/search'), ('GET', '/stocks/{code}/history'),
    ('GET', '/stocks/{code}/readiness'), ('GET', '/stocks/{code}/history-range'),
    ('GET', '/stocks/{code}/quote'), ('GET', '/market/overview'),
]
PASSWORD_ADMIN_ENDPOINTS = [
    ('GET', '/members'), ('POST', '/members'), ('PATCH', '/members/{member_id}'),
]
ADMIN_ENDPOINTS = PASSWORD_ADMIN_ENDPOINTS + [
    ('POST', '/minute-data/preflights'),
    ('POST', '/minute-data/syncs'), ('POST', '/minute-data/syncs/{sync_id}/retry'),
    ('POST', '/jobs/sync/stocks'), ('POST', '/jobs/sync/history'),
    ('POST', '/jobs/sync/history-range'), ('GET', '/jobs/sync/progress/{run_id}'),
    ('GET', '/jobs/sync/progress'),
    ('POST', '/stocks/{code}/sync'),
]


def concrete_path(path):
    if path == '/desk/breakout/history':
        return '/api/v1/desk/breakout/history?code=2330'
    if path == '/market/intraday':
        return '/api/v1/market/intraday?market=TW&symbol=2330'
    return '/api/v1' + path.format(user_id=1, code='2330', result_id=1, member_id=1, run_id='private-run', job_id='private-job', batch_id='market-batch', report_id='market-report', sync_id='market-sync', snapshot_id='market-snapshot', decision_id=1, strategy_name='sma200_trend')


def test_openapi_declares_exactly_one_access_boundary_per_operation(client):
    protected = MEMBER_ENDPOINTS + ADMIN_ENDPOINTS + LOCAL_ONLY_ENDPOINTS
    actual = {(method.upper(), path.removeprefix('/api/v1'))
              for path, operations in client.get('/openapi.json').json()['paths'].items()
              if path.startswith('/api/v1/')
              for method in operations if method in ('get', 'post', 'put', 'patch', 'delete', 'head', 'options', 'trace')}
    public = {('POST', '/users/login'), ('POST', '/users/logout')}
    assert public <= actual
    actual -= public
    assert len(protected) == len(set(protected)), 'Each method and path must have exactly one access boundary.'
    assert actual == set(protected)

    def dependencies(dependant):
        for dependency in dependant.dependencies:
            yield dependency.call
            yield from dependencies(dependency)

    # OpenAPI omits hidden operations and does not describe our Depends-based
    # roles. Check the router too, so a weaker or missing guard is visible.
    guarded = {}
    for route in client.app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith('/api/v1/'):
            continue
        guards = set(dependencies(route.dependant))
        for method in route.methods:
            operation = method, route.path.removeprefix('/api/v1')
            if operation in public:
                continue
            assert operation not in guarded
            guarded[operation] = guards & {require_member, require_admin, require_local_personal, require_member_management}
    expected = {op: {require_member} for op in MEMBER_ENDPOINTS}
    expected.update({op: {require_member, require_local_personal} for op in LOCAL_ONLY_ENDPOINTS})
    expected.update({op: {require_member, require_admin} for op in ADMIN_ENDPOINTS})
    for operation in PASSWORD_ADMIN_ENDPOINTS:
        expected[operation].add(require_member_management)
    assert guarded == expected


def test_every_business_endpoint_rejects_anonymous_logged_out_and_disabled_members(client):
    protected = MEMBER_ENDPOINTS + ADMIN_ENDPOINTS + LOCAL_ONLY_ENDPOINTS

    def denied(user, endpoints, status):
        for method, path in endpoints:
            response = user.request(method, concrete_path(path), json={})
            assert response.status_code == status, (method, path)
            assert set(response.json()) == {'detail'}, (method, path)

    with TestClient(client.app, headers={'X-MME-Request': '1'}) as anonymous:
        denied(anonymous, protected, 401)
    denied(client, LOCAL_ONLY_ENDPOINTS, 403)
    with second_member(client)[0] as member:
        denied(member, ADMIN_ENDPOINTS + LOCAL_ONLY_ENDPOINTS, 403)
        old_cookie = member.cookies.get('mme_session')
        assert member.post('/api/v1/users/logout').status_code == 204
        member.cookies.set('mme_session', old_cookie)
        denied(member, protected, 401)
        member.cookies.clear()
        assert member.post('/api/v1/users/login', json={'login': 'second', 'password': TEST_PASSWORD}).status_code == 200
        assert client.patch('/api/v1/members/2', json={'login_enabled': False}).status_code == 200
        denied(member, protected, 401)


def test_member_management_rejects_privilege_fields_and_unknown_members(client):
    for field in ('is_admin', 'account', 'owner_id', 'login_enabled'):
        response = client.post('/api/v1/members', json={
            'username': 'third', 'email': 'third@example.com', 'password': TEST_PASSWORD, field: True,
        })
        assert response.status_code == 422
    assert len(client.get('/api/v1/members').json()) == 1
    assert client.patch('/api/v1/members/9999', json={'login_enabled': False}).status_code == 404
    assert client.patch('/api/v1/members/1', json={'login_enabled': True, 'is_admin': False}).status_code == 422
    assert client.get('/api/v1/users/me').json()['user']['is_admin'] is True
