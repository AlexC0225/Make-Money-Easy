from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class MinuteSyncJob(Base):
    __tablename__ = 'minute_sync_jobs'

    sequence: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    report_json: Mapped[dict] = mapped_column(JSON)


class MinuteSnapshot(Base):
    __tablename__ = 'minute_snapshots'

    sequence: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    content_json: Mapped[dict] = mapped_column(JSON)
