from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Float, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base


class StrategyRun(Base):
    __tablename__ = "strategy_runs"
    __table_args__ = (Index('uq_strategy_execution_attempt', 'owner_id', 'execution_key', 'execution_attempt', unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    execution_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    execution_attempt: Mapped[int | None] = mapped_column(nullable=True)
    retry_of_id: Mapped[int | None] = mapped_column(ForeignKey('strategy_runs.id'), nullable=True)
    replay_count: Mapped[int] = mapped_column(default=0, server_default='0')
    scope: Mapped[str | None] = mapped_column(String(16), nullable=True)
    strategy_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    analysis_context: Mapped[str | None] = mapped_column(String(32), nullable=True)
    analysis_batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True, index=True)
    portfolio_context: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    strategy_name: Mapped[str] = mapped_column(String(64), index=True)
    stock_id: Mapped[int] = mapped_column(ForeignKey("stocks.id"), index=True)
    signal: Mapped[str] = mapped_column(String(16), index=True)
    signal_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    signal_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    snapshot_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    stock: Mapped["Stock"] = relationship()


class BacktestResult(Base):
    __tablename__ = "backtest_results"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    experiment_json: Mapped[dict | None] = mapped_column(JSON, nullable=True, deferred=True)
    source_result_id: Mapped[int | None] = mapped_column(ForeignKey('backtest_results.id'), nullable=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True, index=True)
    ownership_evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    strategy_name: Mapped[str] = mapped_column(String(64), index=True)
    stock_id: Mapped[int] = mapped_column(ForeignKey("stocks.id"), index=True)
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date, index=True)
    total_return: Mapped[float] = mapped_column(Float, default=0)
    max_drawdown: Mapped[float] = mapped_column(Float, default=0)
    win_rate: Mapped[float] = mapped_column(Float, default=0)
    profit_factor: Mapped[float] = mapped_column(Float, default=0)
    sharpe_ratio: Mapped[float] = mapped_column(Float, default=0)
    result_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    stock: Mapped["Stock"] = relationship()
