from copy import deepcopy
from datetime import date, timezone
from uuid import uuid4

from sqlalchemy import select

from backend.config import get_settings
from backend.db.models.minute_history import MinuteSnapshot, MinuteSyncJob
from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from backend.services.backtests.backtest_experiment import content_version
from backend.services.intraday.minute_preflight_service import MinutePreflightService, minute_capabilities
from backend.services.intraday.minute_sample_quality import inspect_minute_sample
from backend.services.intraday.minute_source import FugleMinuteSource, MinuteSourceError


class MinuteRetentionUnavailable(Exception):
    pass


def utc_now():
    return daily_data_readiness.market_now().astimezone(timezone.utc).isoformat()


def recover_minute_syncs():
    """Run on startup after the previous single API process has stopped."""
    with get_session_factory()() as db, db.begin():
        rows = list(db.scalars(select(MinuteSyncJob).where(MinuteSyncJob.status == 'running').with_for_update()))
        for row in rows:
            row.status = 'failed'
            row.report_json = {**row.report_json, 'status': 'failed', 'finished_at': utc_now(),
                               'error_code': 'sync_interrupted', 'reason': '同步程序已中斷；本次未提交分鐘快照，可重試。'}
        return len(rows)


class MinuteHistoryService:
    def __init__(self, session):
        self.session = session

    def _authorized_preflight(self, preflight_id):
        report = MinutePreflightService(self.session).get(preflight_id)
        current = minute_capabilities()
        settings = get_settings()
        contract = {'basis': 'deployment_declaration',
                    'reference': (settings.minute_contract_reference or '').strip() or None,
                    'timestamp_label': settings.minute_timestamp_label,
                    'adjustment': settings.minute_price_adjustment}
        if (not report or not report.get('ready_for_retention')
                or current['status'] != 'insufficient_data'
                or report['selected_source'] != current['selected_source']
                or report['permission_declaration'] != current['permission_declaration']
                or report.get('contract') != contract):
            raise MinuteRetentionUnavailable('尚未取得相符且通過的來源預檢與保存／共用授權；請先完成預檢。')
        return deepcopy(report)

    def retry(self, job_id):
        previous = self.get(job_id)
        if not previous or previous['status'] not in ('failed', 'partial'):
            raise MinuteRetentionUnavailable('只有失敗或部分完成的分鐘同步可重試。')
        return self.sync(previous['preflight_id'], retry_of=job_id)

    def sync(self, preflight_id, retry_of=None):
        preflight = self._authorized_preflight(preflight_id)
        report = {'id': str(uuid4()), 'preflight_id': preflight_id, 'status': 'running',
                  'created_at': utc_now(), 'finished_at': None, 'snapshot_id': None,
                  'request': preflight['request'], 'observations': [], 'error_code': None,
                  'reason': '正在保存有限範圍的原始分鐘行情。', 'retry_of': retry_of, 'failed_sample': None}
        row = MinuteSyncJob(id=report['id'], status='running', report_json=deepcopy(report))
        self.session.add(row)
        self.session.commit()
        samples = []
        source = FugleMinuteSource(get_settings().minute_fugle_api_key)
        try:
            for code in preflight['request']['codes']:
                for day in preflight['request']['dates']:
                    payload = source.fetch(code, date.fromisoformat(day))
                    quality = inspect_minute_sample(payload, code, date.fromisoformat(day), preflight['contract'])
                    samples.append({'code': code, 'date': day, 'received_at': utc_now(),
                                    'payload': payload, 'quality': quality})
                    report['observations'].append({'code': code, 'date': day, 'quality': quality})
            report['status'] = 'succeeded' if all(not item['quality']['issues'] and not item['quality']['gaps']
                and item['quality']['session_boundaries_covered'] for item in samples) else 'partial'
            report['reason'] = '已保存本次原始分鐘快照；請檢視覆蓋與品質，不代表盤中策略已可用。'
        except MinuteSourceError as exc:
            report.update(status='partial' if samples else 'failed', error_code=exc.code, reason=str(exc),
                          failed_sample={'code': code, 'date': day, 'retryable': exc.retryable})
        except Exception:
            self.session.rollback()
            report.update(status='failed', error_code='sync_failed', reason='分鐘同步未完成，請檢查來源後重試。')
        if samples:
            snapshot = {'id': str(uuid4()), 'schema_version': 1, 'source': preflight['selected_source'],
                        'granularity': '1m', 'created_at': utc_now(), 'sync_id': report['id'],
                        'request': preflight['request'], 'permission_declaration': preflight['permission_declaration'],
                        'contract': preflight['contract'], 'source_documentation': preflight['source_documentation'],
                        'samples': samples}
            snapshot['content_hash'] = content_version({
                'source': snapshot['source'], 'contract': snapshot['contract'],
                'samples': [{'code': item['code'], 'date': item['date'], 'payload': item['payload']} for item in samples],
            })
            self.session.add(MinuteSnapshot(id=snapshot['id'], content_json=snapshot))
            report['snapshot_id'] = snapshot['id']
        report['finished_at'] = utc_now()
        row = self.session.scalar(select(MinuteSyncJob).where(MinuteSyncJob.id == report['id']))
        row.status, row.report_json = report['status'], report
        self.session.commit()
        return report

    def list(self, limit=20):
        rows = self.session.scalars(select(MinuteSyncJob).order_by(MinuteSyncJob.sequence.desc()).limit(limit))
        return [row.report_json for row in rows]

    def get(self, job_id):
        row = self.session.scalar(select(MinuteSyncJob).where(MinuteSyncJob.id == job_id))
        return row.report_json if row else None

    def snapshot(self, snapshot_id):
        row = self.session.scalar(select(MinuteSnapshot).where(MinuteSnapshot.id == snapshot_id))
        return row.content_json if row else None
