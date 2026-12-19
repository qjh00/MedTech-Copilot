# -*- coding: utf-8 -*-
"""FastAPI 应用入口（T-22）。

- 挂载 API 路由（05 §8 契约）；
- 统一请求校验错误 → 错误信封（05 §8）；
- 托管前端构建产物 web/dist（SPA 单页，前端仅经 API 访问后端，05 §9.1）。
"""
import mimetypes

# Windows 注册表里 .js 的 Content Type 可能是 text/plain（2026-12-09 实测环境如此），
# ES module（ECMAScript 模块）脚本 MIME 类型错误时浏览器拒执行 → 页面白屏。
# 必须在任何静态服务之前把 .js/.mjs 显式注册为 application/javascript。
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.staticfiles import NotModifiedResponse

from app.api import chat as chat_api
from app.api import doc as doc_api
from app.api import gov as gov_api
from app.api import sr as sr_api
from app.api import wo as wo_api
from app.api import auth_api, users_api  # iter-v3.2 新增认证
from app.api import handoff as handoff_api  # iter-v4 交接单
from app.config import PROJECT_ROOT, load_settings
from app import db as db_module

WEB_DIST = PROJECT_ROOT / "web" / "dist"


class _AssetsStatic(StaticFiles):
    """静态资源服务：304（Not Modified，未修改）响应也带上 Content-Type。

    Starlette 默认的 NotModifiedResponse 只保留 etag 等 6 个头、剥掉 Content-Type，
    导致浏览器缓存里修复前的错误头（text/plain）永远无法刷新，ES 模块（ECMAScript 模块）
    持续被浏览器拒绝执行 → 白屏。RFC 7232 允许 304 携带头字段且缓存必须用其刷新记录。
    """

    def file_response(self, full_path, stat_result, scope):
        response = FileResponse(full_path, stat_result=stat_result)
        if self.is_not_modified(response.headers, Headers(scope=scope)):
            kept = {name: value for name, value in response.headers.items()
                    if name in NotModifiedResponse.NOT_MODIFIED_HEADERS}
            kept["content-type"] = response.media_type or "application/octet-stream"
            return Response(status_code=304, headers=kept)
        return response


def create_app(db_path=None) -> FastAPI:
    app = FastAPI(title="MedTech Copilot", docs_url="/api/docs-ui",
                  openapi_url="/api/openapi.json")

    # 每请求一个 SQLite 连接（WAL/短事务，MVP 单机）
    _db_path = db_path or load_settings().db_path

    def _db():
        return db_module.connect(_db_path)

    app.state.db = _db
    app.state.db_path = _db_path

    app.include_router(chat_api.router)
    app.include_router(doc_api.router)
    app.include_router(wo_api.router)
    app.include_router(gov_api.router)
    app.include_router(sr_api.router)
    app.include_router(auth_api.router)   # iter-v3.2
    app.include_router(users_api.router)  # iter-v3.2
    app.include_router(handoff_api.router)  # iter-v4

    @app.middleware("http")
    async def _reject_invalid_bearer(request: Request, call_next):
        """带 Authorization 头但 token 无效/被吊销 → 401 NOT_AUTHORIZED。

        - 无 Authorization 头：保持旧接口兼容（O-02/O-04）；
        - /api/auth/*：保留认证模块既有 200 + ok:false 契约（登录/登出/me/改密）。
        """
        path = request.url.path
        auth_header = request.headers.get("authorization")
        if path.startswith("/api/") and not path.startswith("/api/auth/") and auth_header:
            conn = app.state.db()
            try:
                resolved = auth_api.resolve_legacy_actor(conn, request)
            finally:
                conn.close()
            if resolved is None:
                return JSONResponse(status_code=401, content={
                    "ok": False,
                    "error": {"code": "NOT_AUTHORIZED", "message": "登录已失效，请重新登录"},
                })
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError):
        first = (exc.errors() or [{}])[0]
        return JSONResponse(status_code=400, content={
            "error": {"code": "INVALID_REQUEST",
                      "message": f"请求参数不合法：{first.get('msg', '')}",
                      "category": None, "handoff": False}})

    @app.get("/api/health")
    def health():
        return {"ok": True}

    # 前端静态资源（web/dist 由 `npm run build` 生成）
    if WEB_DIST.exists():
        assets = WEB_DIST / "assets"
        if assets.exists():
            app.mount("/assets", _AssetsStatic(directory=assets), name="assets")

        @app.get("/")
        def index():
            return FileResponse(WEB_DIST / "index.html")

        @app.get("/{full_path:path}")
        def spa_fallback(full_path: str):
            # SPA 路由回退；API 路径不参与（由上方路由处理，404 语义保留）
            if full_path.startswith("api/"):
                return JSONResponse(status_code=404, content={
                    "error": {"code": "NOT-FOUND", "message": f"接口不存在：/{full_path}",
                              "category": None, "handoff": False}})
            return FileResponse(WEB_DIST / "index.html")

    return app


app = create_app()
