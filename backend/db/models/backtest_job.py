from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class BacktestJob(Base):
    __tablename__ = 'backtest_jobs'
    __table_args__ = (Index('uq_backtest_jobs_owner_submission', 'owner_id', 'submission_key', unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    submission_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_job_id: Mapped[str | None] = mapped_column(ForeignKey('backtest_jobs.id'), nullable=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    experiment_json: Mapped[dict] = mapped_column(JSON, deferred=True)
    result_id: Mapped[int | None] = mapped_column(ForeignKey('backtest_results.id'), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
