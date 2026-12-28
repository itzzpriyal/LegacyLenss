from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.models import User
from app.schemas import RefreshTokenRequest, Token, UserCreate, UserLogin, UserOut
from app.services.auth_service import (
    create_access_token,
    create_refresh_token,
    hash_password,
    record_audit_log,
    revoke_refresh_token,
    rotate_refresh_token,
    verify_password,
)
from app.dependencies import get_current_user

router = APIRouter()


@router.post("/register", response_model=Token)
def register(body: UserCreate, request: Request, db: Session = Depends(get_db)):
    """Create a new account."""
    existing = db.query(User).filter(User.email == body.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email already exists",
        )
    if len(body.password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters",
        )

    user = User(email=body.email, hashed_password=hash_password(body.password), role="member")
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token({"sub": user.id, "role": user.role})
    refresh = create_refresh_token(db, user.id)
    record_audit_log(db, user.id, "auth.register", "user", user.id, request.client.host if request.client else None)
    return Token(access_token=token, refresh_token=refresh, user=UserOut.model_validate(user))


@router.post("/login", response_model=Token)
def login(body: UserLogin, request: Request, db: Session = Depends(get_db)):
    """Authenticate and receive access + refresh JWTs."""
    user = db.query(User).filter(User.email == body.email).first()
    if not user or not verify_password(body.password, user.hashed_password):
        record_audit_log(db, None, "auth.login_failed", "user", body.email, request.client.host if request.client else None)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    token = create_access_token({"sub": user.id, "role": user.role})
    refresh = create_refresh_token(db, user.id)
    record_audit_log(db, user.id, "auth.login", "user", user.id, request.client.host if request.client else None)
    return Token(access_token=token, refresh_token=refresh, user=UserOut.model_validate(user))


@router.post("/refresh", response_model=Token)
def refresh_token(body: RefreshTokenRequest, db: Session = Depends(get_db)):
    """Rotate refresh token and issue a fresh access token."""
    rotated = rotate_refresh_token(db, body.refresh_token)
    if not rotated:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")
    user_id, new_refresh = rotated
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    token = create_access_token({"sub": user.id, "role": user.role})
    return Token(access_token=token, refresh_token=new_refresh, user=UserOut.model_validate(user))


@router.post("/logout")
def logout(body: RefreshTokenRequest, db: Session = Depends(get_db)):
    """Revoke a refresh token."""
    revoke_refresh_token(db, body.refresh_token)
    return {"status": "logged_out"}


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)):
    """Return the current authenticated user."""
    return current_user
