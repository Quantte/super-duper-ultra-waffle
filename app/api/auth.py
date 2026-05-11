from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.core.security import (
    create_plain_token,
    hash_password,
    hash_token,
    token_expiry,
    verify_password,
)
from app.models.auth import AccessToken
from app.models.user import User
from app.schemas.auth import (
    EmailUpdateRequest,
    LoginRequest,
    PasswordUpdateRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.services.mail import send_email_changed_notice, send_welcome_email

router = APIRouter()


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
        AccessToken(token_hash=hash_token(plain_token), user_id=user.id, expires_at=token_expiry())
    )
    db.commit()
    return TokenResponse(access_token=plain_token)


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
