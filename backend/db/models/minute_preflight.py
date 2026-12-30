from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class MinutePreflight(Base):
    __tablename__ = 'minute_preflights'

    sequence: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    report_json: Mapped[dict] = mapped_column(JSON)
