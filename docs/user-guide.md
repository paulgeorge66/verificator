# User Guide

Verificator helps inspect and repair small Verilog/SystemVerilog modules with a visible evidence trail. It is best used as an engineering assistant: it can generate checkers and patches, but you should still read the evidence and review proposed changes before trusting them.

## Who It Is For

Verificator is useful for:

- RTL engineers who want a quick syntax, behavior, or protocol sanity check.
- verification engineers who want a directed checker, simulation evidence, and a patch proposal.
- students and reviewers who want to understand why a module failed and how a repair was chosen.

It is not a replacement for a full verification environment, formal proof, or project-specific signoff flow.

## What You Can Do

### One-Shot Analysis

Use one-shot analysis when you want a quick report for a module.

Typical output includes:

- inferred design intent
- behavior hypotheses
- behavior contracts
- generated testbench
- compile and simulation evidence
- findings
- patch preview when a safe proposal exists
- verification authority and outcome labels

### Staged Repair

Use staged repair when you want the system to iterate while preserving review points.

The repair flow can:

- handle compile blockers first
- improve a weak or broken testbench
- propose a DUT patch when failure evidence is trusted
- pause for manual review
- continue after you approve, reject, or manually edit code

## Basic Setup

1. Install Python 3.11+, Node.js 18+, `iverilog`, and `vvp`.
2. Copy `apps/api/.env.example` to `apps/api/.env`.
3. Add your model-provider credentials.
4. Start the backend.
5. Start the frontend.

Backend:

```powershell
cd apps/api
pip install -e .[dev]
python -m uvicorn app.main:app --host 127.0.0.1 --port 12378
```

Frontend:

```powershell
cd apps/web
npm install
npm run dev
```

Open `http://localhost:5173`.

## Input Fields

### DUT Source

Paste the RTL you want to analyze. Small modules work best. Multi-module files are supported, but you should provide a top module when possible.

### Module Notes

Use module notes to describe intended behavior in plain language. This is especially important when names are ambiguous or when protocol behavior cannot be inferred safely from RTL alone.

Good examples:

- "This is a 4-bit counter. It clears to zero on active-low reset and increments by one on each rising clock edge."
- "The valid signal and payload must remain stable while ready is low."
- "After request rises, ack must assert within three cycles."

### Top Module

Fill this when the source contains multiple modules. Without a top module, the backend may block or return an inconclusive result because it cannot safely choose the DUT boundary.

### Timeout

Controls compile/simulation timeout for a run. Keep this small for simple modules; increase it for generated testbenches that need more cycles.

## Reading Results

### `overall_label`

High-level summary of the run:

- `PASS_CLEAN`: generated checks passed and the system considers the result clean for the current scope.
- `PASS_WITH_RISK`: no direct failure was found, but authority, coverage, or evidence quality is limited.
- failure or inconclusive labels: compile, testbench, functional, or evidence problems remain.

### `verification_authority`

How much trust to place in the current verification evidence:

- `authoritative`: the checker executed and covered relevant behavior for the current scope.
- `reduced`: some useful checks ran, but coverage or evidence is incomplete.
- `smoke_only`: only basic execution or weak checks ran; do not treat this as signoff.

### `verification_outcome`

What the system believes happened:

- `clean_verified`: evidence supports a clean result for the current scope.
- `risk_detected`: a risk or failure was detected.
- `compile_blocked`: compile failed before meaningful simulation.
- `tb_issue`: the generated testbench or checker appears to be the problem.
- `inconclusive`: evidence is not strong enough to make a reliable decision.

### Evidence

Evidence panes may include:

- compile command
- compile stdout/stderr
- run command
- run stdout/stderr
- pass/fail markers
- VCD summary
- agent handoff records

Read evidence before applying patches. A patch proposal is only as reliable as the evidence that produced it.

## Staged Repair Flow

### Compile Repair

If the RTL or generated testbench cannot compile, the system handles compile blockers first. Functional repair is not attempted until compile issues are cleared.

### TB Repair

If the generated checker is missing coverage, fails to execute, or appears suspicious, the system routes to TB repair. Low-risk TB patches may be auto-applied when that setting is enabled; otherwise you can review and apply manually.

### Functional Repair

Functional repair is used only when DUT failure evidence is trusted. The system should have a working testbench and a credible failure signal before proposing RTL changes.

### Manual Review

The system can pause when:

- no reliable repair mechanism is available
- repeated attempts do not change the failure signature
- the patch target is risky
- evidence is too weak
- semantic services are unavailable

When paused, review evidence, edit DUT or TB manually if needed, and continue from your changes.

## Common Blocked Reasons

- `top_module_ambiguity`: multiple modules exist and no safe top module was selected.
- `service_unavailable`: semantic model service is unavailable or disabled.
- `checker_gap`: checker coverage is too weak for confident repair.
- `no_reliable_repair_mechanism`: a problem exists, but the system cannot propose a reliable patch.
- `repeated_failed_mechanism`: repair attempts repeated the same failure pattern.

## Practical Tips

- Provide module notes for protocol, FIFO, FSM, bridge, adapter, or handshake modules.
- Provide the top module for multi-module source.
- Treat generated testbenches as reviewable code.
- Prefer fixing TB/checker issues before trusting DUT repair.
- Do not repeatedly click continue when the blocked reason says evidence or mechanism is missing.
- Keep `.env`, `.runs/`, logs, and run databases out of source control.

## Limitations

- LLM-generated testbenches and patches require review.
- The system is strongest on small, self-contained modules.
- It does not replace project-specific regression suites.
- Passing generated checks does not prove complete correctness.
- Live semantic behavior depends on model availability, configuration, and prompt compatibility.

Use Verificator as a structured assistant with visible evidence, not as an unattended repair authority.
