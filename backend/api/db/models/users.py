from sqlalchemy import Boolean, Column, Integer, String, ForeignKey, DateTime
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
import secrets
import uuid
from api.db.database import Base


class User(Base):
    __tablename__ = "user"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(
        "email", String(length=264), unique=True, index=True, nullable=False
    )
    hashed_password = Column(String(length=72), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    is_superuser = Column(Boolean, default=False, nullable=False)
    auth_version = Column(String(64), default=lambda: secrets.token_hex(32), nullable=False)
    # Stable across password changes; a recreated username/SQLite id gets a
    # different identity and cannot inherit the previous account's task history.
    account_instance = Column(String(36), default=lambda: str(uuid.uuid4()), nullable=False)
    otp_last_step = Column(Integer, nullable=True)

    # New fields for 2FA and Roles
    # Stores the Fernet-ENCRYPTED TOTP seed ("v2:" prefix + ciphertext),
    # which runs ~120-200 chars — not the raw 32-char base32 secret. The
    # old length=32 was silently ignored by SQLite but would reject every
    # 2FA enrolment on PostgreSQL/MySQL with a value-too-long error.
    otp_secret = Column(String(length=512), nullable=True)
    is_2fa_enabled = Column(Boolean, default=False, nullable=False)
    # Storing permissions as boolean columns for explicit clarity as requested
    # "Restart, start, stop, remove/delete"
    perm_start = Column(Boolean, default=False)
    perm_stop = Column(Boolean, default=False)
    perm_restart = Column(Boolean, default=False)
    perm_delete = Column(Boolean, default=False)
    # roles field can be kept for future or generic roles like "admin" (which is is_superuser)
    roles = Column(String(length=512), default="", nullable=True)

    keys = relationship("APIKEY", backref="user_key", cascade="all, delete-orphan")


class APIKEY(Base):
    __tablename__ = "apikeys"
    id = Column(Integer, primary_key=True, index=True)
    key_name = Column(String().with_variant(String(512), "mysql"), index=True, nullable=False)
    jti = Column(String().with_variant(String(255), "mysql"), unique=True, index=True, nullable=False)
    # SHA256 hash of the key's unique JTI. Used only as a defence-in-depth
    # lookup value; the actual bearer-token verification relies on the JWT
    # signature and JTI blacklist. The JTI is a high-entropy UUID, so a fast
    # hash is sufficient here and avoids bcrypt's 72-byte input limit.
    hashed_key = Column(String(length=64), unique=True, index=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        unique=False,
        index=False,
        default=lambda: datetime.now(timezone.utc),
    )
    # Expiration of the underlying JWT; needed so that a revoked API key's
    # blacklist entry can be auto-pruned once the token naturally expires.
    expires = Column(DateTime(timezone=True), nullable=True)
    user = Column(Integer, ForeignKey("user.id"))

class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id = Column(Integer, primary_key=True, index=True)
    ip_address = Column(String().with_variant(String(64), "mysql"), index=True)
    username = Column(String().with_variant(String(264), "mysql"), index=True)
    timestamp = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    success = Column(Boolean)
