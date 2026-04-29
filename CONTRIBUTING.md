# Contributing

Thanks for taking a look at Verificator.

## Local Setup

1. Install Python 3.11+, Node.js 18+, `iverilog`, and `vvp`.
2. Copy `apps/api/.env.example` to `apps/api/.env`.
3. Install backend dependencies with `pip install -e .[dev]` from `apps/api`.
4. Install frontend dependencies with `npm install` from `apps/web`.

## Checks

Run the most relevant checks before opening a pull request:

```powershell
cd apps/api
python -m pytest -q

cd ../web
npm run test -- --run
npm run build
```

Use `npx playwright test` for browser-flow changes.

## Pull Requests

- Keep changes focused and explain the behavior impact.
- Add or update tests when behavior changes.
- Do not commit `.env`, `.runs`, logs, local databases, build output, or dependency folders.
- Include screenshots for UI changes when useful.
