"""Shared market research: immutable batch inputs and outcomes, no member context."""
from datetime import datetime, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import JSON, Text, cast, func, literal, select, type_coerce
from sqlalchemy.dialects.postgresql import JSONB

from backend.db.models.candidate_batch import CandidateBatch
from backend.db.models.stock import Stock
from backend.db.models.strategy import StrategyRun
from backend.services.market import daily_data_readiness
from backend.services.backtests.backtest_experiment import content_version, strategy_manifest
from backend.services.research.candidate_market import (
    INLINE_LIMIT, SLICED, capture_market, invalid_archives, market_series, store_slices,
)
from backend.services.research.candidate_ranking import rank_candidates
from backend.services.market.daily_data_readiness import DailyDataReadiness
from backend.services.research.strategy_service import StrategyService, StrategyServiceError
from backend.services.research.research_qualification import TURNOVER_DAYS, qualification, shortlist


class CandidateResearchService:
    def __init__(self, session):
        self.session = session
        self.strategies = StrategyService(session)

    def generate(self, strategy_name, codes, analysis_context='after_close', selection='explicit'):
        strategy = self.strategies.get_strategy(strategy_name)
        if analysis_context != strategy.analysis_context:
            raise StrategyServiceError('此策略尚無可用的盤中分析；日線結果不能作為盤中訊號。')
        codes = sorted({code.strip() for code in codes if code.strip()})
        if not codes:
            codes = list(self.session.scalars(select(Stock.code).where(Stock.is_active.is_(True)).order_by(Stock.code)))
            selection = 'screened'
        now = daily_data_readiness.market_now()
        batch_id = str(uuid4())
        # Future sessions are never inputs to this batch.
        sliced = len(codes) > INLINE_LIMIT
        market, blocks = {}, {}
        manifest = strategy_manifest(strategy)
        results, signals = [], []
        for code, stock, prices in market_series(self.session, codes, through=now.date()):
            if stock is not None:
                market[code] = capture_market(stock, prices, sliced=sliced, blocks=blocks)
                if len(blocks) >= 256:
                    store_slices(self.session, blocks)
            item = {'stock_code': code, 'stock_name': stock.name if stock else None,
                    'industry': stock.industry if stock else None, 'status': 'excluded',
                    'signal': None, 'signal_id': None, 'data_readiness': None,
                    'indicators': {}, 'evidence': None, 'reason': '股票尚未同步，未納入評估。'}
            if stock is None:
                results.append(item)
                continue
            if not stock.is_active:
                item['reason'] = '此股票不在目前啟用的股票池，未納入評估。'
                results.append(item)
                continue
            readiness = DailyDataReadiness().assess(prices, minimum_history=max(TURNOVER_DAYS, strategy.minimum_required_history),
                                                   for_execution=True, now=now)
            item['data_readiness'] = readiness.model_dump(mode='json')
            item['qualification'] = qualification(stock, prices, readiness, strategy.minimum_required_history)
            snapshot = {'data_readiness': item['data_readiness'], 'signal_time_storage': 'utc_v1',
                        'trade_frequency': strategy.trade_frequency, 'execution_timing': strategy.execution_timing}
            signal_time = now.astimezone(timezone.utc)
            if not readiness.ready:
                item.update(status='blocked', signal='BLOCKED', reason=readiness.reason)
            else:
                eligible_prices = [bar for bar in prices if bar.trade_date <= readiness.expected_data_date]
                try:
                    signal = self.strategies.evaluate_strategy(code, strategy_name, eligible_prices)
                except StrategyServiceError as exc:
                    item.update(status='failed', reason=f'策略評估失敗：{exc}')
                    results.append(item)
                    continue
                item.update(status='candidate' if signal.signal == 'BUY' else 'excluded',
                            signal=signal.signal, reason=signal.reason,
                            indicators={key: value for key, value in signal.snapshot.items() if key != 'research_evidence'},
                            evidence=signal.snapshot.get('research_evidence'))
                snapshot.update(signal.snapshot)
                signal_time = datetime.combine(signal.trade_date, datetime.min.time(), ZoneInfo('Asia/Taipei')).astimezone(timezone.utc)
            row = StrategyRun(scope='market', owner_id=None, strategy_name=strategy_name,
                              strategy_version=strategy.version, analysis_context=analysis_context,
                              analysis_batch_id=batch_id, stock_id=stock.id, signal=item['signal'],
                              signal_reason=item['reason'], signal_time=signal_time, snapshot_json=snapshot)
            signals.append((item, row))
            results.append(item)
        store_slices(self.session, blocks)
        data_version = content_version(market)
        self.session.add_all(row for _, row in signals)
        self.session.flush()
        for item, row in signals:
            item['signal_id'] = row.id
        ranking_policy, results = rank_candidates(strategy_name, results)
        selected = shortlist(results)
        data_timing = {}
        for item in results:
            readiness = item['data_readiness'] or {}
            data_timing[item['stock_code']] = {
                'granularity': '1d', 'price_as_of': readiness.get('latest_data_date'),
                'time_precision': 'trading_date',
                'delay_status': 'end_of_day' if readiness.get('ready') else readiness.get('status', 'unknown'),
            }
        result = {'id': batch_id, 'strategy_name': strategy_name, 'strategy_version': strategy.version,
                  'strategy_title': strategy.title, 'analysis_context': analysis_context,
                  'data_timing': data_timing,
                  'generated_at': now.astimezone(timezone.utc).isoformat(), 'data_version': data_version,
                  'universe': {'selection': selection, 'codes': codes,
                               'notice': '僅評估本批次列出的股票；不代表掃描全市場，也不含歷史時點股票池。'},
                  'results': results, 'ranking_policy': ranking_policy, 'shortlist': selected}
        row = CandidateBatch(id=batch_id, strategy_name=strategy_name, strategy_version=strategy.version,
                             analysis_context=analysis_context, generated_at=now.astimezone(timezone.utc),
                             result_json=result, snapshot_json={'strategy': manifest, 'market': market, 'data_version': data_version,
                                                               **({'price_storage': SLICED} if sliced else {}),
                                                               'ranking_policy': ranking_policy, 'shortlist': selected})
        self.session.add(row)
        self.session.flush()
        return result

    def list(self, strategy_name=None, analysis_context='after_close', limit=20, offset=0):
        # Avoid fetching every condition and risk for every stock in past batches.
        if self.session.get_bind().dialect.name == 'postgresql':
            summary = cast(CandidateBatch.result_json, JSONB).op('-')(literal('results', type_=Text))
        else:
            summary = type_coerce(func.json_remove(CandidateBatch.result_json, '$.results'), JSON)
        query = select(summary).where(CandidateBatch.analysis_context == analysis_context)
        if strategy_name:
            query = query.where(CandidateBatch.strategy_name == strategy_name)
        return list(self.session.scalars(query.order_by(CandidateBatch.sequence.desc()).limit(limit).offset(offset)))

    def get(self, batch_id, snapshot=False, industry=None):
        if snapshot:
            return self.session.scalar(select(CandidateBatch.snapshot_json).where(CandidateBatch.id == batch_id))
        row = self.session.scalar(select(CandidateBatch).where(CandidateBatch.id == batch_id))
        if row is None:
            return None
        result = {**row.result_json, 'current_validity': self._current_validity(row)}
        if industry is not None:
            result['results'] = [item for item in result['results'] if (item['industry'] or '未分類').strip() == industry.strip()]
        return result

    def _current_validity(self, batch):
        retained = batch.snapshot_json
        strategy = self.strategies.strategies.get(batch.strategy_name)
        compatible = strategy is not None and strategy_manifest(strategy) == retained['strategy']
        captured_day = datetime.fromisoformat(batch.result_json['generated_at']).astimezone(ZoneInfo('Asia/Taipei')).date()
        candidates = {}
        sliced = retained.get('price_storage') == SLICED
        validity = {}
        for result in batch.result_json['results']:
            code = result['stock_code']
            reason = None
            if result['signal'] not in ('BUY', 'SELL', 'HOLD', 'BLOCKED', None):
                reason = '未知訊號，無法作為交易建議。'
            elif result['status'] != 'candidate':
                reason = '本批次未將此股票列為候選；請檢視原評估原因。'
            elif not compatible:
                reason = '策略版本或實作已變更，請重新分析。'
            elif result['signal'] != 'BUY':
                reason = '此股票未出現可用的候選訊號。'
            else:
                candidates[code] = result
                continue
            validity[code] = {'usable': False, 'reason': reason}
        damaged = invalid_archives(self.session, retained, candidates)
        for code, stock, prices in market_series(self.session, list(candidates)):
            reason = None
            current = capture_market(stock, [bar for bar in prices if bar.trade_date <= captured_day],
                                     sliced=sliced) if stock else None
            if code in damaged:
                reason = '原候選行情分段缺少或內容不一致，請重新分析。'
            elif current is None or current != retained['market'].get(code):
                reason = '行情或股票資料已變更，請重新分析。'
            else:
                readiness = DailyDataReadiness().assess(
                    prices, minimum_history=strategy.minimum_required_history, for_execution=True)
                if not readiness.ready:
                    reason = readiness.reason
                elif readiness.expected_data_date.isoformat() != candidates[code]['data_readiness']['expected_data_date']:
                    reason = '此候選不屬於目前預期資料日，請重新分析。'
            validity[code] = {'usable': reason is None, 'reason': reason or '資料與策略仍符合本批次分析條件；成交仍需另外檢查。'}
        return validity
