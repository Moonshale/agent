"""用户表。

密码和手机验证码两种登录方式共用这张表：

- 用户名注册时写 ``username`` + ``password_hash``；
- 手机验证码将来接入时按 ``phone`` 找用户，没有就建一条 ``password_hash`` 为空的记录。
"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class User(TimestampMixin, Base):
    __tablename__ = "users"

    # 主键用 32 位十六进制 uuid 字符串：其他表直接以字符串存 user_id，也兼容历史的 "default"
    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: uuid4().hex
    )
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True, index=True)
    # 手机验证码注册的账号可以没有密码
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
