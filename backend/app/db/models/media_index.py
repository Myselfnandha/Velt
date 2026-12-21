from typing import Optional
from sqlalchemy import BigInteger, Boolean, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MediaIndex(Base):
    """Persistent media index row for a video/document message in a Telegram chat."""

    __tablename__ = "media_index"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, default="default", server_default="default")
    chat_id: Mapped[str] = mapped_column(String, nullable=False)
    chat_title: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    message_id: Mapped[int] = mapped_column(Integer, nullable=False)
    document_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    filename: Mapped[str] = mapped_column(String, nullable=False)
    title: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    duration: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    width: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    height: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    resolution: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    mime_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    is_series: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    series_name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    show_key: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    season: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    episode: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    date: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    has_thumb: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    is_mkv: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    parser_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    updated_at: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")

    __table_args__ = (
        UniqueConstraint("user_id", "chat_id", "message_id", name="uq_media_index_user_chat_msg"),
        Index("ix_media_index_user_chat", "user_id", "chat_id"),
        Index("ix_media_index_user_date", "user_id", "date"),
        Index("ix_media_index_user_doc", "user_id", "document_id"),
        Index("ix_media_index_user_series", "user_id", "is_series", "show_key"),
    )


class MediaIndexCursor(Base):
    """Per-chat resumable scan cursor and exclusion/reconcile state."""

    __tablename__ = "media_index_cursors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, default="default", server_default="default")
    chat_id: Mapped[str] = mapped_column(String, nullable=False)
    chat_title: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    last_msg_id: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    oldest_msg_id: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    backfill_done: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    excluded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    last_reconciled_at: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="idle", server_default="idle")
    flood_wait_until: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")

    __table_args__ = (
        UniqueConstraint("user_id", "chat_id", name="uq_media_index_cursor_user_chat"),
        Index("ix_media_index_cursor_user_status", "user_id", "status"),
    )
