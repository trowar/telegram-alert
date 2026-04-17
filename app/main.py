from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .config import settings
from .db import (
    add_robot,
    add_message,
    authenticate_user,
    delete_robot,
    get_message,
    get_robot,
    get_robot_by_slug,
    get_user_by_id,
    init_db,
    list_messages,
    list_robots,
    update_message_delivery_result,
    update_robot,
    update_user_password,
)
from .storage import (
    build_capture,
    extract_message_text,
    extract_verification_code,
    list_captures,
    read_capture,
    save_capture,
)
from .telegram import send_telegram_message

app = FastAPI(title="Telegram\u544a\u8b66\u673a\u5668\u4eba", version="1.0.0")
app.add_middleware(SessionMiddleware, secret_key=settings.session_secret, same_site="lax")
app.mount("/static", StaticFiles(directory=settings.static_dir), name="static")
templates = Jinja2Templates(directory=str(settings.templates_dir))

_WEBHOOK_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


@app.on_event("startup")
def startup() -> None:
    init_db()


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


def _current_user(request: Request) -> dict[str, Any] | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return get_user_by_id(int(user_id))


def _require_user(request: Request) -> dict[str, Any] | None:
    return _current_user(request)


def _set_flash(request: Request, kind: str, text: str) -> None:
    request.session["flash"] = {"kind": kind, "text": text}


def _pop_flash(request: Request) -> dict[str, str] | None:
    return request.session.pop("flash", None)


def _redirect(url: str, status_code: int = 303) -> RedirectResponse:
    return RedirectResponse(url=url, status_code=status_code)


def _template_context(request: Request, page: str, **extra: Any) -> dict[str, Any]:
    return {
        "request": request,
        "active_page": page,
        "current_user": _current_user(request),
        "flash": _pop_flash(request),
        **extra,
    }


def _robot_with_links(request: Request, robot: dict[str, Any]) -> dict[str, Any]:
    item = dict(robot)
    base_url = str(request.base_url).rstrip("/")
    item["short_webhook_url"] = f"{base_url}/w/{robot['webhook_slug']}"
    return item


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


@app.get("/", response_class=HTMLResponse)
async def root(request: Request) -> Response:
    return _redirect("/messages" if _current_user(request) else "/login")


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request) -> Response:
    if _current_user(request):
        return _redirect("/messages")

    return templates.TemplateResponse(
        request,
        "login.html",
        _template_context(request, "login"),
    )


@app.post("/login")
async def login_submit(request: Request) -> Response:
    form = await request.form()
    username = str(form.get("username", "")).strip()
    password = str(form.get("password", ""))
    user = authenticate_user(username, password)

    if user is None:
        return templates.TemplateResponse(
            request,
            "login.html",
            _template_context(request, "login", error="账号或密码不正确。"),
            status_code=400,
        )

    request.session["user_id"] = user["id"]
    _set_flash(request, "success", "欢迎回来，登录成功。")
    return _redirect("/messages")


@app.post("/logout")
async def logout(request: Request) -> RedirectResponse:
    request.session.clear()
    return _redirect("/login")


@app.get("/messages", response_class=HTMLResponse)
async def messages_page(request: Request) -> Response:
    user = _require_user(request)
    if user is None:
        return _redirect("/login")
    manual_send_open = request.query_params.get("manual_send", "").strip() == "1"
    return templates.TemplateResponse(
        request,
        "messages.html",
        _template_context(
            request,
            "messages",
            current_user=user,
            messages=list_messages(),
            manual_send_open=manual_send_open,
        ),
    )


@app.get("/guide/aliyun-robot-config", response_class=HTMLResponse)
async def guide_aliyun_robot_config_page(request: Request) -> Response:
    user = _require_user(request)
    if user is None:
        return _redirect("/login")

    robots = [_robot_with_links(request, robot) for robot in list_robots()]
    return templates.TemplateResponse(
        request,
        "guide_aliyun_robot.html",
        _template_context(
            request,
            "guide",
            current_user=user,
            guide_page="aliyun-robot-config",
            robots=robots,
        ),
    )


@app.post("/messages/{message_id}/retry")
async def retry_message(message_id: int, request: Request) -> Response:
    if _require_user(request) is None:
        return _redirect("/login")

    message = get_message(message_id)
    if message is None:
        _set_flash(request, "error", "消息不存在。")
        return _redirect("/messages")

    robots = _resolve_target_robots(message.get("raw_payload", {}))
    forwarded, forward_status, success_count = _deliver_message_to_robots(message["content"], robots)
    update_message_delivery_result(
        message_id=message_id,
        telegram_forwarded=forwarded,
        telegram_status=forward_status,
        forwarded_robot_count=success_count,
    )

    if forwarded:
        _set_flash(request, "success", "消息已重新发送成功。")
    else:
        _set_flash(request, "error", "重新发送已执行，但仍有失败，请查看失败日志。")

    return _redirect("/messages")


@app.post("/messages/manual-send")
async def manual_send_message(request: Request) -> Response:
    if _require_user(request) is None:
        return _redirect("/login")

    form = await request.form()
    content = str(form.get("content", "")).strip()
    if not content:
        _set_flash(request, "error", "\u8bf7\u8f93\u5165\u8981\u53d1\u9001\u7684\u6d88\u606f\u5185\u5bb9\u3002")
        return _redirect("/messages?manual_send=1")

    robots = list_robots()
    forwarded, forward_status, success_count = _deliver_message_to_robots(content, robots)
    add_message(
        capture_id=None,
        source_ip="manual",
        msgtype="manual",
        content=content,
        verification_code="",
        raw_payload={"manual": True, "path": "/messages/manual-send"},
        telegram_forwarded=forwarded,
        telegram_status=forward_status,
        forwarded_robot_count=success_count,
        received_at=datetime.now(timezone.utc).isoformat(),
    )

    if forwarded:
        _set_flash(request, "success", "\u624b\u52a8\u6d88\u606f\u5df2\u53d1\u9001\u6210\u529f\u3002")
    else:
        _set_flash(request, "error", "\u624b\u52a8\u6d88\u606f\u5df2\u6267\u884c\uff0c\u4f46\u4ecd\u6709\u5931\u8d25\uff0c\u8bf7\u67e5\u770b\u5931\u8d25\u65e5\u5fd7\u3002")

    return _redirect("/messages")


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request) -> Response:
    user = _require_user(request)
    if user is None:
        return _redirect("/login")
    edit_robot_id_raw = request.query_params.get("edit_robot", "").strip()
    edit_robot_data = None
    if edit_robot_id_raw.isdigit():
        edit_robot_data = get_robot(int(edit_robot_id_raw))
        if edit_robot_data is not None:
            edit_robot_data = _robot_with_links(request, edit_robot_data)

    robots = [_robot_with_links(request, robot) for robot in list_robots()]
    return templates.TemplateResponse(
        request,
        "settings.html",
        _template_context(
            request,
            "settings",
            current_user=user,
            robots=robots,
            edit_robot=edit_robot_data,
        ),
    )


@app.post("/settings/robots")
async def settings_add_robot(request: Request) -> Response:
    if _require_user(request) is None:
        return _redirect("/login")

    form = await request.form()
    bot_token = str(form.get("bot_token", "")).strip()
    chat_ids_text = str(form.get("chat_ids_text", ""))
    if not bot_token:
        _set_flash(request, "error", "请输入 Bot Token。")
        return _redirect("/settings")

    add_robot(bot_token, chat_ids_text)
    _set_flash(request, "success", "机器人已添加，现在会按行显示在列表里。")
    return _redirect("/settings")


@app.post("/settings/robots/{robot_id}")
async def settings_update_robot(robot_id: int, request: Request) -> Response:
    if _require_user(request) is None:
        return _redirect("/login")

    form = await request.form()
    bot_token = str(form.get("bot_token", "")).strip()
    chat_ids_text = str(form.get("chat_ids_text", ""))
    robot = get_robot(robot_id)
    if robot is None:
        _set_flash(request, "error", "机器人不存在。")
        return _redirect("/settings")

    if not bot_token:
        bot_token = robot["bot_token"]

    update_robot(robot_id, bot_token, chat_ids_text)
    _set_flash(request, "success", "机器人信息已更新。")
    return _redirect("/settings")


@app.post("/settings/robots/{robot_id}/delete")
async def settings_delete_robot(robot_id: int, request: Request) -> Response:
    if _require_user(request) is None:
        return _redirect("/login")

    robot = get_robot(robot_id)
    if robot is None:
        _set_flash(request, "error", "\u673a\u5668\u4eba\u4e0d\u5b58\u5728\u3002")
        return _redirect("/settings")

    delete_robot(robot_id)
    _set_flash(request, "success", "\u673a\u5668\u4eba\u5df2\u5220\u9664\u3002")
    return _redirect("/settings")


@app.get("/profile", response_class=HTMLResponse)
async def profile_page(request: Request) -> Response:
    user = _require_user(request)
    if user is None:
        return _redirect("/login")
    return templates.TemplateResponse(
        request,
        "profile.html",
        _template_context(request, "profile", current_user=user),
    )


@app.post("/profile/password")
async def profile_password_submit(request: Request) -> Response:
    user = _require_user(request)
    if user is None:
        return _redirect("/login")
    form = await request.form()
    current_password = str(form.get("current_password", ""))
    new_password = str(form.get("new_password", ""))
    confirm_password = str(form.get("confirm_password", ""))

    if authenticate_user(user["username"], current_password) is None:
        return templates.TemplateResponse(
            request,
            "profile.html",
            _template_context(request, "profile", current_user=user, error="当前密码不正确。"),
            status_code=400,
        )

    if len(new_password) < 6:
        return templates.TemplateResponse(
            request,
            "profile.html",
            _template_context(request, "profile", current_user=user, error="新密码至少需要 6 位。"),
            status_code=400,
        )

    if new_password != confirm_password:
        return templates.TemplateResponse(
            request,
            "profile.html",
            _template_context(request, "profile", current_user=user, error="两次输入的新密码不一致。"),
            status_code=400,
        )

    update_user_password(user["id"], new_password)
    _set_flash(request, "success", "密码修改成功。")
    return _redirect("/profile")


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.api_route("/webhook/aliyun", methods=_WEBHOOK_METHODS)
@app.api_route("/webhook/aliyun/{rest_of_path:path}", methods=_WEBHOOK_METHODS)
async def receive_aliyun_webhook(request: Request, rest_of_path: str = "") -> JSONResponse:
    return await _handle_webhook(request, robots=list_robots())


@app.api_route("/w/{webhook_slug}", methods=_WEBHOOK_METHODS)
@app.api_route("/w/{webhook_slug}/{rest_of_path:path}", methods=_WEBHOOK_METHODS)
async def receive_short_webhook(
    request: Request,
    webhook_slug: str,
    rest_of_path: str = "",
) -> JSONResponse:
    robot = get_robot_by_slug(webhook_slug)
    if robot is None:
        raise HTTPException(status_code=404, detail="Webhook route not found")

    return await _handle_webhook(request, robots=[robot])


async def _handle_webhook(request: Request, robots: list[dict[str, Any]]) -> JSONResponse:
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

    message_text, msgtype = extract_message_text(body_json, body_text)
    verification_code = extract_verification_code(message_text) or capture.get("verification_code", "")
    forwarded, forward_status, success_count = _deliver_message_to_robots(message_text, robots)

    add_message(
        capture_id=capture["id"],
        source_ip=request.client.host if request.client else "",
        msgtype=msgtype,
        content=message_text,
        verification_code=verification_code,
        raw_payload=capture,
        telegram_forwarded=forwarded,
        telegram_status=forward_status,
        forwarded_robot_count=success_count,
        received_at=capture["received_at"],
    )

    return JSONResponse(
        {
            "ok": True,
            "capture_id": capture["id"],
            "message": "Webhook received",
            "verification_code": verification_code,
            "telegram_forwarded": forwarded,
            "telegram_status": forward_status,
            "possible_verification_codes": capture["possible_verification_codes"],
        }
    )


def _resolve_target_robots(raw_payload: dict[str, Any]) -> list[dict[str, Any]]:
    path = str(raw_payload.get("path") or "")
    if path.startswith("/w/"):
        slug = path[len("/w/") :].split("/", 1)[0]
        robot = get_robot_by_slug(slug)
        return [robot] if robot is not None else []
    return list_robots()


def _deliver_message_to_robots(message_text: str, robots: list[dict[str, Any]]) -> tuple[bool, str, int]:
    success_count = 0
    total_count = sum(len(robot["chat_ids"]) for robot in robots)
    status_parts: list[str] = []

    if not message_text.strip():
        return False, "Skipped empty payload", 0

    if total_count == 0:
        return False, "No robot chat targets configured", 0

    for robot in robots:
        if not robot["chat_ids"]:
            status_parts.append(f'{robot["masked_bot_token"]}: no group ids')
            continue
        for chat_id in robot["chat_ids"]:
            success, status = send_telegram_message(
                bot_token=robot["bot_token"],
                chat_id=chat_id,
                text=message_text,
            )
            if success:
                success_count += 1
            status_parts.append(f'{robot["masked_bot_token"]} -> {chat_id}: {status}')

    forwarded = success_count == total_count and total_count > 0
    forward_status = f"{success_count}/{total_count} succeeded"
    if status_parts:
        forward_status = f'{forward_status}; ' + " | ".join(status_parts)
    return forwarded, forward_status, success_count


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
