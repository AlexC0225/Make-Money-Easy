"""TWSE calendar and ingestion receipts. Neither table is a source of prices."""

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class MarketReportMonth(Base):
    __tablename__ = 'market_report_months'

    month: Mapped[date] = mapped_column(Date, primary_key=True)
    sessions: Mapped[list[str]] = mapped_column(JSON, default=list)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checked_scope: Mapped[str | None] = mapped_column(String(64))
    retry_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MarketReportDay(Base):
    __tablename__ = 'market_report_days'

    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unavailable_codes: Mapped[list[str]] = mapped_column(JSON, default=list)
    failures: Mapped[int] = mapped_column(default=0)
    retry_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
