from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from starlette.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel, EmailStr
from app.database import get_db
from app.models.user import User
from app.models.watchlist import Watchlist
from app.core.auth import hash_password, verify_password, create_token
from app.config import settings

router = APIRouter()


class RegisterRequest(BaseModel):
    email: EmailStr
    name: str
    password: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_name: str


@router.post("/register", response_model=TokenResponse)
async def register(req: RegisterRequest, db: AsyncSession = Depends(get_db)):
    existing = await db.execute(select(User).where(User.email == req.email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(email=req.email, name=req.name, hashed_password=await run_in_threadpool(hash_password, req.password))
    db.add(user)
    try:
        await db.flush()
        db.add(Watchlist(user_id=user.id, name="My Watchlist"))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if await db.scalar(select(User.id).where(User.email == req.email)):
            raise HTTPException(status_code=409, detail="Email already registered")
        raise
    await db.refresh(user)
    return TokenResponse(
        access_token=create_token(str(user.id)),
        user_name=user.name,
    )


@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == req.email))
    user = result.scalar_one_or_none()
    if not user or not await run_in_threadpool(verify_password, req.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    return TokenResponse(
        access_token=create_token(str(user.id), str(uuid4()) if user.email == settings.demo_user_email else None),
        user_name=user.name,
    )


@router.post("/demo-login", response_model=TokenResponse)
async def demo_login(db: AsyncSession = Depends(get_db)):
    """One-click demo access for judges. Creates demo user if not present."""
    result = await db.execute(select(User).where(User.email == settings.demo_user_email))
    user = result.scalar_one_or_none()
    if not user:
        await db.execute(insert(User).values(
            email=settings.demo_user_email,
            name="Demo User",
            hashed_password=await run_in_threadpool(hash_password, settings.demo_user_password),
        ).on_conflict_do_nothing(index_elements=["email"]))
        await db.commit()
        user = await db.scalar(select(User).where(User.email == settings.demo_user_email))
    return TokenResponse(
        access_token=create_token(str(user.id), str(uuid4())),
        user_name="Demo User",
    )
