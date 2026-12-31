"""Independent TWSE and TPEx ingestion receipts. Prices live in daily_prices."""

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class _ReportMonth:
    month: Mapped[date] = mapped_column(Date, primary_key=True)
    sessions: Mapped[list[str]] = mapped_column(JSON, default=list)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checked_scope: Mapped[str | None] = mapped_column(String(64))
    retry_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class _ReportDay:
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unavailable_codes: Mapped[list[str]] = mapped_column(JSON, default=list)
    failures: Mapped[int] = mapped_column(default=0)
    retry_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MarketReportMonth(_ReportMonth, Base):
    __tablename__ = 'market_report_months'


class MarketReportDay(_ReportDay, Base):
    __tablename__ = 'market_report_days'


class TpexReportMonth(_ReportMonth, Base):
    __tablename__ = 'tpex_report_months'


class TpexReportDay(_ReportDay, Base):
    __tablename__ = 'tpex_report_days'
