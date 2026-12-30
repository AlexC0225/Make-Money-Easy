from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class TradeDecision(Base):
    __tablename__ = 'trade_decisions'
    __table_args__ = (UniqueConstraint('owner_id', 'batch_id', 'code', name='uq_trade_decision_candidate'),)

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey('candidate_batches.id'))
    code: Mapped[str] = mapped_column(String(16))
    signal_day: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    choice: Mapped[str] = mapped_column(String(16))
    rationale: Mapped[str] = mapped_column(String(600))
    evidence: Mapped[dict] = mapped_column(JSON)
    fills: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(default=1)
    __mapper_args__ = {'version_id_col': version}
