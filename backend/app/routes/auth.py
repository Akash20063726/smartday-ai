import uuid
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, status, Response
from sqlalchemy.orm import Session

from ..config import COOKIE_SECURE
from ..database import get_db
from ..models import User, UserSettings, PasswordResetToken
from ..schemas import (
    UserRegister,
    UserLogin,
    UserOut,
    UserProfileUpdate,
    PasswordChange,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    TokenResponse,
)
from ..auth import (
    hash_password,
    verify_password,
    create_access_token,
    get_current_user,
    REMEMBER_ME_EXPIRE_DAYS,
)
from ..timezone_utils import utc_now

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(body: UserRegister, response: Response, db: Session = Depends(get_db)):
    email_clean = body.email.strip().lower()
    existing = db.query(User).filter(User.email == email_clean).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email address already exists. Please log in instead.",
        )

    pw_hash = hash_password(body.password)
    user = User(
        full_name=body.full_name.strip(),
        email=email_clean,
        password_hash=pw_hash,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # Create default user settings (Asia/Kolkata default timezone)
    settings = UserSettings(user_id=user.id, timezone="Asia/Kolkata")
    db.add(settings)
    db.commit()

    # Generate JWT
    token = create_access_token({"sub": str(user.id), "email": user.email})
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=86400,
    )

    return {"access_token": token, "token_type": "bearer", "user": user}


@router.post("/login", response_model=TokenResponse)
def login(body: UserLogin, response: Response, db: Session = Depends(get_db)):
    email_clean = body.email.strip().lower()
    user = db.query(User).filter(User.email == email_clean).first()
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password. Please check your credentials and try again.",
        )

    if body.remember_me:
        expires = timedelta(days=REMEMBER_ME_EXPIRE_DAYS)
        max_age = REMEMBER_ME_EXPIRE_DAYS * 86400
    else:
        expires = timedelta(hours=24)
        max_age = 86400

    token = create_access_token({"sub": str(user.id), "email": user.email}, expires_delta=expires)
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=max_age,
    )

    return {"access_token": token, "token_type": "bearer", "user": user}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie("access_token", secure=COOKIE_SECURE, samesite="lax")
    return {"ok": True, "message": "Successfully logged out."}


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    settings = db.query(UserSettings).filter(UserSettings.user_id == current_user.id).first()
    if not settings:
        settings = UserSettings(user_id=current_user.id, timezone="Asia/Kolkata")
        db.add(settings)
        db.commit()
        db.refresh(settings)

    return {
        "user": UserOut.model_validate(current_user).model_dump(mode="json"),
        "settings": {
            "id": settings.id,
            "sound_enabled": settings.sound_enabled,
            "sound_volume": settings.sound_volume,
            "notification_enabled": settings.notification_enabled,
            "reminder_minutes": settings.reminder_minutes,
            "work_start_hour": settings.work_start_hour,
            "work_end_hour": settings.work_end_hour,
            "timezone": settings.timezone,
            "theme": settings.theme,
        },
    }


@router.put("/profile")
def update_profile(
    body: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    new_email = body.email.strip().lower()
    if new_email != current_user.email:
        conflict = db.query(User).filter(User.email == new_email, User.id != current_user.id).first()
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This email address is already in use by another account.",
            )
        current_user.email = new_email

    current_user.full_name = body.full_name.strip()
    db.commit()
    db.refresh(current_user)
    return {"ok": True, "user": UserOut.model_validate(current_user).model_dump(mode="json")}


@router.post("/change-password")
def change_password(
    body: PasswordChange,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(body.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    current_user.password_hash = hash_password(body.new_password)
    db.commit()
    return {"ok": True, "message": "Password changed successfully."}


@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordRequest, db: Session = Depends(get_db)):
    email_clean = body.email.strip().lower()
    user = db.query(User).filter(User.email == email_clean).first()
    if not user:
        return {
            "ok": True,
            "message": "If an account exists with this email, instructions have been generated.",
            "has_email_service": False,
            "notice": "External SMTP email delivery is not configured.",
            "reset_token": None,
        }

    token = str(uuid.uuid4())
    expires_at = utc_now() + timedelta(hours=1)
    reset_record = PasswordResetToken(
        user_id=user.id,
        token=token,
        expires_at=expires_at,
        used=False,
    )
    db.add(reset_record)
    db.commit()

    return {
        "ok": True,
        "message": "Password reset token generated successfully.",
        "has_email_service": False,
        "notice": "External SMTP email delivery is not configured. Your secure recovery token is shown below for direct reset.",
        "reset_token": token,
    }


@router.post("/reset-password")
def reset_password(body: ResetPasswordRequest, db: Session = Depends(get_db)):
    token_record = db.query(PasswordResetToken).filter(
        PasswordResetToken.token == body.token.strip(),
        PasswordResetToken.used == False,  # noqa: E712
    ).first()

    if not token_record or token_record.expires_at < utc_now():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    user = db.get(User, token_record.user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    user.password_hash = hash_password(body.new_password)
    token_record.used = True
    db.commit()

    return {"ok": True, "message": "Your password has been successfully reset. You can now log in."}
