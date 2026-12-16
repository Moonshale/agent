"""自定义业务异常与全局异常处理。"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    """业务异常基类，统一映射成 JSON 错误响应。"""

    status_code = 500
    code = "internal_error"

    def __init__(self, detail: str = "服务内部错误") -> None:
        self.detail = detail
        super().__init__(detail)


class BadRequestError(AppError):
    status_code = 400
    code = "bad_request"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class UpstreamError(AppError):
    """下游依赖（模型服务、向量库等）失败。"""

    status_code = 502
    code = "upstream_error"


class UnauthorizedError(AppError):
    """未登录或凭证失效。"""

    status_code = 401
    code = "unauthorized"


class ConflictError(AppError):
    """唯一字段冲突（如用户名已被注册）。"""

    status_code = 409
    code = "conflict"


def user_facing_message(exc: Exception) -> str:
    """把异常转成可直接展示给用户的提示，不把上游/内部原始错误透给前端。"""
    if isinstance(exc, UpstreamError):
        return "AI 服务暂时不可用，请稍后重试"
    if isinstance(exc, AppError):
        return exc.detail
    return "服务暂时不可用，请稍后重试"


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        detail = exc.detail
        if isinstance(exc, UpstreamError):
            # 下游依赖 (模型/联网搜索等) 的原始报错只进日志与链路，不给用户看
            detail = user_facing_message(exc)
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "detail": detail},
        )
