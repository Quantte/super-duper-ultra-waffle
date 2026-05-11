from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_token, utcnow
from app.db.session import get_db
from app.models.auth import AccessToken
from app.models.user import User

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")

    plain_token = authorization.split(" ", 1)[1].strip()
    token = db.scalar(select(AccessToken).where(AccessToken.token_hash == hash_token(plain_token)))
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token"
        )

    now = datetime.now(UTC) if token.expires_at.tzinfo is not None else utcnow()
    if token.revoked_at is not None or token.expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token"
        )

    token.last_used_at = utcnow()
    db.commit()
    return token.user


CurrentUser = Annotated[User, Depends(get_current_user)]
