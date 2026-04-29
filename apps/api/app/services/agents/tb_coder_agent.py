from __future__ import annotations

import re
import json
from typing import Any

from app.core.protocol_registry import PROTOCOL_REGISTRY
from app.domain.agent_contracts import DesignIntentSpec, TestbenchDraft
from app.domain.enums import AgentExecutionStatus, AgentRole
from app.domain.models import AgentContract
from app.services.llm_client import LLMClient


_TB_CODER_PROMPT = """
You are an expert RTL verification engineer. Generate a SPEC-FIRST, self-checking Verilog testbench.
Prefer correctness and stability over aggressiveness. Do NOT over-test beyond stated requirements.

DUT Module: {module_name}
Ports: {ports_json}
Design Intent & Requirements: {design_intent_text}

Requirements:
1. Use `timescale 1ns/1ps`.
2. Generate a clock (if applicable) and a reset sequence.
3. Instantiate the DUT as `dut`. Use explicit port connections: `.port_name(signal_name)`.
4. Use `logic` for all signals. All declarations MUST be at the very beginning of the `module` or `initial` block.
5. Icarus Verilog Compatibility: DO NOT use `break` or `continue`.
6. Implement `task tb_fail(input string msg)` that displays "TB_FAIL: <msg>", then "TB_DONE", and calls `$finish`.
7. STIMULUS POLICY:
   - Focus on nominal and explicitly required behavior only.
   - DO NOT use `force`/`release`, drive DUT outputs directly, or overwrite DUT internal state from the TB.
   - Do NOT add illegal-value, recovery, or robustness tests unless the spec/contracts explicitly require them.
   - Keep stimulus bounded and minimal.
8. CHECKER POLICY:
   - Add 1-3 core functional checkers maximum.
   - Do not fail on assumptions not grounded in the provided requirements.
   - Keep reset checks and post-reset functional progression as separate checks.
   - Do NOT assume that the first functional sample after reset release must still equal the reset value unless the spec explicitly requires a post-reset hold cycle.
   - If timing is ambiguous, delay the first functional checker or print `TB_FUNC_CHECK_SKIPPED` instead of inventing a strict failure.
   - For ordinary counters and sequential DUTs, if reset is released before a clock edge, the first checked `posedge clk` should usually compare against the first post-reset functional result, not the reset-held value.
   - If you use an `expected_count` or similar expected-state variable, align index 0 / first loop iteration with the first intended functional observation after reset release.
   - Do NOT write a checker or comment like "after reset release, expect the counter to be 0 and increment on the next posedge" unless the spec explicitly requires that extra hold cycle.
   - Prefer writing reset validation first, then a separate post-reset progression loop whose first expected value matches the DUT's first intended functional transition.
9. Print "TB_START_ATTEMPT_{attempt}" at start.
10. Marker integrity:
   - Print "TB_FUNC_CHECK_PASS" only when at least one semantic/spec checker actually executed.
   - If no semantic/spec checker can be executed, print "TB_FUNC_CHECK_SKIPPED" before final markers.
11. PASS POLICY:
   - If implemented checks pass and no unexpected X/Z/explicit failure is observed, print "TB_PASS", "TB_DONE", and `$finish`.
12. Use `$dumpfile("wave.vcd")` and `$dumpvars(0, tb)`.
13. Ensure the testbench module name is `tb`.

Output ONLY the raw Verilog code for the testbench module `tb`.
""".strip()


def _format_design_intent_for_tb(
    design_intent: DesignIntentSpec | None,
    checker_hints: list[str] | None,
) -> str:
    if not design_intent:
        intent_text = "No specific intent provided."
        if checker_hints:
            intent_text += "\nAdditional Validation Hints: " + "; ".join(checker_hints[:3])
        return intent_text

    intent_text = "Spec: " + (design_intent.inferred_spec or "No specific intent provided.")
    if checker_hints:
        intent_text += "\nHints: " + "; ".join(checker_hints[:3])

    contracts = design_intent.behavior_contracts or []
    if contracts:
        core_contracts = contracts[:3]
        intent_text += "\nCore contracts:"
        for index, contract in enumerate(core_contracts, start=1):
            kind = str(contract.get("kind") or "unknown")
            signal = str(contract.get("signal") or contract.get("trigger_signal") or contract.get("guard_signal") or "").strip()
            expectation = str(contract.get("expectation") or "").strip()
            from_state = str(contract.get("from_state") or "").strip()
            to_state = str(contract.get("to_state") or "").strip()
            details: list[str] = [kind]
            if signal:
                details.append(f"signal={signal}")
            if expectation:
                details.append(f"expect={expectation}")
            if from_state or to_state:
                details.append(f"path={from_state or '?'}->{to_state or '?'}")
            intent_text += f"\n  {index}. " + ", ".join(details)
        if len(contracts) > len(core_contracts):
            intent_text += f"\n  note: {len(contracts) - len(core_contracts)} additional contracts omitted for TB simplicity."
    return intent_text


def _normalize_testbench_source(raw_code: str) -> str:
    text = (raw_code or "").strip().lstrip("\ufeff")
    if not text:
        return text

    lines = text.splitlines()
    cleaned_lines: list[str] = []
    for line in lines:
        token = line.strip().lower()
        if not cleaned_lines and token in {"verilog", "systemverilog", "sv"}:
            continue
        cleaned_lines.append(line.rstrip())
    text = "\n".join(cleaned_lines).strip()

    module_tb_match = re.search(r"(?is)(?:`?timescale[^\n]*\n)?\s*module\s+tb\b[\s\S]*?endmodule", text)
    if module_tb_match:
        text = module_tb_match.group(0).strip()
    else:
        any_module_match = re.search(r"(?is)(?:`?timescale[^\n]*\n)?\s*module\b[\s\S]*?endmodule", text)
        if any_module_match:
            text = any_module_match.group(0).strip()

    normalized_lines = text.splitlines()
    non_empty_indices = [idx for idx, line in enumerate(normalized_lines) if line.strip()]
    if not non_empty_indices:
        return text

    first_idx = non_empty_indices[0]
    first_line = normalized_lines[first_idx].strip()
    if first_line.lower().startswith("timescale "):
        normalized_lines[first_idx] = normalized_lines[first_idx].replace("timescale", "`timescale", 1)
    elif not any(line.strip().lower().startswith("`timescale") for line in normalized_lines):
        if first_line.lower().startswith("module "):
            normalized_lines.insert(first_idx, "`timescale 1ns/1ps")

    text = "\n".join(normalized_lines).strip()
    return text + ("\n" if text and not text.endswith("\n") else "")


def _extract_verilog_from_response(response: str) -> str:
    text = (response or "").strip()
    if not text:
        return ""

    fence_matches = re.findall(r"```(?:verilog|systemverilog|sv|v)?\s*([\s\S]*?)\s*```", text, flags=re.IGNORECASE)
    if fence_matches:
        candidate = max((chunk.strip() for chunk in fence_matches), key=len, default="")
    else:
        candidate = text
    return _normalize_testbench_source(candidate)


def build_minimal_testbench(
    module_name: str,
    ports: list[dict[str, str]],
    attempt: int = 1,
    design_intent: DesignIntentSpec | None = None,
    source_code: str | None = None,
    llm_client: LLMClient | None = None,
    checker_hints: list[str] | None = None,
) -> tuple[TestbenchDraft, AgentContract]:
    if llm_client is None or not llm_client.enabled:
        return _failed_draft("LLM client unavailable for TB generation")

    ports_json = json.dumps(ports, indent=2)
    intent_text = _format_design_intent_for_tb(design_intent, checker_hints)

    prompt = _TB_CODER_PROMPT.format(
        module_name=module_name,
        ports_json=ports_json,
        design_intent_text=intent_text,
        attempt=attempt
    )

    try:
        response = llm_client.generate_completion(
            prompt=prompt,
            system_prompt="You are a Verilog verification expert. Output Verilog code ONLY. Do not use markdown blocks.",
            model_policy="tb_coder_agent"
        )
        verilog_code = _extract_verilog_from_response(response)
        if not verilog_code:
            return _failed_draft("Empty/invalid TB response from LLM")

        contract = AgentContract(
            role=AgentRole.TB_CODER,
            run_id="",
            input_refs=["ports", "design_intent"],
            output_ref="tb_coder/draft",
            output_summary=f"Generated LLM-driven testbench (attempt {attempt}).",
            confidence=0.85,
            status=AgentExecutionStatus.SUCCESS
        )
        
        draft = TestbenchDraft(
            testbench_source=verilog_code,
            expected_probes=[p["name"] for p in ports if p["direction"] == "output"],
            assumptions=["LLM-generated based on design intent and port signatures"]
        )
        return draft, contract

    except Exception as e:
        return _failed_draft(str(e))


def _failed_draft(reason: str) -> tuple[TestbenchDraft, AgentContract]:
    contract = AgentContract(
        role=AgentRole.TB_CODER,
        run_id="",
        output_summary="TB generation failed.",
        confidence=0.0,
        status=AgentExecutionStatus.UNAVAILABLE,
        failure_reason=reason
    )
    draft = TestbenchDraft(
        testbench_source="// TB generation failed.\n",
        expected_probes=[]
    )
    return draft, contract
