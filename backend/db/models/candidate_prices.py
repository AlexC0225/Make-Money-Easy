"""Immutable, content-addressed price inputs shared across candidate batches."""

from sqlalchemy import LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class CandidatePriceSlice(Base):
    __tablename__ = 'candidate_price_slices'

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    compressed_prices: Mapped[bytes] = mapped_column(LargeBinary)
