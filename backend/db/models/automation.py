from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base


class AutomationConfig(Base):
    __tablename__ = "automation_configs"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    strategy_name: Mapped[str] = mapped_column(String(64), default="connors_rsi2_long")
    position_sizing_mode: Mapped[str] = mapped_column(String(32), default="fixed_shares")
    buy_quantity: Mapped[int] = mapped_column(Integer, default=1000)
    cash_allocation_pct: Mapped[float] = mapped_column(Float, default=10.0)
    max_open_positions: Mapped[int] = mapped_column(Integer, default=20)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default='1')
    execution_policy: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    allocation_policy: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    user: Mapped["User"] = relationship(back_populates="automation_config")
