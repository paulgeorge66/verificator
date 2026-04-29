# Verificator Web

React + Vite frontend for the Verificator workbench.

## Responsibilities

- Provide RTL and generated testbench editing surfaces.
- Start one-shot analysis and staged repair sessions.
- Display findings, simulation evidence, repair mechanisms, patch previews, and run history.
- Poll the backend analysis and repair-session APIs.

## Setup

```powershell
npm install
```

## Run

```powershell
npm run dev -- --host 127.0.0.1 --port 5173
```

## Test

```powershell
npm run test -- --run
npm run build
npx playwright test
```

## More Documentation

- `../../README.md`
- `../../docs/user-guide.md`
- `../../docs/architecture.md`
