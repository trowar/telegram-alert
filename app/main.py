from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from .config import settings
from .storage import build_capture, list_captures, read_capture, save_capture

app = FastAPI(title="Aliyun Webhook Probe", version="0.1.0")

_WEBHOOK_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


def _extract_debug_token(request: Request, query_debug_token: str | None) -> str:
    header_token = request.headers.get("X-Debug-Token", "").strip()
    if header_token:
        return header_token
    return (query_debug_token or "").strip()


def _check_debug_token(request: Request, query_debug_token: str | None) -> None:
    expected = settings.debug_token
    if not expected:
        raise HTTPException(status_code=503, detail="DEBUG_TOKEN is not configured")

    provided = _extract_debug_token(request, query_debug_token)
    if provided != expected:
        raise HTTPException(status_code=401, detail="Invalid debug token")


def _check_alert_token(request: Request) -> None:
    expected = settings.alert_token
    if not expected:
        return

    provided = request.headers.get("X-Alert-Token", "").strip()
    if not provided:
        provided = request.query_params.get("token", "").strip()

    if provided != expected:
        raise HTTPException(status_code=401, detail="Invalid alert token")


async def _read_request_payload(request: Request) -> tuple[str, Any]:
    raw_body = await request.body()
    body_text = raw_body.decode("utf-8", errors="replace")
    body_json: Any = None

    content_type = request.headers.get("content-type", "").lower()
    if "application/json" in content_type and body_text.strip():
        try:
            body_json = json.loads(body_text)
        except json.JSONDecodeError:
            body_json = None

    return body_text, body_json


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.api_route("/webhook/aliyun", methods=_WEBHOOK_METHODS)
@app.api_route("/webhook/aliyun/{rest_of_path:path}", methods=_WEBHOOK_METHODS)
async def receive_aliyun_webhook(request: Request, rest_of_path: str = "") -> JSONResponse:
    _check_alert_token(request)

    body_text, body_json = await _read_request_payload(request)
    full_path = str(request.url.path)
    capture = build_capture(
        method=request.method,
        path=full_path,
        query_params=dict(request.query_params),
        headers=dict(request.headers),
        body_text=body_text,
        body_json=body_json,
        client_ip=request.client.host if request.client else "",
        content_type=request.headers.get("content-type", ""),
    )
    save_capture(capture)

    return JSONResponse(
        {
            "ok": True,
            "capture_id": capture["id"],
            "message": "Webhook received",
            "possible_verification_codes": capture["possible_verification_codes"],
        }
    )


@app.get("/debug/captures")
async def debug_captures(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    debug_token: str | None = None,
) -> dict[str, Any]:
    _check_debug_token(request, debug_token)
    return {"items": list_captures(limit=limit)}


@app.get("/debug/captures/{record_id}")
async def debug_capture_detail(
    record_id: str,
    request: Request,
    debug_token: str | None = None,
) -> dict[str, Any]:
    _check_debug_token(request, debug_token)

    record = read_capture(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Capture not found")

    return record
