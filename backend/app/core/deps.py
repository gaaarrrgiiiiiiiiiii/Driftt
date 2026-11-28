"""
FastAPI dependency injection helpers.
"""
from uuid import UUID

from sqlalchemy import select
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.config import settings
from app.core.auth import token_claims
from app.models.cursor import DEFAULT_SESSION
from app.models.user import User
from app.models.watchlist import Watchlist

bearer_scheme = HTTPBearer()


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    claims = token_claims(credentials.credentials)
    try:
        user_id = UUID(claims["sub"])
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if user.email == settings.demo_user_email:
        if not claims.get("jti"):
            raise HTTPException(status_code=401, detail="Start a new demo session")
        request.state.seen_session = UUID(claims["jti"])
    return user


def seen_session(request: Request) -> UUID:
    return getattr(request.state, "seen_session", DEFAULT_SESSION)


async def require_watchlist_owner(db: AsyncSession, user_id: UUID, watchlist_id: UUID) -> None:
    result = await db.execute(
        select(Watchlist.id).where(Watchlist.id == watchlist_id, Watchlist.user_id == user_id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Watchlist not found")


async def get_owned_watchlist_id(
    watchlist_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UUID:
    await require_watchlist_owner(db, user.id, watchlist_id)
    return watchlist_id
