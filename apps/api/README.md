# Verificator API

FastAPI backend for Verificator's analysis and staged repair workflows.

## Responsibilities

- Accept one-shot analysis requests.
- Manage asynchronous repair sessions.
- Run deterministic compile and simulation steps.
- Invoke semantic agents through an OpenAI-compatible provider.
- Persist run/session state and return structured findings, evidence, and repair proposals.

## Setup

```powershell
pip install -e .[dev]
Copy-Item .env.example .env
```

Fill in provider credentials in `.env`.

## Run

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 12378
```

## Test

```powershell
python -m pytest -q
```

## Main Routes

- `GET /health`
- `GET /api/semantic-health`
- `POST /api/analysis`
- `GET /api/runs`
- `POST /api/repair-sessions`
- `GET /api/repair-sessions/{session_id}`
- `POST /api/repair-sessions/{session_id}/approve-and-continue`
- `POST /api/repair-sessions/{session_id}/manual-edit-and-continue`
- `POST /api/repair-sessions/{session_id}/reject`
- `POST /api/repair-sessions/{session_id}/cancel`
- `DELETE /api/repair-sessions/{session_id}`

## More Documentation

- `../../README.md`
- `../../docs/architecture.md`
- `../../docs/user-guide.md`
