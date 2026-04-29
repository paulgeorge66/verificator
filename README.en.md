# Verificator

Default language: [中文](README.md) | English

Verificator is a local workbench for Verilog/SystemVerilog semantic analysis and staged repair. It combines deterministic compile/simulation, structured LLM agents, simulation evidence review, patch generation, and human approval into a replayable workflow. The goal is to make RTL repair evidence-driven and interruptible instead of accepting model output blindly.

## Capabilities

- **Semantic analysis**: infer design intent, behavior hypotheses, and behavior contracts from RTL, ports, optional user notes, and deterministic static findings.
- **Testbench drafting**: generate a self-checking testbench through an LLM and execute it with `iverilog` / `vvp`.
- **Evidence review**: collect compile logs, run logs, pass/fail markers, VCD summaries, and checker-authority signals.
- **Staged repair**: handle compile blockers first, then route between TB/checker repair and DUT functional repair.
- **Human gates**: low-risk TB patches can be auto-applied; high-risk TB patches and DUT patches require review.
- **Run history**: persist analysis and repair-session state so evidence, patches, and decisions remain inspectable.

## Good Fits

- Quick RTL syntax, behavior, and protocol-risk checks.
- Directed checker generation for small modules.
- Iterative debugging when either DUT logic or the generated testbench may be wrong.
- Learning and reviewing why a module failed, how the system classified the failure, and why a patch was proposed or withheld.

## Repository Layout

- `apps/api/`: FastAPI backend, agents, runtime orchestration, simulator adapters, storage, and API tests.
- `apps/web/`: React + Vite frontend workbench.
- `docs/architecture.md`: architecture documentation.
- `docs/user-guide.md`: user guide.
- `testset/`: sample RTL and design-intent data used by local tests.

## Requirements

- Python 3.11+
- Node.js 18+
- `iverilog` and `vvp` on `PATH`
- An API key for an OpenAI-compatible model provider, such as OpenAI or OpenRouter

## Configuration

Copy the example environment file:

```powershell
Copy-Item apps/api/.env.example apps/api/.env
```

Then fill in your provider settings in `apps/api/.env`. The backend reads `VERIFICATOR_*` values from `apps/api/.env`, a repository-level `.env`, or the process environment. Never commit a real `.env`, API key, run database, or `.runs/` directory.

Common settings:

- `VERIFICATOR_LLM_PROVIDER`
- `VERIFICATOR_OPENAI_API_KEY`
- `VERIFICATOR_OPENROUTER_API_KEY`
- `VERIFICATOR_WORKSPACE_ROOT`
- `VERIFICATOR_RUN_DB_PATH`

## Quick Start

Start the backend:

```powershell
cd apps/api
pip install -e .[dev]
python -m uvicorn app.main:app --host 127.0.0.1 --port 12378
```

Start the frontend:

```powershell
cd apps/web
npm install
npm run dev
```

Default local URLs:

- Frontend: `http://localhost:5173`
- Backend: `http://127.0.0.1:12378`

## Workflow

```text
RTL + optional design notes
        |
        v
Analyst: infer design intent, hypotheses, and contracts
        |
        v
TB Coder: generate a self-checking testbench
        |
        v
Compile + Simulate: run deterministic execution
        |
        v
Simulation Reviewer: summarize evidence and TB authority
        |
        v
Judge: route to TB_REPAIR / FUNCTIONAL_REPAIR / INCONCLUSIVE
        |
        v
Fix: propose a TB or DUT patch
        |
        v
Critic: review risk and evidence consistency
```

## Validation

Backend:

```powershell
cd apps/api
python -m pytest -q
```

Frontend:

```powershell
cd apps/web
npm run test -- --run
npm run build
```

Optional browser e2e:

```powershell
cd apps/web
npx playwright test
```

## Documentation

- [Architecture](docs/architecture.md)
- [User Guide](docs/user-guide.md)

## Security

Do not commit real `.env` files, API keys, OpenRouter keys, run databases, logs, `.runs/`, `node_modules/`, or build artifacts. Report sensitive issues privately when possible; use issues and pull requests for ordinary bugs and improvements.

## License

MIT. See [LICENSE](LICENSE).
