"""Retained experiment inputs; fingerprints identify content, never replace it."""
from dataclasses import asdict
from datetime import date, datetime, timezone
from hashlib import sha256
from importlib import import_module
import inspect
import json
import platform
from math import isfinite

from backend.services.backtests.daily_backtest_engine import daily_execution_policy
from backend.services.market import twse_splits
from backend.services.market.instrument_currency import FOREIGN_ETF_REASON, is_foreign_etf
from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock


PRICE_FIELDS = ('trade_date', 'open_price', 'high_price', 'low_price', 'close_price',
                'volume', 'turnover', 'transaction_count', 'trading_status', 'source_fetched_at')
STOCK_FIELDS = ('id', 'code', 'name', 'market', 'industry', 'is_active')
ENGINE_MODULES = ('backend.services.backtests.daily_backtest_engine', 'backend.services.backtests.backtest_execution',
                  'backend.services.backtests.backtest_performance', 'backend.services.trading.position_sizing_service',
                  'backend.services.backtests.backtest_benchmark',
                  'backend.utils.fees', 'backend.core.execution_policy')


def content_version(value) -> str:
    content = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return sha256(content.encode('utf-8')).hexdigest()


def engine_manifest() -> dict:
    sources = {name: sha256(inspect.getsource(import_module(name)).encode('utf-8')).hexdigest()
               for name in ENGINE_MODULES}
    return {'name': 'daily_backtest', 'version': '2', 'python': platform.python_version(), 'sources': sources}


def strategy_manifest(strategy) -> dict:
    values = {name: getattr(strategy, name) for name in dir(strategy)
              if not name.startswith('_') and isinstance(getattr(strategy, name), (str, int, float, bool))}
    descriptive = ('name', 'version', 'title', 'description', 'analysis_context')
    source = inspect.getsource(type(strategy))
    dependencies = {'base': inspect.getsource(import_module('backend.strategies.base'))}
    dependencies['research_evidence'] = inspect.getsource(import_module('backend.strategies.research_evidence'))
    return {**{key: values[key] for key in descriptive},
            'parameters': {key: value for key, value in values.items() if key not in descriptive},
            'implementation_source': source, 'implementation_version': content_version([source, dependencies]),
            'dependencies': dependencies}


def json_value(value):
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def capture_price(bar) -> dict:
    values = {name: json_value(getattr(bar, name)) for name in PRICE_FIELDS}
    non_finite = {name: str(value) for name, value in values.items()
                  if isinstance(value, float) and not isfinite(value)}
    if non_finite:
        # JSON has no Infinity/NaN. Keep the original evidence separately so
        # charts receive null while replay restores the exact invalid input.
        values.update({name: None for name in non_finite})
        values['non_finite_values'] = non_finite
    return values


def _data_version(market, sessions, start_indices):
    return 'daily-data-' + content_version(dict(market=market, sessions=sessions, start_indices=start_indices))


def capture_experiment(spec, strategy, settings, stocks, prices, start_indices, sessions, report) -> dict:
    request = {key: json_value(value) for key, value in asdict(spec).items() if key != 'user_id'}
    if request.get('source_candidate_batch_id') is None:
        request.pop('source_candidate_batch_id', None)
    if request.get('cash_source') is None:
        request.pop('cash_source', None)
    gaps = {row['code']: row['missing_dates'] for row in report['stocks']}
    market = {code: {
        'stock': {name: getattr(stocks[code], name) for name in STOCK_FIELDS},
        'source': 'stored_daily_prices', 'adjustment': 'unknown',
        'missing_dates': gaps[code],
        'prices': [capture_price(bar) for bar in prices[code]],
    } for code in spec.codes}
    engine = engine_manifest()
    dates = [day.isoformat() for day in sessions]
    return {
        'schema_version': 2, 'request': request, 'strategy': strategy_manifest(strategy),
        'engine': engine, 'engine_version': 'daily-v2-' + content_version(engine),
        'data_version': _data_version(market, dates, start_indices), 'market': market,
        'start_indices': start_indices, 'sessions': dates, 'data_preflight': report,
        'execution_policy': daily_execution_policy(settings),
        'settings': {name: getattr(settings, name) for name in ('default_fee_rate', 'default_tax_rate', 'default_lot_size')},
        'universe_policy': 'fixed_resolved_stock_list',
        'universe_notice': '固定股票池；未提供歷史時點股票池，不能宣稱排除存活者與選樣偏差。',
    }


def experiment_summary(snapshot: dict | None) -> dict | None:
    if snapshot is None:
        return None
    return {**{key: value for key, value in snapshot.items() if key not in ('market', 'sessions')},
            'market_summary': {code: {
                'stock': value['stock'], 'source': value['source'], 'adjustment': value['adjustment'],
                'row_count': len(value.get('prices', [])),
                'first_date': value['prices'][0]['trade_date'] if value.get('prices') else None,
                'last_date': value['prices'][-1]['trade_date'] if value.get('prices') else None,
            } for code, value in snapshot.get('market', {}).items()}}


def replay_unavailable_reason(snapshot, strategies, settings) -> str | None:
    if snapshot is None:
        return '舊回測未保存完整實驗快照，無法原樣重跑。'
    try:
        if snapshot['schema_version'] == 1:
            return '舊回測未保存交易日曆，無法依原成交規則重跑。原結果已保留，請另開新回測。'
        if snapshot['schema_version'] != 2:
            return '此實驗快照版本目前不可用，無法原樣重跑。'
        if (snapshot['engine'] != engine_manifest()
                or snapshot['engine_version'] != 'daily-v2-' + content_version(snapshot['engine'])):
            return '原回測引擎版本目前不可用；不會以目前版本替代重跑。'
        request = snapshot['request']
        required = {'portfolio_mode', 'codes', 'strategy_name', 'start_date', 'end_date', 'initial_cash',
                    'position_sizing_mode', 'lot_size', 'cash_allocation_pct', 'max_open_positions'}
        source_id = request.get('source_candidate_batch_id')
        optional = {'source_candidate_batch_id'} if source_id is not None else set()
        if request.get('cash_source') is not None:
            optional.add('cash_source')
        if set(request) != required | optional:
            return '實驗快照缺少原始回測條件，無法原樣重跑。'
        if any(is_foreign_etf(code) for code in request['codes'] if isinstance(code, str)):
            return FOREIGN_ETF_REASON
        if source_id is not None and (not isinstance(source_id, str) or not source_id
                                     or snapshot.get('source_candidate', {}).get('batch_id') != source_id):
            return '實驗快照缺少一致的候選來源，無法原樣重跑。'
        # Validate the retained format without consulting today's API defaults.
        if date.fromisoformat(request['end_date']) < date.fromisoformat(request['start_date']):
            return '實驗快照的回測區間無效，無法原樣重跑。'
        if (set(snapshot['start_indices']) != set(request['codes'])
                or any(type(index) is not int or not 0 <= index < len(snapshot['market'][code]['prices'])
                       for code, index in snapshot['start_indices'].items())):
            return '實驗快照缺少有效的起算位置，無法原樣重跑。'
        strategy = strategies.get(snapshot['strategy']['name'])
        if strategy is None or request['strategy_name'] != strategy.name:
            return '原策略目前不可用，無法原樣重跑。'
        current = strategy_manifest(strategy)
        if any(snapshot['strategy'][key] != current[key] for key in ('version', 'implementation_version', 'parameters')):
            return '原策略版本或參數目前不可用；不會以目前版本替代重跑。'
        dates = snapshot['sessions']
        if (not dates or dates != sorted(set(dates))
                or dates[0] < request['start_date'] or dates[-1] > request['end_date']):
            return '保存的交易日曆不完整，無法原樣重跑。'
        if (snapshot['data_version'] != _data_version(snapshot['market'], dates, snapshot['start_indices'])
                or set(snapshot['request']['codes']) != set(snapshot['market'])
                or any(not value['prices'] for value in snapshot['market'].values())):
            return '保存的行情或交易日曆不完整或內容不一致，無法原樣重跑。'
        through = date.fromisoformat(dates[-1])
        for code, value in snapshot['market'].items():
            split_issue = twse_splits.unverified_split_reason(
                code, date.fromisoformat(value['prices'][0]['trade_date']), through, value.get('adjustment', 'unknown'),
            )
            if split_issue:
                return split_issue
        saved_settings = snapshot['settings']
        if (set(saved_settings) != {'default_fee_rate', 'default_tax_rate', 'default_lot_size'}
                or type(saved_settings['default_lot_size']) is not int or saved_settings['default_lot_size'] <= 0
                or any(type(saved_settings[key]) not in (int, float) or not isfinite(saved_settings[key])
                       or saved_settings[key] < 0 for key in ('default_fee_rate', 'default_tax_rate'))):
            return '實驗快照缺少有效的成本或整股設定，無法原樣重跑。'
        original_settings = settings.model_copy(update=saved_settings)
        if snapshot['execution_policy'] != daily_execution_policy(original_settings):
            return '原成交政策目前不可用，無法原樣重跑。'
    except (KeyError, TypeError, ValueError):
        return '實驗快照缺少重跑需要的內容，無法原樣重跑。'
    return None


def restore_market(snapshot):
    stocks = {code: Stock(**value['stock']) for code, value in snapshot['market'].items()}
    prices = {code: [DailyPrice(**{
        **{name: bar[name] for name in PRICE_FIELDS},
        **{name: float(value) for name, value in bar.get('non_finite_values', {}).items()},
        'stock_id': stocks[code].id, 'trade_date': date.fromisoformat(bar['trade_date']),
        'source_fetched_at': datetime.fromisoformat(bar['source_fetched_at']) if bar['source_fetched_at'] else None,
    }) for bar in value['prices']] for code, value in snapshot['market'].items()}
    return stocks, prices
