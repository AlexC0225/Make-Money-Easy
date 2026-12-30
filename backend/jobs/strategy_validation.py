"""Durable selection studies. Never share the ordinary backtest result list or account ledger."""
from datetime import datetime, timezone
import logging

from sqlalchemy import select, update

from backend.db.models.strategy_validation import StrategyValidationJob
from backend.db.models.user import User
from backend.db.session import get_session_factory
from backend.services.research.strategy_validation import run_validation
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.services.research.validation_universe import ValidationError

logger = logging.getLogger(__name__)


def recover_validations(db):
    db.execute(update(StrategyValidationJob).where(StrategyValidationJob.status == 'running').values(
        status='failed', progress='背景程序中斷，請重新提交驗證。', finished_at=datetime.now(timezone.utc)))


def run_validation_once():
    factory = get_session_factory()
    with factory() as db:
        job_id = db.scalar(select(StrategyValidationJob.id).where(StrategyValidationJob.status == 'queued')
                           .order_by(StrategyValidationJob.created_at, StrategyValidationJob.id).limit(1))
        if job_id is None:
            return False
        db.rollback()
        claimed = db.execute(update(StrategyValidationJob).where(
            StrategyValidationJob.id == job_id, StrategyValidationJob.status == 'queued').values(
                status='running', started_at=datetime.now(timezone.utc), progress='核對交易日與歷史行情'))
        db.commit()
        if claimed.rowcount != 1:
            return False

    def progress(message):
        with factory() as writer, writer.begin():
            writer.execute(update(StrategyValidationJob).where(
                StrategyValidationJob.id == job_id, StrategyValidationJob.status == 'running').values(progress=message))

    with factory() as db:
        row = db.get(StrategyValidationJob, job_id)
        try:
            owner = db.get(User, row.owner_id)
            if not owner or not owner.login_enabled:
                raise ValidationError('成員已停用，驗證未執行。')
            row.result = run_validation(db, row.owner_id, row.request, progress)
            row.status, row.progress = 'succeeded', '已完成'
            row.finished_at = datetime.now(timezone.utc)
            db.commit()
        except Exception as exc:
            db.rollback()
            if isinstance(exc, ValidationError):
                message = str(exc)
            elif isinstance(exc, TradingCalendarServiceError):
                message = '交易日曆暫時無法確認，請稍後再試。'
            else:
                logger.exception('Strategy validation %s failed', job_id)
                message = '驗證失敗，請聯絡管理者檢查任務。'
            row.status, row.progress = 'failed', message[:128]
            row.finished_at = datetime.now(timezone.utc)
            db.commit()
    return True
