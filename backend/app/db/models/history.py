from typing import Optional
from sqlalchemy import BigInteger, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UploadHistory(Base):
    __tablename__ = "upload_history"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, default="default", server_default="default")
    filename: Mapped[str] = mapped_column(String, nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mime_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    chat_id: Mapped[str] = mapped_column(String, nullable=False)
    chat_name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    message_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    telegram_file_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    caption: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    send_as: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    completed_at: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    parts_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=1, server_default="1")

    __table_args__ = (
        Index("idx_history_created", "created_at"),
        Index("idx_history_user_created", "user_id", "created_at"),
    )


class CinemaVideosCache(Base):
    __tablename__ = "cinema_videos_cache"

    user_id: Mapped[str] = mapped_column(String, primary_key=True, default="default", server_default="default")
    account_id: Mapped[str] = mapped_column(String, primary_key=True, default="default", server_default="default")
    chat_id: Mapped[str] = mapped_column(String, primary_key=True)
    videos_json: Mapped[str] = mapped_column(Text, nullable=False)
    video_count: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False)
