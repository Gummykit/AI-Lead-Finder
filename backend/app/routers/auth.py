import hmac

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.deps import get_current_user
from app.models.user import User
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, SignupInfo, TokenResponse, UserOut
from app.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


async def _is_first_account(db: AsyncSession) -> bool:
    return (await db.execute(select(func.count(User.id)))).scalar_one() == 0


@router.get("/signup-info", response_model=SignupInfo)
async def signup_info(db: AsyncSession = Depends(get_db)):
    return SignupInfo(invite_required=bool(settings.signup_invite_code) or not await _is_first_account(db))


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, db: AsyncSession = Depends(get_db)):
    # Sign-up is invite-only, because every account can spend the shared AI
    # model quota. Without a configured code, only the first account may be
    # created; after that, registration stays closed until one is set.
    if settings.signup_invite_code:
        supplied = (payload.invite_code or "").encode()
        if not hmac.compare_digest(supplied, settings.signup_invite_code.encode()):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="A valid invite code is required to sign up")
    elif not await _is_first_account(db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sign-up is closed. Ask the owner for an invite code.")

    existing = await db.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(str(user.id))
    return AuthResponse(user=UserOut.model_validate(user), token=token)


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == payload.email))
    user = result.scalar_one_or_none()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    token = create_access_token(str(user.id))
    return TokenResponse(token=token)


@router.get("/me", response_model=UserOut)
async def get_me(current_user: User = Depends(get_current_user)):
    return UserOut.model_validate(current_user)
