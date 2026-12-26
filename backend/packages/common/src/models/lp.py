"""Liquidity-provider connections an admin can add and switch between."""
import uuid
from datetime import datetime

from sqlalchemy import Column, String, Boolean, Integer, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID

from ..database import Base


class LPConnection(Base):
    __tablename__ = "lp_connections"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(100), nullable=False, unique=True)
    provider = Column(String(40), nullable=False, default="primexm_fix44")
    notes = Column(Text)

    pricing_enabled = Column(Boolean, nullable=False, default=True)
    pricing_host = Column(String(255), nullable=False, default="")
    pricing_port = Column(Integer, nullable=False, default=0)
    pricing_sender_comp_id = Column(String(64), nullable=False, default="")
    pricing_target_comp_id = Column(String(64), nullable=False, default="")
    pricing_username = Column(String(128), nullable=False, default="")
    pricing_password_enc = Column(Text, nullable=False, default="")
    pricing_ssl = Column(Boolean, nullable=False, default=False)

    trading_enabled = Column(Boolean, nullable=False, default=True)
    trading_host = Column(String(255), nullable=False, default="")
    trading_port = Column(Integer, nullable=False, default=0)
    trading_sender_comp_id = Column(String(64), nullable=False, default="")
    trading_target_comp_id = Column(String(64), nullable=False, default="")
    trading_username = Column(String(128), nullable=False, default="")
    trading_password_enc = Column(Text, nullable=False, default="")
    trading_ssl = Column(Boolean, nullable=False, default=True)
    trading_account = Column(String(128), nullable=False, default="")

    is_active = Column(Boolean, nullable=False, default=False)
    activated_at = Column(DateTime(timezone=True))
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow)
