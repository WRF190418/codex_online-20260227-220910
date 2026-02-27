# Feishu Bot -> Queue -> Local Codex CLI -> Feishu Callback

This repository provides a minimal runnable implementation for:

1. Feishu bot event callback intake.
2. Whitelist-only task triggering.
3. Persistent task queue with status transitions.
4. Local `codex exec` task execution.
5. Text + image/file artifact callback to Feishu.
6. Task log archiving.
7. Single-user phone-to-PC remote design mode.

## Module Split

- `app/server.py`
  - Webhook receiver (`/feishu/events`)
  - Whitelist check
  - Project routing commands (`/projects`, `/use`, `/where`, `/reset`)
  - Task creation and enqueue
  - Query APIs (`/api/tasks/{task_id}`, `/api/tasks/{task_id}/log`)
- `app/worker.py`
  - Queue consumer loop
  - State transition driver
  - Calls executor and sends callback messages/artifacts
- `app/executor.py`
  - Runs `codex exec` non-interactively
  - Captures stdout/stderr JSONL and log file
  - Extracts final assistant message
- `app/feishu.py`
  - Tenant access token management
  - Feishu message/file/image APIs
- `app/db.py`
  - SQLite schema and CRUD
  - Task claim/finalize operations
  - Status event history
  - Chat active-project and per-project session persistence
- `app/config.py`
  - Environment config loader
- `app/models.py`
  - `TaskStatus` enum and legal transitions
- `app/utils.py`
  - Time/text helpers

## Interface Design

### 1) Feishu event ingress

- `POST /feishu/events`
  - Handles URL verification:
    - request: `{ "type": "url_verification", "challenge": "..." }`
    - response: `{ "challenge": "..." }`
  - Handles message events:
    - accepts `im.message.receive_v1`
    - only text message creates task
    - validates `sender.open_id` with `OWNER_OPEN_ID` / whitelist
    - optionally validates `chat_id` and trigger prefix
    - supports project/session commands:
      - `/projects`
      - `/use <project_key>`
      - `/where`
      - `/reset`
    - writes task into queue (`PENDING`)

### 2) Task query

- `GET /api/tasks/{task_id}`
  - returns task fields + event history

- `GET /api/tasks/{task_id}/log`
  - returns archived raw log text

- `GET /healthz`
  - service health probe

### 3) Worker -> Feishu callback

- On claim:
  - send `Task <id> is RUNNING`
- On finish:
  - send `SUCCEEDED` or `FAILED` summary text
- Artifacts:
  - image suffix (`png/jpg/jpeg/gif/bmp/webp`) -> image upload + image message
  - other files -> file upload + file message

## Directory Layout

```text
.
|-- app
|   |-- __init__.py
|   |-- config.py
|   |-- db.py
|   |-- executor.py
|   |-- feishu.py
|   |-- models.py
|   |-- server.py
|   |-- utils.py
|   `-- worker.py
|-- data
|   |-- artifacts
|   `-- logs
|-- .env.example
|-- requirements.txt
|-- scripts
|   |-- install_startup_folder.ps1
|   |-- install_startup_task.ps1
|   |-- run_server.ps1
|   |-- run_worker.ps1
|   |-- start_all.ps1
|   |-- start_supervisor.ps1
|   |-- stop_supervisor.ps1
|   |-- supervisor.ps1
|   |-- uninstall_startup_folder.ps1
|   `-- uninstall_startup_task.ps1
`-- README.md
```

## Task State Machine

- `PENDING -> RUNNING -> SUCCEEDED`
- `PENDING -> RUNNING -> FAILED`
- `PENDING -> FAILED` (reserved)

Every transition is appended into `task_events`.

## Minimal Runnable Steps

1. Install dependencies:

```bash
pip install -r requirements.txt
```

2. Configure environment variables:

```bash
cp .env.example .env
# Then set real FEISHU_APP_ID / FEISHU_APP_SECRET / OWNER_OPEN_ID (or ALLOWED_OPEN_IDS)
```

3. Export env variables (PowerShell example):

```powershell
$env:FEISHU_APP_ID="cli_xxx"
$env:FEISHU_APP_SECRET="xxx"
$env:OWNER_OPEN_ID="ou_yourself"
$env:ALLOWED_OPEN_IDS="ou_yourself"
$env:ALLOWED_CHAT_IDS=""
$env:TRIGGER_PREFIX=""
$env:FEISHU_VERIFICATION_TOKEN="token_if_configured"
$env:CODEX_APPROVAL_POLICY="never"
$env:CODEX_SANDBOX_MODE="workspace-write"
$env:PROJECT_DIRS="codex_online=D:\Win_Data\Desktop\codex_online;another=D:\work\another"
$env:DEFAULT_PROJECT_KEY="codex_online"
```

4. Start API server:

```bash
python -m app.server
```

5. Start worker in another terminal:

```bash
python -m app.worker
```

Or start both with:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1
```

Or start with supervisor (includes optional tunnel watchdog):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1 -UseSupervisor
```

6. In Feishu app event subscription:
  - callback URL: `http://<your-host>:8000/feishu/events`
  - event: `im.message.receive_v1`
  - enable bot message send permissions and file/image send permissions.
  - required message scope (at least one): `im:message:send` or `im:message` or `im:message:send_as_bot`.

7. Trigger:
  - whitelist user sends text to bot chat.
  - server responds with `task_id` and `PENDING`.
  - worker runs local `codex exec`.
  - result + artifacts are pushed back to chat.

## Single-User Remote Design (Phone -> PC)

Recommended for your target flow:

- Set `OWNER_OPEN_ID=ou_yourself` to allow only your Feishu account.
- Optionally set `ALLOWED_CHAT_IDS` to lock one specific chat.
- Optionally set `TRIGGER_PREFIX` (example: `/codex `) to avoid accidental trigger.

Runtime behavior:

- Phone sends a message in Feishu.
- `/projects` lists available project keys.
- `/use <project_key>` switches active project.
- `/where` shows active project path and session id.
- `/reset` clears current project session.
- PC server receives webhook event.
- Worker dispatches text to local `codex exec`.
- Each chat keeps an active project key.
- Each chat+project pair keeps a resumable `session_id`.
- Final text response and generated image/file artifacts are sent back to Feishu.

Feishu must be able to access your callback URL (`/feishu/events`).
If your PC is not publicly reachable, use a tunnel/public reverse proxy.

## Auto-Start + Tunnel Watchdog

1. Configure `.env` for watchdog:

```env
TUNNEL_ENABLED=true
TUNNEL_COMMAND=cloudflared tunnel --url http://127.0.0.1:8000
SUPERVISOR_CHECK_INTERVAL_SECONDS=5
```

Example with ngrok:

```env
TUNNEL_ENABLED=true
TUNNEL_COMMAND=ngrok http 8000
```

2. Start supervisor manually:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_supervisor.ps1
```

3. Install Windows logon auto-start task:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_startup_task.ps1
```

If scheduled task permission is blocked, install Startup-folder auto-launcher:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_startup_folder.ps1
```

Install true boot startup (`ONSTART`, usually requires admin):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_startup_task.ps1 -AtStartup
```

4. Remove auto-start task when needed:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\uninstall_startup_task.ps1
```

Remove Startup-folder auto-launcher:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\uninstall_startup_folder.ps1
```

5. Stop running supervisor:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\stop_supervisor.ps1
```

Watchdog behavior:

- Keeps `app.server`, `app.worker`, and optional tunnel process alive.
- If a process exits, it is restarted automatically.
- Logs are written to `data/logs/supervisor/*.log`.

## Data and Logs

- SQLite DB: `data/tasks.db`
- Per-task logs: `data/logs/<task_id>.log`
- Per-task artifacts: `data/artifacts/<task_id>/`

## Notes

- This is a minimal baseline focused on correctness and operability.
- If Codex still reports read-only filesystem, set stronger flags in `CODEX_EXTRA_ARGS`, for example:
  - `CODEX_EXTRA_ARGS=--dangerously-bypass-approvals-and-sandbox`
  - Use this only in an externally sandboxed environment.
- For production, add:
  - request signature verification (`X-Lark-Signature`)
  - retry/idempotency policy for callback sends
  - multi-worker lock strategy and backpressure
  - metrics and alerting
