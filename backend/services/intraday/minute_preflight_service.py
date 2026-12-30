from datetime import timezone
from uuid import uuid4

from sqlalchemy import select

from backend.config import get_settings
from backend.core.minute_sources import minute_source_catalog
from backend.db.models.minute_preflight import MinutePreflight
from backend.services.market import daily_data_readiness
from backend.services.intraday.minute_source import FugleMinuteSource, MinuteSourceError
from backend.services.intraday.minute_sample_quality import inspect_minute_sample
from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError


def minute_capabilities():
    settings = get_settings()
    source = settings.minute_data_source
    permission = {
        'reference': (settings.minute_permission_reference or '').strip() or None,
        'reference_recorded': bool((settings.minute_permission_reference or '').strip()),
        'retention_confirmed': settings.minute_retention_allowed,
        'member_sharing_confirmed': settings.minute_member_sharing_allowed,
        'cost_confirmed': settings.minute_cost_confirmed,
    }
    if source is None:
        status = 'not_configured'
        reason = '尚未選定分鐘資料來源，帳戶存取、保存／成員共用權限、成本與實際樣本均待確認。'
    elif not all(permission[key] for key in ('reference_recorded', 'retention_confirmed',
                                            'member_sharing_confirmed', 'cost_confirmed')):
        status = 'permission_missing'
        reason = '已選來源，但保存／成員共用權限、成本確認或授權依據仍缺少部署確認。'
    elif source != 'fugle':
        status = 'not_configured'
        reason = '已記錄來源與使用範圍，但此來源的有限樣本連線尚未設定。'
    elif not settings.minute_fugle_api_key or not settings.minute_fugle_api_key.get_secret_value().strip():
        status = 'permission_missing'
        reason = '尚未在伺服器設定來源存取憑證；不會發送未授權的樣本請求。'
    else:
        status = 'insufficient_data'
        reason = '來源存取條件已設定；樣本與保存範圍依各次預檢報告及分鐘同步紀錄判定。'
    return {'status': status, 'selected_source': source, 'ready_for_retention': False,
            'reason': reason, 'permission_declaration': permission,
            'sources': minute_source_catalog()}


class MinutePreflightService:
    def __init__(self, session):
        self.session = session

    def run(self, request):
        capabilities = minute_capabilities()
        report = {key: capabilities[key] for key in ('status', 'selected_source', 'ready_for_retention', 'reason', 'permission_declaration')}
        report.update(id=str(uuid4()), report_version=1,
                      created_at=daily_data_readiness.market_now().astimezone(timezone.utc).isoformat(),
                      request=request.model_dump(mode='json'),
                      external_check_performed=False, observations=[],
                      source_documentation=next((item for item in capabilities['sources']
                                                 if item['id'] == capabilities['selected_source']), None))
        if capabilities['status'] == 'insufficient_data':
            self._probe(request, report)
        self.session.add(MinutePreflight(id=report['id'], report_json=report))
        self.session.flush()
        return report

    @staticmethod
    def _probe(request, report):
        try:
            calendar = TradingCalendarService()
            if any(day >= daily_data_readiness.market_now().date() or not calendar.is_trading_day(day) for day in request.dates):
                report.update(error_code='invalid_sample_dates', reason='樣本須選已結束的過往交易日；未請求來源行情。')
                return
        except TradingCalendarServiceError:
            report.update(error_code='calendar_unavailable', reason='無法確認樣本交易日，未請求來源行情。')
            return
        settings = get_settings()
        reference = (settings.minute_contract_reference or '').strip()
        contract = {'basis': 'deployment_declaration', 'reference': reference or None,
                    'timestamp_label': settings.minute_timestamp_label if reference else 'unknown',
                    'adjustment': settings.minute_price_adjustment if reference else 'unknown'}
        report['contract'] = contract
        report['availability_scope'] = 'requested_symbol_dates_only'
        source = FugleMinuteSource(settings.minute_fugle_api_key)
        for code in request.codes:
            for day in request.dates:
                observation = {'code': code, 'date': day.isoformat()}
                report['external_check_performed'] = True
                try:
                    payload = source.fetch(code, day)
                except MinuteSourceError as exc:
                    report.update(status='permission_missing' if exc.permission_missing else 'insufficient_data', reason=str(exc))
                    observation.update(status=report['status'], error_code=exc.code, reason=str(exc), retryable=exc.retryable)
                    report['observations'].append(observation)
                    return
                quality = inspect_minute_sample(payload, code, day, contract)
                valid = (not quality['issues'] and not quality['gaps'] and quality['session_boundaries_covered']
                         and contract['adjustment'] != 'unknown')
                observation.update(status='available' if valid else 'insufficient_data',
                                   error_code=None if valid else 'sample_not_verified', quality=quality,
                                   reason='此股票日期的樣本通過宣告契約與品質檢查。' if valid else
                                          '樣本時間語意、調整方式、邊界覆蓋或品質仍有未確認項目。', retryable=False)
                report['observations'].append(observation)
        valid = all(item['status'] == 'available' for item in report['observations'])
        report.update(status='available' if valid else 'insufficient_data',
                      ready_for_retention=valid and len(request.codes) == 2 and len(request.dates) == 2,
                      reason='僅本次股票日期的有限樣本可用；不代表完整歷史、正式行情庫或盤中策略已可用。' if valid else
                             '已取得有限樣本；請確認品質、時間語意與價格調整方式後再啟用保存。')

    def list(self, limit=20):
        rows = self.session.scalars(select(MinutePreflight).order_by(MinutePreflight.sequence.desc()).limit(limit))
        return [row.report_json for row in rows]

    def get(self, report_id):
        row = self.session.scalar(select(MinutePreflight).where(MinutePreflight.id == report_id))
        return row.report_json if row else None
