from datetime import datetime, timedelta
import hashlib
import secrets
from typing import Optional
import bcrypt
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.config import settings
from app.models.models import AuditLog, RefreshToken


def hash_password(plain: str) -> str:
    salt = bcrypt.gensalt(rounds=8)
    return bcrypt.hashpw(plain.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(days=settings.JWT_EXPIRE_DAYS))
    to_encode.update({"exp": expire, "type": "access"})
    return jwt.encode(to_encode, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        return payload
    except JWTError:
        return None


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def create_refresh_token(db: Session, user_id: str) -> str:
    raw = secrets.token_urlsafe(48)
    rt = RefreshToken(
        user_id=user_id,
        token_hash=_hash_token(raw),
        expires_at=datetime.utcnow() + timedelta(days=settings.JWT_REFRESH_EXPIRE_DAYS),
    )
    db.add(rt)
    db.commit()
    return raw


def rotate_refresh_token(db: Session, raw_token: str) -> Optional[tuple[str, str]]:
    """Validate and rotate a refresh token. Returns (user_id, new_raw_token) or None."""
    th = _hash_token(raw_token)
    rt = db.query(RefreshToken).filter(
        RefreshToken.token_hash == th,
        RefreshToken.revoked == False,  # noqa: E712
    ).first()
    if not rt or rt.expires_at < datetime.utcnow():
        return None
    rt.revoked = True
    db.commit()
    new_raw = create_refresh_token(db, rt.user_id)
    return rt.user_id, new_raw


def revoke_refresh_token(db: Session, raw_token: str) -> None:
    th = _hash_token(raw_token)
    rt = db.query(RefreshToken).filter(RefreshToken.token_hash == th).first()
    if rt:
        rt.revoked = True
        db.commit()


def record_audit_log(
    db: Session,
    user_id: Optional[str],
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    details: Optional[dict] = None,
) -> None:
    try:
        db.add(AuditLog(
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            ip_address=ip_address,
            details=details,
        ))
        db.commit()
    except Exception:
        db.rollback()
