# Architecture

Verificator is split into a FastAPI backend and a React frontend. The backend owns analysis, simulation, agent orchestration, repair-session state, and persistence. The frontend presents a workbench for RTL editing, testbench review, evidence inspection, patch review, and run history.

The system is intentionally evidence-first. LLM agents are used for semantic interpretation and repair proposals, while compile/simulation execution stays deterministic and inspectable.

## Runtime Boundaries

```text
Browser
  |
  v
React workbench
  |
  v
FastAPI routes
  |
  +--> deterministic static checks
  +--> iverilog / vvp execution
  +--> structured LLM agents
  +--> run/session stores
```

The backend accepts source code, optional design notes, optional top-module selection, include directories, and extra source files. It writes temporary execution inputs under the configured workspace root, then returns structured results to the frontend.

## Backend Components

### API Routes

The public backend surface is implemented under `apps/api/app/api/routes/`.

- `/api/analysis` runs a one-shot analysis and returns an `AnalysisResult`.
- `/api/analysis/submit` starts an asynchronous analysis task.
- `/api/tasks/{task_id}` returns task progress.
- `/api/runs` exposes persisted analysis history.
- `/api/repair-sessions` creates and lists staged repair sessions.
- `/api/repair-sessions/{session_id}` returns session state.
- Repair-session action routes approve, reject, cancel, delete, or continue from manual edits.

### Runtime Orchestration

`AnalysisRuntime` coordinates one-shot analysis. `RepairRuntime` coordinates staged repair sessions. Both use the same core ideas:

1. Validate and normalize the request.
2. Run deterministic checks that do not require an LLM.
3. Invoke semantic agents only when the LLM client is available.
4. Compile and simulate generated or edited artifacts.
5. Review evidence before routing to repair.
6. Persist state for later inspection.

In test environments, `LLMClient` is disabled by default unless `VERIFICATOR_LLM_ALLOW_IN_TESTS=1` is set. This keeps local tests deterministic and prevents accidental model calls.

### Execution Engine

The execution engine writes `dut.sv`, generated `tb.sv`, and any uploaded extra files into an isolated run directory. It then calls the selected simulator adapter.

The default open-source path targets Icarus Verilog:

- compile command: `iverilog`
- run command: `vvp`

Simulator output is captured as structured evidence. Compile and run logs are never treated as hidden side effects; they are part of the returned analysis.

### Stores

The backend stores run and repair-session metadata through lightweight local stores. Runtime artifacts are placed under `.runs/` by default, and the run database defaults to `.runs/runs.db`. These paths are local runtime state and must not be committed.

## Agent Pipeline

```text
Coordinator
  |
  v
Static Analysis
  |
  v
Analyst
  |
  v
TB Coder
  |
  v
Compile + Simulate
  |
  v
Simulation Reviewer
  |
  v
Judge
  |
  v
Fix
  |
  v
Critic
```

### Coordinator

Creates the run context and records the deterministic boundary: files, simulator choice, request options, and initial timeline.

### Static Analysis

Runs local syntax and structural checks that can be performed without model calls. These findings help the Analyst and can also block or route later repair stages.

### Analyst

Produces an `AnalystReport` containing:

- `DesignIntentSpec`
- behavior hypotheses
- behavior contracts
- bug-location ranking
- bug-type ranking
- checker hints

The Analyst should not reinterpret clear user context to match buggy RTL. User-provided module notes are treated as stronger evidence than inferred behavior.

### TB Coder

Generates a self-checking Verilog/SystemVerilog testbench from the module ports and `DesignIntentSpec`. In the current architecture, TB generation requires an enabled LLM client. Without one, the TB Coder returns an explicit unavailable result instead of generating a misleading deterministic testbench.

### Simulation Reviewer

Summarizes compile/run evidence and estimates whether the generated testbench is trustworthy enough for DUT repair. Important authority signals include:

- `tb_execution_ok`
- `tb_spec_coverage_ok`
- `checker_bug_suspected`
- `dut_failure_evidence_trusted`

This component is a reviewer, not the final judge. It prepares evidence and trust signals for routing.

### Judge

Routes the analysis based on reviewer evidence and structured context. The main outcomes are:

- `TB_REPAIR`: the testbench or checker is missing, weak, broken, or suspicious.
- `FUNCTIONAL_REPAIR`: DUT failure evidence is trusted enough to propose an RTL patch.
- `INCONCLUSIVE`: evidence is insufficient or the system should not repair automatically.

### Fix

Generates a patch proposal for the selected target:

- `tb` for testbench/checker repair.
- `dut` for RTL functional repair.

The Fix agent is expected to produce a narrow patch tied to evidence, not a broad rewrite.

### Critic

Reviews patch risk and consistency with the evidence. A patch may be withheld when the Critic sees unsupported edits, unclear evidence, or risk that should require manual review.

## Repair Routing Rules

The routing rules are deliberately conservative:

- Compile blockers are handled before semantic functional repair.
- A failed or low-coverage testbench routes to TB repair.
- A suspected checker bug routes to TB repair.
- DUT repair is allowed only when TB execution and failure evidence are trusted.
- TB repair and DUT repair have separate retry budgets.
- Repeated failures with no new mechanism route to manual review.

This avoids common LLM repair failure modes: fixing the DUT when the checker is wrong, accepting a patch without evidence, or repeatedly trying the same repair strategy.

## Frontend Responsibilities

The React workbench owns interaction, not verification logic. It provides:

- DUT and generated TB editors.
- action controls for analysis and repair sessions.
- run/session status and progress.
- evidence panes.
- patch previews.
- manual edit and approval flows.
- run history.

Backend response models are the source of truth. The UI should display the backend's evidence and status rather than re-classifying failures locally.

## Configuration Model

Configuration uses `VERIFICATOR_*` environment variables. The backend loads values from:

1. `apps/api/.env`
2. repository-level `.env`
3. process environment

The example file is `apps/api/.env.example`. Real `.env` files are local secrets and must not be committed.

## Persistence and Artifacts

Generated runtime material can include:

- `dut.sv`
- `tb.sv`
- compile stdout/stderr
- run stdout/stderr
- VCD output
- agent JSON outputs
- run/session database records

These artifacts are useful for debugging but are local runtime state. Keep them under `.runs/` or another configured workspace path and exclude them from source control.

## Testing Strategy

The open-source test suite is split by reliability boundary:

- deterministic Python unit/API tests run without model calls.
- LLM-dependent smoke checks must be explicitly enabled.
- frontend component tests run through Vitest.
- frontend build validation runs through TypeScript and Vite.
- Playwright tests are optional for browser-flow changes.

This separation keeps routine validation reproducible while still allowing live semantic checks when credentials and network access are available.
