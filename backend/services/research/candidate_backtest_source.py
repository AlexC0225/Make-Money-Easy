"""Resolve a shared candidate's retained conditions for a private experiment."""
from sqlalchemy import select

from backend.db.models.candidate_batch import CandidateBatch
from backend.services.backtests.backtest_experiment import restore_market, strategy_manifest
from backend.services.research.candidate_market import candidate_stock_market
from backend.services.research.strategy_service import StrategyService


class CandidateBacktestSourceError(Exception):
    pass


class CandidateBacktestSource:
    def __init__(self, session):
        self.session = session
        self.strategies = StrategyService(session).strategies

    def _load(self, batch_id, code):
        batch = self.session.scalar(select(CandidateBatch).where(CandidateBatch.id == batch_id))
        if batch is None or code not in batch.result_json['universe']['codes']:
            raise CandidateBacktestSourceError('找不到此候選批次中的股票。')
        return batch

    def describe(self, batch_id, code):
        return self._resolve(batch_id, code)[0]

    def _resolve(self, batch_id, code):
        batch = self._load(batch_id, code)
        snapshot = batch.snapshot_json or {}
        saved = snapshot.get('strategy')
        strategy_keys = ('name', 'title', 'description', 'version', 'analysis_context', 'parameters', 'implementation_version')
        complete_strategy = isinstance(saved, dict) and all(key in saved for key in strategy_keys)
        stock_data = candidate_stock_market(self.session, snapshot, code) or {}
        prices = stock_data.get('prices', [])
        current = self.strategies.get(batch.strategy_name)
        reason = None
        if batch.analysis_context != 'after_close':
            reason = '此候選情境尚不支援回測，不以日線替代盤中研究。'
        elif not complete_strategy:
            reason = '原候選未保存完整策略條件，請重新分析。'
        elif current is None or strategy_manifest(current) != saved:
            reason = '原候選的策略版本或參數目前不可用，不會替換為目前版本。'
        elif not prices:
            reason = '原候選的行情快照缺少必要資料或內容不一致，請重新分析。'
        return {
            'batch_id': batch.id, 'stock_code': code,
            'strategy_name': batch.strategy_name, 'analysis_context': batch.analysis_context,
            'stock_name': stock_data.get('stock', {}).get('name'),
            'generated_at': batch.result_json['generated_at'],
            'data_version': snapshot.get('data_version'),
            'strategy': {key: saved[key] for key in strategy_keys} if complete_strategy else None,
            'available_start': prices[0]['trade_date'] if prices else None,
            'available_end': prices[-1]['trade_date'] if prices else None,
            'unavailable_reason': reason,
        }, stock_data

    def market_for(self, batch_id, code, strategy_name, end_date):
        context, stock_data = self._resolve(batch_id, code)
        if context['unavailable_reason']:
            raise CandidateBacktestSourceError(context['unavailable_reason'])
        if strategy_name != context['strategy']['name']:
            raise CandidateBacktestSourceError('回測策略與候選來源不符，請明確另建一般研究。')
        stocks, prices = restore_market({'market': {code: stock_data}})
        prices[code] = [bar for bar in prices[code] if bar.trade_date <= end_date]
        return context, stocks, prices
