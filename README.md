# aliyun-alert-push

A lightweight admin console for Alibaba Cloud webhook alerts. It receives incoming robot messages, stores them, and can forward them to Telegram.

## What It Does

- Receives Alibaba Cloud robot webhook requests through an HTTP endpoint.
- Stores incoming messages in a local admin database.
- Automatically forwards message text to Telegram when bot settings are configured.
- Provides a web admin panel with:
  - message list
  - system settings
  - user password management
- Keeps raw webhook captures for debugging.

## Project Structure

```text
aliyun-alert-push/
  app/
    config.py
    db.py
    main.py
    security.py
    storage.py
    telegram.py
  templates/
  static/
  .env.example
  requirements.txt
```

## Quick Start

1. Create and activate a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

2. Install dependencies:

```powershell
pip install -r requirements.txt
```

3. Configure environment variables:

```powershell
Copy-Item .env.example .env
```

Then edit `.env`:

- `ALERT_TOKEN`: optional shared secret token
- `DEBUG_TOKEN`: token for reading debug endpoints
- `SESSION_SECRET`: secret used to sign admin login sessions
- `CAPTURE_DIR`: local directory for saved request payloads

If you want to keep Telegram settings ready for the next step, create:

```powershell
New-Item -ItemType Directory -Force .config
Copy-Item .config/runtime.env.example .config/runtime.env
```

Then edit `.config/runtime.env` if you want startup defaults:

- `TELEGRAM_BOT_TOKEN`: Telegram bot token
- `TELEGRAM_CHAT_ID`: target group, channel, or user chat id

After the app starts, these two values can also be changed from the admin page.

4. Run the service:

```powershell
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Docker Run

```powershell
docker build -t aliyun-webhook-probe .
docker run --rm -p 8000:8000 --env-file .env aliyun-webhook-probe
```

## API

- `GET /login`
- `GET /messages`
- `GET /settings`
- `GET /profile`
- `GET /healthz`
- `GET|POST|PUT|PATCH|DELETE|OPTIONS /webhook/aliyun`
- `GET /debug/captures`
- `GET /debug/captures/{capture_id}`

Default admin login:

- Username: `admin`
- Password: `admin888`

`/webhook/aliyun` stores the raw request. If `ALERT_TOKEN` is set, include either:

- Header: `X-Alert-Token: <token>`
- Query: `?token=<token>`

Debug endpoints require `DEBUG_TOKEN` through either:

- Header: `X-Debug-Token: <token>`
- Query: `?debug_token=<token>`

## Example Test Request

```powershell
$body = @{
  code = "123456"
  event = "verification"
  message = "Alibaba Cloud webhook verification code: 123456"
} | ConvertTo-Json

Invoke-RestMethod `
  -Method Post `
  -Uri "http://127.0.0.1:8000/webhook/aliyun?token=your-token" `
  -ContentType "application/json" `
  -Body $body
```

## View Latest Captures

```powershell
Invoke-RestMethod `
  -Method Get `
  -Uri "http://127.0.0.1:8000/debug/captures?debug_token=your-debug-token"
```

## Suggested First Deployment Flow

1. Deploy this service to a public HTTPS endpoint such as `https://your-domain/webhook/aliyun`.
2. In Alibaba Cloud, create the robot and fill in that webhook URL.
3. Click `发送验证码`.
4. Open `/debug/captures` and inspect the latest request.
5. Copy the verification code back into Alibaba Cloud.
6. After a real message arrives, inspect the saved payload and then implement the Telegram forwarding logic based on the actual structure.
