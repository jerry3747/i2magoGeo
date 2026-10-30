"""HTTP 入口。变更请求校验来源。"""

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import engine
from app.errors import ApiError
from app.migrations import ensure_schema
from app.services import apm
from app.routes.account import router as account_router
from app.routes.admin import router as admin_router
from app.routes.auth import router as auth_router
from app.routes.detections import router as detection_router
from app.routes.drafts import router as draft_router
from app.routes.reports import router as report_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # 建表 + 补列 + 索引 + 授予管理员，幂等。
    ensure_schema(engine)
    yield


app = FastAPI(title="i2magoGeo", lifespan=lifespan)


@app.exception_handler(ApiError)
async def handle_api_error(_request: Request, exc: ApiError):
    return JSONResponse(status_code=exc.status, content={"error": {"code": exc.code, "message": exc.message}})


@app.middleware("http")
async def measure_latency(request: Request, call_next):
    """记录 /api 的响应耗时，供后台的延迟面板用。轮询接口不计入。"""
    if not request.url.path.startswith("/api"):
        return await call_next(request)
    started = time.perf_counter()
    response = await call_next(request)
    if request.url.path not in apm.SKIP_PATHS:
        apm.record(request.method, request.url.path, response.status_code, (time.perf_counter() - started) * 1000)
    return response


@app.middleware("http")
async def check_origin(request: Request, call_next):
    if request.method in {"POST", "PATCH", "DELETE"} and request.url.path.startswith("/api"):
        origin = (request.headers.get("origin") or "").rstrip("/")
        if origin not in get_settings().allowed_origins:
            return JSONResponse(
                status_code=403,
                content={"error": {"code": "forbidden", "message": "来源不被允许"}},
            )
    return await call_next(request)


app.include_router(auth_router)
app.include_router(account_router)
app.include_router(admin_router)
app.include_router(detection_router)
app.include_router(report_router)
app.include_router(draft_router)


@app.get("/api/meta")
async def meta():
    """公开信息：本次启用的平台。首页展示采样范围用，不需要登录。"""
    names = get_settings().platform_names
    labels = {
        "deepseek": "DeepSeek",
        "kimi": "Kimi",
        "doubao": "豆包",
        "yuanbao": "元宝",
        "qwen": "千问",
    }
    return {
        "platforms": [{"name": name, "label": labels.get(name, name)} for name in names],
        "query_target": get_settings().query_target,
    }
