"""Shared fixed-window counters for multi-replica rate limiting (CF-205).

One row exists per rate-limit bucket key. It stores the epoch-aligned window
the counter belongs to, the request count inside that window and an expiry
instant so old windows can be deleted without blocking the hot path.
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class RateLimitWindow(Base):
    """Counter for one fixed-window bucket shared by every API replica."""

    __tablename__ = "rate_limit_window"
    __table_args__ = (CheckConstraint("count >= 0", name="count_non_negative"),)

    bucket_key: Mapped[str] = mapped_column(String(512), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
