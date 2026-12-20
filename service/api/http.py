from __future__ import annotations

import time
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request, Response

from service.android.http import router as android_router
from service.auth import AuthenticationError, b64d
from service.system_logging import clear_system_logs, read_system_logs, system_log_files

from .security import cookie_secure, require_loopback
from .state import REMEMBER_COOKIE_MAX_AGE, REMEMBER_COOKIE_NAME, context

router = APIRouter()


@router.post("/auth/remember")
async def remember_auth(request: Request, response: Response, payload: dict[str, Any]) -> Dict[str, Any]:
    try:
        session_id = str(payload.get("session_id", ""))
        proof = b64d(str(payload.get("proof", "")))
        session = context.auth_manager.verify_remember_proof(session_id=session_id, proof=proof)
        token, expires_at = context.auth_manager.issue_remember_token(session)
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    max_age = max(0, min(REMEMBER_COOKIE_MAX_AGE, int(expires_at - time.time())))
    response.set_cookie(
        REMEMBER_COOKIE_NAME,
        token,
        max_age=max_age,
        httponly=True,
        secure=cookie_secure(request),
        samesite="lax",
        path="/",
    )
    return {"ok": True, "expires_at": expires_at}


@router.post("/auth/logout")
async def logout_auth(request: Request, response: Response) -> Dict[str, Any]:
    response.delete_cookie(
        REMEMBER_COOKIE_NAME,
        httponly=True,
        secure=cookie_secure(request),
        samesite="lax",
        path="/",
    )
    return {"ok": True}


@router.get("/health")
async def health() -> Dict[str, Any]:
    statuses = context.runtime.current_status()
    auth_state = context.auth_manager.password_state
    return {
        "ok": True,
        "plugins_api_version": 1,
        "statuses": statuses,
        "auth": {
            "initialized": auth_state.initialized,
            "pwd_epoch": auth_state.pwd_epoch,
            "server_sign_public_key": context.auth_manager.server_public_key_b64(),
            "key_reset_supported": True,
        },
    }


@router.get("/system/logs")
async def system_logs(
    request: Request,
    limit: int = 2000,
    level: str = "",
    query: str = "",
) -> Dict[str, Any]:
    require_loopback(request)
    return {
        "entries": read_system_logs(
            context.project_root,
            limit=max(1, min(limit, 10000)),
            level=level or None,
            query=query or None,
        ),
        "files": system_log_files(context.project_root),
    }


@router.post("/system/logs/clear")
async def clear_logs(request: Request) -> Dict[str, Any]:
    require_loopback(request)
    clear_system_logs(context.project_root)
    return {"ok": True}


router.include_router(android_router)
