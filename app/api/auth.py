from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.core.security import (
    create_plain_token,
    hash_password,
    hash_token,
    token_expiry,
    utcnow,
    verify_password,
)
from app.models.auth import AccessToken, PasswordResetToken
from app.models.user import User
from app.schemas.auth import (
    EmailUpdateRequest,
    LoginRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    PasswordUpdateRequest,
    PersonalTokenCreate,
    PersonalTokenCreated,
    PersonalTokenResponse,
    ProfileUpdateRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.services.mail import (
    send_email_changed_notice,
    send_password_reset_email,
    send_welcome_email,
)

router = APIRouter()


def _aware_now_for(value):
    return datetime.now(UTC) if value.tzinfo is not None else utcnow()


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: DbSession, background_tasks: BackgroundTasks) -> User:
    existing = db.scalar(select(User).where(User.email == payload.email.lower()))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user = User(email=payload.email.lower(), password_hash=hash_password(payload.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    background_tasks.add_task(send_welcome_email, user.email)
    return user


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: DbSession) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    plain_token = create_plain_token()
    db.add(
        AccessToken(
            token_hash=hash_token(plain_token),
            user_id=user.id,
            name="Login session",
            kind="session",
            expires_at=token_expiry(),
        )
    )
    db.commit()
    return TokenResponse(access_token=plain_token)


@router.post("/password-reset", status_code=status.HTTP_204_NO_CONTENT)
def request_password_reset(
    payload: PasswordResetRequest,
    db: DbSession,
    background_tasks: BackgroundTasks,
) -> None:
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is None:
        return

    plain_token = create_plain_token()
    reset_token = PasswordResetToken(
        token_hash=hash_token(plain_token),
        user_id=user.id,
        expires_at=utcnow() + timedelta(hours=1),
    )
    db.add(reset_token)
    db.commit()
    background_tasks.add_task(send_password_reset_email, user.email, plain_token)


@router.post("/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
def confirm_password_reset(payload: PasswordResetConfirm, db: DbSession) -> None:
    reset_token = db.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(payload.token))
    )
    if (
        reset_token is None
        or reset_token.used_at is not None
        or reset_token.expires_at <= _aware_now_for(reset_token.expires_at)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token",
        )

    now = utcnow()
    reset_token.user.password_hash = hash_password(payload.new_password)
    reset_token.used_at = now
    for token in db.scalars(select(AccessToken).where(AccessToken.user_id == reset_token.user_id)):
        token.revoked_at = now
    db.commit()


@router.get("/me", response_model=UserResponse)
def me(current_user: CurrentUser) -> User:
    return current_user


@router.patch("/me/email", response_model=UserResponse)
def update_email(
    payload: EmailUpdateRequest,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
) -> User:
    if not verify_password(payload.password, current_user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password")

    next_email = payload.email.lower()
    existing = db.scalar(select(User).where(User.email == next_email, User.id != current_user.id))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    current_user.email = next_email
    db.commit()
    db.refresh(current_user)
    background_tasks.add_task(send_email_changed_notice, current_user.email)
    return current_user


@router.patch("/me/profile", response_model=UserResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    db: DbSession,
    current_user: CurrentUser,
) -> User:
    username = payload.username.strip().lower() if payload.username else None
    if username:
        existing = db.scalar(
            select(User).where(User.username == username, User.id != current_user.id)
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Username already taken"
            )

    current_user.username = username
    current_user.first_name = payload.first_name.strip() if payload.first_name else None
    current_user.last_name = payload.last_name.strip() if payload.last_name else None
    db.commit()
    db.refresh(current_user)
    return current_user


@router.patch("/me/password", status_code=status.HTTP_204_NO_CONTENT)
def update_password(
    payload: PasswordUpdateRequest,
    db: DbSession,
    current_user: CurrentUser,
) -> None:
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password")

    current_user.password_hash = hash_password(payload.new_password)
    db.commit()


@router.get("/tokens", response_model=list[PersonalTokenResponse])
def list_tokens(db: DbSession, current_user: CurrentUser) -> list[PersonalTokenResponse]:
    rows = db.scalars(
        select(AccessToken)
        .where(AccessToken.user_id == current_user.id, AccessToken.kind == "personal")
        .order_by(AccessToken.created_at.desc())
    )
    return [
        PersonalTokenResponse(
            id=token.id,
            name=token.name or "Personal token",
            kind=token.kind or "personal",
            expires_at=token.expires_at,
            created_at=token.created_at,
            last_used_at=token.last_used_at,
            revoked_at=token.revoked_at,
        )
        for token in rows
    ]


@router.post("/tokens", response_model=PersonalTokenCreated, status_code=status.HTTP_201_CREATED)
def create_token(
    payload: PersonalTokenCreate, db: DbSession, current_user: CurrentUser
) -> PersonalTokenCreated:
    plain_token = create_plain_token()
    token = AccessToken(
        token_hash=hash_token(plain_token),
        user_id=current_user.id,
        name=payload.name,
        kind="personal",
        expires_at=utcnow() + timedelta(days=payload.expires_in_days),
    )
    db.add(token)
    db.commit()
    db.refresh(token)
    return PersonalTokenCreated(
        id=token.id,
        name=payload.name,
        token=plain_token,
        expires_at=token.expires_at,
    )


@router.delete("/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(token_id: str, db: DbSession, current_user: CurrentUser) -> None:
    token = db.scalar(
        select(AccessToken).where(
            AccessToken.id == token_id,
            AccessToken.user_id == current_user.id,
            AccessToken.kind == "personal",
        )
    )
    if token is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found")
    token.revoked_at = utcnow()
    db.commit()
