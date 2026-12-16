"""注册 / 登录接口（用户名 + 密码）。

手机验证码登录的接入点见 ``登录流程`` 说明：新增 ``POST /auth/sms/send`` 与
``POST /auth/sms/login``，校验验证码后走同一套 ``_token_response`` 签发 JWT 即可。
"""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.core.exceptions import ConflictError, UnauthorizedError
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenOut, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_response(user: User) -> TokenOut:
    return TokenOut(
        access_token=create_access_token(user.id),
        user=UserOut.model_validate(user),
    )


@router.post("/register", response_model=TokenOut, status_code=201)
def register(payload: RegisterRequest, db: DbSession) -> TokenOut:
    username = payload.username.strip()
    exists = db.scalars(select(User).where(User.username == username)).first()
    if exists is not None:
        raise ConflictError("用户名已被占用")

    user = User(username=username, password_hash=hash_password(payload.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return _token_response(user)


@router.post("/login", response_model=TokenOut)
def login(payload: LoginRequest, db: DbSession) -> TokenOut:
    user = db.scalars(
        select(User).where(User.username == payload.username.strip())
    ).first()
    # 用户不存在、账号没有设密码（手机号账号）、密码错误统一提示，避免探测用户名
    if (
        user is None
        or not user.is_active
        or not user.password_hash
        or not verify_password(payload.password, user.password_hash)
    ):
        raise UnauthorizedError("用户名或密码错误")
    return _token_response(user)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)
