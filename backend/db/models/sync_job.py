from datetime import datetime

from sqlalchemy import JSON, String, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class SyncJob(Base):
    __tablename__ = 'sync_jobs'

    run_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    executor_role: Mapped[str] = mapped_column(String(16), default='api', index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    progress: Mapped[dict] = mapped_column(JSON)
