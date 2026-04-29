from __future__ import annotations

import difflib
import re
from collections import OrderedDict

from app.core.protocol_registry import get_principles, get_protocol
from app.domain.agent_contracts import (
    BugLocationRanking,
    BugTypeRanking,
    DesignIntentSpec,
    FixProposal,
    RepairMechanismReport,
    SimulationEvidence,
)
from app.domain.enums import AgentExecutionStatus, AgentRole, RepairTarget, Verdict
from app.domain.models import AgentContract, Finding, PatchPreview
from app.services.agents.repair_mechanism_service import build_repair_mechanism
from app.services.llm_client import LLMClient


_REPAIR_EXAMPLES = """
...
  - add a safe default branch for uncovered FSM states when static findings indicate missing default coverage
""".strip()


def _contract_repair_guidance(
    design_intent: DesignIntentSpec,
    simulation_evidence: SimulationEvidence,
) -> list[str]:
    guidance: list[str] = []
    seen_kinds: set[str] = set()

    failure_by_kind: "OrderedDict[str, list[str]]" = OrderedDict()
    for failure in simulation_evidence.failures:
        kind = failure.contract_kind or failure.kind
        if not kind:
            continue
        failure_by_kind.setdefault(kind, [])
        if failure.message:
            failure_by_kind[kind].append(failure.message)

    contracts = design_intent.behavior_contracts or []
    for contract in contracts:
        kind = str(contract.get("kind") or "")
        if not kind or kind in seen_kinds:
            continue
        seen_kinds.add(kind)
        
        principles = get_principles(kind)
        for principle in principles:
            guidance.append(f"Repair principle: {principle}")
        if kind == "ready_valid_hold":
            valid_signal = str(contract.get("signal") or "").strip() or "valid"
            ready_signal = str(contract.get("guard_signal") or "").strip() or "ready"
            guidance.append(
                f"preserve {valid_signal} asserted and keep payload/data stable while guard {ready_signal} is low until handshake completes"
            )

    for kind, messages in failure_by_kind.items():
        if not messages:
            continue
        guidance.append(f"Observed failing evidence for {kind}: " + " | ".join(messages[:2]))

    for failure in simulation_evidence.failures:
        if failure.contract_kind == "ready_valid_hold":
            signal = (failure.contract_signal or failure.signal or "").strip()
            if not signal:
                continue
            if signal.lower() in {"data", "payload", "awaddr"} or any(
                signal == str(contract.get("source_signal") or "").strip()
                for contract in contracts
                if contract.get("kind") == "ready_valid_hold"
            ):
                guidance.append(
                    "Current remaining failure is payload stability. Keep the visible payload unchanged on both stall cycles and the handshake-release cycle; only expose the next payload from separate staged state."
                )
            else:
                guidance.append(
                    "Current remaining failure is control/valid stability. Keep the valid/control signal asserted until the stalled beat is actually accepted."
                )
                guidance.append(
                    "Prefer a simple inflight/pending flag or equivalent state so valid does not drop during stall or on the handshake-release cycle."
                )
                guidance.append(
                    "A safe default repair is: hold valid/control through stall, then after the accepted handshake deassert or re-arm on a later idle branch instead of launching the next beat from the same visible control branch."
                )
        elif failure.contract_kind == "stability_window":
            guidance.append(
                "Current remaining failure is a stability-window violation. Prefer the smallest repair: hold the visible signal unchanged for the whole guarded window instead of adding staged increments or synthetic phases."
            )

    return guidance


def _repair_history_lines(repair_history: list[str] | None) -> list[str]:
    if not repair_history:
        return []
    lines = ["Previous unsuccessful repair attempts:"]
    lines.extend(f"- {item}" for item in repair_history if item)
    return lines


def _repair_history_guidance(repair_history: list[str] | None) -> list[str]:
    if not repair_history:
        return []
    guidance: list[str] = []
    strategy_tags: list[str] = []
    same_signature_seen = False
    for item in repair_history:
        lowered = item.lower()
        if "same failure signature persisted" in lowered or "outcome=same failure signature persisted" in lowered:
            same_signature_seen = True
        match = re.search(r"strategy tags:\s*([^.]+)", item, flags=re.IGNORECASE)
        if match:
            for tag in match.group(1).split(","):
                cleaned = tag.strip()
                if cleaned and cleaned not in strategy_tags:
                    strategy_tags.append(cleaned)
    if same_signature_seen:
        guidance.append(
            "At least one previous repair attempt preserved the same failure signature after apply. Treat that mechanism as disproven unless a different surrounding change materially alters it."
        )
    if strategy_tags:
        guidance.append(
            "Previously failed strategy tags: "
            + ", ".join(strategy_tags[:4])
            + ". Do not reuse a previously failed repair mechanism unless you also change the surrounding control structure enough to invalidate the prior failure."
        )
    return guidance


def _normalize_tb_source_for_safety(source: str) -> str:
    text = (source or "").strip().lstrip("\ufeff")
    if not text:
        return text
    lines = text.splitlines()
    non_empty_indices = [idx for idx, line in enumerate(lines) if line.strip()]
    if not non_empty_indices:
        return text
    first_idx = non_empty_indices[0]
    first_line = lines[first_idx].strip()
    if first_line.lower().startswith("timescale "):
        lines[first_idx] = lines[first_idx].replace("timescale", "`timescale", 1)
    elif not any(line.strip().lower().startswith("`timescale") for line in lines):
        if first_line.lower().startswith("module "):
            lines.insert(first_idx, "`timescale 1ns/1ps")
    normalized = "\n".join(lines).strip()
    return normalized + ("\n" if normalized and not normalized.endswith("\n") else "")


def _semantic_normalize_source(text: str) -> str:
    normalized_lines: list[str] = []
    for raw_line in text.splitlines():
        # Collapse formatting-only variation (spaces/tabs and blank lines).
        compact = re.sub(r"[ \t]+", " ", raw_line).strip()
        if compact:
            normalized_lines.append(compact)
    return "\n".join(normalized_lines)


def _is_whitespace_only_patch(original: str, patched: str) -> bool:
    if original == patched:
        return False
    return _semantic_normalize_source(original) == _semantic_normalize_source(patched)


def _finding_repair_guidance(
    *,
    findings_text: str,
    design_intent: DesignIntentSpec,
) -> list[str]:
    lowered = findings_text.lower()
    guidance: list[str] = []
    contract_kinds = {str(contract.get("kind") or "") for contract in design_intent.behavior_contracts or []}

    if "blocking assignment" in lowered or "blocking_vs_nonblocking" in lowered or "static-blocking-seq" in lowered:
        guidance.append("Use non-blocking assignments in edge-triggered sequential logic unless there is a proven combinational reason not to.")
    if "case statement without default" in lowered or "static-case-default" in lowered or "fsm_transition" in contract_kinds:
        guidance.append("Cover unspecified FSM states safely with a default or equivalent safe-state behavior without breaking the intended transition path.")
    if "counter_increment" in contract_kinds:
        guidance.append(
            "If you change a counter step size or increment condition, also re-evaluate transition thresholds or terminal-state conditions that depend on that counter."
        )
        guidance.append(
            "Because sequential logic uses pre-update values, compare against the last pre-increment value or restructure the update so the terminal transition still occurs on the intended count."
        )
    if "ready_valid_hold" in contract_kinds:
        guidance.append(
            "For ready/valid-style sources, keep the valid signal asserted during backpressure and only advance or replace payload when a real handshake occurs."
        )
    if "backpressure_release" in contract_kinds:
        guidance.append(
            "When backpressure is active, keep the stall/backpressure signal asserted until ready truly returns, then release it promptly on the next eligible cycle."
        )
    return guidance


def _source_pattern_guidance(source_code: str, design_intent: DesignIntentSpec) -> list[str]:
    guidance: list[str] = []
    lowered_source = source_code.lower()
    for contract in design_intent.behavior_contracts or []:
        if contract.get("kind") != "ready_valid_hold":
            continue
        payload = str(contract.get("source_signal") or "").strip()
        if not payload:
            continue
        payload_lower = payload.lower()
        if f"{payload_lower} <=" in lowered_source and f"{payload_lower} + " in lowered_source:
            guidance.append(
                "For self-driven payload sources, introduce an internal next/pending register or a one-bit phase flag instead of recomputing payload directly from the visible output during stall or handshake release."
            )
            break
    return guidance


def _anti_pattern_guidance(source_code: str, design_intent: DesignIntentSpec) -> list[str]:
    guidance: list[str] = []
    contract_kinds = {str(contract.get("kind") or "") for contract in design_intent.behavior_contracts or []}
    if "ready_valid_hold" in contract_kinds:
        guidance.extend(
            [
                "Anti-pattern to avoid: do not overwrite the current visible payload on the cycle that releases backpressure.",
                "Anti-pattern to avoid: do not derive both the active beat and the next beat from the same visible output register when a stalled beat is still pending acceptance.",
                "Do not reuse the visible payload register as both the currently advertised beat and the next beat value.",
                "Anti-pattern to avoid: do not treat redundant self-assignments alone as a complete handshake repair if the failing evidence still points to dropped valid or changing payload.",
                "A localized repair may add one staging register and/or one sent/pending flag when that is the minimal way to separate the active beat from the next beat.",
            ]
        )
    if "stability_window" in contract_kinds:
        guidance.extend(
            [
                "Anti-pattern to avoid: do not add first-cycle exceptions or synthetic update phases during a stability window unless another explicit contract requires them.",
                "Anti-pattern to avoid: do not keep mutating the visible signal under the guard and try to mask it with helper registers; prefer directly holding the visible signal stable.",
            ]
        )
    if "counter_increment" in contract_kinds and "fsm_transition" in contract_kinds:
        guidance.extend(
            [
                "Anti-pattern to avoid: do not fix the counter step size without also revisiting state-transition boundaries that depend on the old count progression.",
                "Anti-pattern to avoid: do not add a default/safe-state branch that silently resets functional progress unless that behavior is actually required by the spec.",
            ]
        )
    return guidance


def _tb_sampling_guidance(simulation_evidence: SimulationEvidence) -> list[str]:
    guidance: list[str] = []
    if simulation_evidence.reset_release_sampling_ambiguity:
        guidance.append(
            "Treat this as a reset-release sampling/checker alignment problem first: add a post-reset settle window or move the first functional check after the first intended observation edge."
        )
        guidance.append(
            "Do not rewrite DUT reset behavior just to satisfy an early first-sample expectation unless the spec explicitly requires that timing."
        )
    elif simulation_evidence.temporal_ambiguity_suspected:
        guidance.append(
            "Treat this as a temporal sampling ambiguity first: align checker/sample timing with the intended observation point before changing functional expectations."
        )
    return guidance


def _reset_release_dut_anti_pattern_guidance(
    design_intent: DesignIntentSpec,
    simulation_evidence: SimulationEvidence,
) -> list[str]:
    contract_kinds = {str(contract.get("kind") or "") for contract in design_intent.behavior_contracts or []}
    if "counter_increment" not in contract_kinds:
        return []
    if not (
        simulation_evidence.reset_release_sampling_ambiguity
        or simulation_evidence.temporal_ambiguity_suspected
    ):
        return []
    return [
        "Anti-pattern to avoid: do not add helper state such as started, init_done, first_cycle_seen, or post_reset_hold just to keep the DUT output at its reset value for one extra cycle.",
        "Anti-pattern to avoid: do not insert a synthetic post-reset hold cycle into DUT logic unless the spec explicitly requires that delayed start behavior.",
        "For ordinary counters, prefer fixing TB/checker observation timing over adding first-cycle exceptions in DUT RTL.",
    ]


def _failure_priority_guidance(simulation_evidence: SimulationEvidence) -> list[str]:
    guidance: list[str] = []
    for failure in simulation_evidence.failures:
        if failure.contract_kind != "ready_valid_hold":
            continue
        signal = (failure.contract_signal or failure.signal or "").strip().lower()
        if signal and signal not in {"data", "payload", "awaddr"}:
            guidance.extend(
                [
                    "Highest-priority repair constraint: the current failure is control/valid stability, not payload arithmetic.",
                    "Preferred branch ordering for this repair: stall branch first to hold the in-flight beat, handshake branch next to consume or re-arm it, and only then an idle/not-valid branch to launch a later beat.",
                    "Do not deassert valid/control from a broad ready branch while a beat may still be outstanding, and do not launch the next beat from the same branch that consumes the current one.",
                    "Use an explicit release-hold or in-flight flag when needed: idle launch -> stall hold -> handshake-release hold (still keep valid/control asserted and payload stable for that cycle) -> later idle/re-arm cycle.",
                    "A reliable minimal shape is: if !valid launch one beat; else if valid&&!ready hold beat and remember a stalled transfer; else if valid&&ready&&stalled_transfer keep the accepted beat visible for this cycle and only clear/re-arm afterward; else clear or launch on a later cycle.",
                ]
            )
            break
    return guidance


def _primary_failure_focus(
    *,
    simulation_evidence: SimulationEvidence,
    bug_type_ranking: BugTypeRanking,
) -> list[str]:
    lines: list[str] = []
    if simulation_evidence.failures:
        failure = simulation_evidence.failures[0]
        if failure.contract_kind and failure.contract_signal and failure.expected_behavior:
            lines.append(
                f"Primary failing contract: {failure.contract_kind} on {failure.contract_signal} expects {failure.expected_behavior}."
            )
        elif failure.contract_kind:
            lines.append(f"Primary failing contract: {failure.contract_kind}.")
        if failure.message:
            lines.append(f"Primary failure message: {failure.message}")
    if bug_type_ranking.candidates:
        lines.append("Top bug-type hints: " + ", ".join(bug_type_ranking.candidates[:3]))
    if simulation_evidence.pass_fail_markers:
        lines.append("Observed markers: " + ", ".join(simulation_evidence.pass_fail_markers))
    return lines


def _extract_candidate_lines(location_ranking: BugLocationRanking, findings: list[Finding] | None) -> list[int]:
    line_numbers: list[int] = []
    for candidate in location_ranking.candidates:
        for match in re.finditer(r"\bline\s+(\d+)\b|[a-zA-Z0-9_./\\-]+:(\d+)\b", candidate.lower()):
            raw = match.group(1) or match.group(2)
            if raw:
                line_numbers.append(int(raw))
    if findings:
        for finding in findings:
            if finding.line is not None:
                line_numbers.append(int(finding.line))
    deduped: list[int] = []
    seen: set[int] = set()
    for line in line_numbers:
        if line > 0 and line not in seen:
            deduped.append(line)
            seen.add(line)
    return deduped[:3]


def _source_excerpt_block(
    *,
    source_code: str,
    location_ranking: BugLocationRanking,
    findings: list[Finding] | None,
    radius: int = 2,
) -> list[str]:
    candidate_lines = _extract_candidate_lines(location_ranking, findings)
    lines = source_code.splitlines()
    if not candidate_lines:
        identifier_tokens: list[str] = []
        for candidate in location_ranking.candidates:
            identifier_tokens.extend(re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", candidate))
        if findings:
            for finding in findings:
                identifier_tokens.extend(re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", f"{finding.title} {finding.detail}"))
        seen_tokens: set[str] = set()
        filtered_tokens: list[str] = []
        stopwords = {
            "line",
            "branch",
            "logic",
            "signal",
            "contract",
            "failure",
            "generated",
            "expected",
            "under",
            "while",
            "before",
            "after",
        }
        for token in identifier_tokens:
            lowered = token.lower()
            if lowered in stopwords or len(lowered) < 2 or lowered in seen_tokens:
                continue
            seen_tokens.add(lowered)
            filtered_tokens.append(token)
        matched_lines: list[int] = []
        for idx, line in enumerate(lines, start=1):
            lowered_line = line.lower()
            matched = [token for token in filtered_tokens if re.search(rf"\b{re.escape(token.lower())}\b", lowered_line)]
            if not matched:
                continue
            score = len(set(token.lower() for token in matched))
            if "<=" in line or re.search(r"(?<![<>=!])=(?!=)", line):
                score += 3
            if "if " in lowered_line or lowered_line.strip().startswith("if"):
                score += 2
            if "always" in lowered_line or "case" in lowered_line:
                score += 1
            matched_lines.append((score, idx))
        matched_lines.sort(key=lambda item: (-item[0], item[1]))
        candidate_lines = [idx for _score, idx in matched_lines[:3]]
    if not candidate_lines:
        return []
    excerpts: list[str] = []
    for center in candidate_lines:
        start = max(1, center - radius)
        end = min(len(lines), center + radius)
        excerpt_lines = [f"{idx}: {lines[idx - 1]}" for idx in range(start, end + 1)]
        excerpts.append(f"line {center} context:\n" + "\n".join(excerpt_lines))
    return excerpts


def _find_ready_valid_contract(design_intent: DesignIntentSpec) -> tuple[str, str, str] | None:
    for contract in design_intent.behavior_contracts or []:
        if contract.get("kind") != "ready_valid_hold":
            continue
        valid_signal = str(contract.get("signal") or "").strip()
        payload_signal = str(contract.get("source_signal") or "").strip()
        ready_signal = str(contract.get("guard_signal") or "").strip()
        if valid_signal and payload_signal and ready_signal:
            return valid_signal, payload_signal, ready_signal
    return None


def _compact_design_intent_summary(design_intent: DesignIntentSpec) -> str:
    lines = [f"spec={design_intent.inferred_spec or 'unknown'}"]
    contracts = design_intent.behavior_contracts or []
    for idx, contract in enumerate(contracts[:4], start=1):
        kind = str(contract.get("kind") or "unknown")
        signal = str(contract.get("signal") or contract.get("trigger_signal") or contract.get("guard_signal") or "").strip()
        expectation = str(contract.get("expectation") or "").strip()
        from_state = str(contract.get("from_state") or "").strip()
        to_state = str(contract.get("to_state") or "").strip()
        line = f"{idx}. {kind}"
        if signal:
            line += f" signal={signal}"
        if expectation:
            line += f" expect={expectation}"
        if from_state or to_state:
            line += f" path={from_state or '?'}->{to_state or '?'}"
        lines.append(line)
    if len(contracts) > 4:
        lines.append(f"... {len(contracts) - 4} more contracts omitted")
    return "\n".join(lines)


def _compact_location_summary(location_ranking: BugLocationRanking) -> str:
    if not location_ranking.candidates:
        return "none"
    return " | ".join(str(item) for item in location_ranking.candidates[:3])


def _compact_bug_type_summary(bug_type_ranking: BugTypeRanking) -> str:
    if not bug_type_ranking.candidates:
        return "none"
    return " | ".join(str(item) for item in bug_type_ranking.candidates[:4])


def _compact_simulation_summary(simulation_evidence: SimulationEvidence) -> str:
    lines = [
        f"summary={simulation_evidence.summary}",
        f"tb_execution_ok={simulation_evidence.tb_execution_ok}",
        f"tb_spec_coverage_ok={simulation_evidence.tb_spec_coverage_ok}",
        f"checker_bug_suspected={simulation_evidence.checker_bug_suspected}",
        f"temporal_ambiguity_suspected={simulation_evidence.temporal_ambiguity_suspected}",
        f"reset_release_sampling_ambiguity={simulation_evidence.reset_release_sampling_ambiguity}",
        f"dut_failure_evidence_trusted={simulation_evidence.dut_failure_evidence_trusted}",
        f"failure_mode={simulation_evidence.failure_mode}",
    ]
    for idx, failure in enumerate(simulation_evidence.failures[:3], start=1):
        lines.append(
            f"failure {idx}: kind={failure.kind}, signal={failure.contract_signal or failure.signal or ''}, "
            f"contract={failure.contract_kind or ''}, message={failure.message or ''}"
        )
    return "\n".join(lines)


def _extract_always_blocks(source_code: str) -> list[tuple[int, int, str]]:
    blocks: list[tuple[int, int, str]] = []
    for match in re.finditer(r"always\s*@\([^)]+\)\s*begin", source_code, flags=re.IGNORECASE | re.MULTILINE):
        start = match.start()
        token_iter = re.finditer(r"\b(begin|end)\b", source_code[match.start():], flags=re.IGNORECASE)
        depth = 0
        end_index = None
        for token in token_iter:
            word = token.group(1).lower()
            if word == "begin":
                depth += 1
            else:
                depth -= 1
                if depth == 0:
                    end_index = match.start() + token.end()
                    break
        if end_index is not None:
            blocks.append((start, end_index, source_code[start:end_index]))
    return blocks


def _deterministic_protocol_hold_patch(
    *,
    source_code: str,
    run_id: str,
    design_intent: DesignIntentSpec,
    target: RepairTarget,
    mode: str | None,
    target_file: str,
    repair_mechanism: RepairMechanismReport | None = None,
) -> tuple[PatchPreview, FixProposal, AgentContract] | None:
    contract = _find_ready_valid_contract(design_intent)
    if contract is None:
        return None
    valid_signal, payload_signal, ready_signal = contract
    chosen_block: tuple[int, int, str] | None = None
    for block in _extract_always_blocks(source_code):
        block_text = block[2]
        lowered = block_text.lower()
        if valid_signal.lower() in lowered and payload_signal.lower() in lowered and ready_signal.lower() in lowered:
            chosen_block = block
            break
    if chosen_block is None:
        return None
    start, end, block_text = chosen_block
    step_match = re.search(
        rf"\b{re.escape(payload_signal)}\s*<=\s*{re.escape(payload_signal)}\s*\+\s*([^;]+);",
        block_text,
        flags=re.IGNORECASE,
    )
    if step_match is None:
        return None
    step_expr = step_match.group(1).strip()
    reset_valid_match = re.search(rf"\b{re.escape(valid_signal)}\s*<=\s*([^;]+);", block_text, flags=re.IGNORECASE)
    reset_payload_match = re.search(rf"\b{re.escape(payload_signal)}\s*<=\s*([^;]+);", block_text, flags=re.IGNORECASE)
    if reset_valid_match is None or reset_payload_match is None:
        return None
    sensitivity_match = re.search(r"always\s*@\(([^)]+)\)\s*begin", block_text, flags=re.IGNORECASE)
    reset_signal_match = re.search(r"negedge\s+([a-zA-Z_][a-zA-Z0-9_]*)", block_text)
    reset_cond_match = re.search(r"if\s*\(([^)]+)\)\s*begin", block_text, flags=re.IGNORECASE)
    if sensitivity_match is None or reset_signal_match is None or reset_cond_match is None:
        return None
    sensitivity = sensitivity_match.group(1).strip()
    reset_signal = reset_signal_match.group(1).strip()
    reset_cond = reset_cond_match.group(1).strip()
    if reset_signal.lower() not in reset_cond.lower():
        return None
    indent = "    "
    phase_flag = "repair_hold_release"
    while re.search(rf"\b{re.escape(phase_flag)}\b", source_code):
        phase_flag += "_x"
    decl_insert = f"  reg {phase_flag};\n"
    replacement = (
        f"always @({sensitivity}) begin\n"
        f"{indent}if ({reset_cond}) begin\n"
        f"{indent*2}{valid_signal} <= {reset_valid_match.group(1).strip()};\n"
        f"{indent*2}{payload_signal} <= {reset_payload_match.group(1).strip()};\n"
        f"{indent*2}{phase_flag} <= 1'b0;\n"
        f"{indent}end else if (!{valid_signal}) begin\n"
        f"{indent*2}{valid_signal} <= 1'b1;\n"
        f"{indent*2}{payload_signal} <= {payload_signal} + {step_expr};\n"
        f"{indent*2}{phase_flag} <= 1'b0;\n"
        f"{indent}end else if ({valid_signal} && !{ready_signal}) begin\n"
        f"{indent*2}{valid_signal} <= 1'b1;\n"
        f"{indent*2}{payload_signal} <= {payload_signal};\n"
        f"{indent*2}{phase_flag} <= 1'b0;\n"
        f"{indent}end else if (!{phase_flag}) begin\n"
        f"{indent*2}{valid_signal} <= 1'b1;\n"
        f"{indent*2}{payload_signal} <= {payload_signal};\n"
        f"{indent*2}{phase_flag} <= 1'b1;\n"
        f"{indent}end else begin\n"
        f"{indent*2}{valid_signal} <= 1'b1;\n"
        f"{indent*2}{payload_signal} <= {payload_signal} + {step_expr};\n"
        f"{indent*2}{phase_flag} <= 1'b0;\n"
        f"{indent}end\n"
        f"end"
    )
    patched_source = source_code[:start] + decl_insert + replacement + source_code[end:]
    if patched_source == source_code:
        return None
    unified_diff = "\n".join(
        difflib.unified_diff(
            source_code.splitlines(),
            patched_source.splitlines(),
            fromfile=target_file,
            tofile=target_file,
            lineterm="",
        )
    )
    proposal = FixProposal(
        summary="Deterministic protocol-hold repair synthesized a staged in-flight beat update.",
        patch_available=True,
        safety_notes=["Narrow structural rewrite for self-driven ready/valid-style source."],
        confidence=0.62,
        target=target,
        mode=mode,
        mechanism_ref="fix/mechanism" if repair_mechanism is not None else None,
        expected_effect_on_evidence=repair_mechanism.expected_effect_on_evidence if repair_mechanism is not None else None,
        repair_mechanism=repair_mechanism,
    )
    patch = PatchPreview(
        available=True,
        summary=proposal.summary,
        unified_diff=unified_diff,
        target_file=target_file,
        original_source=source_code,
        proposed_source=patched_source,
        target=target,
        mechanism_ref=proposal.mechanism_ref,
        expected_effect_on_evidence=proposal.expected_effect_on_evidence,
        repair_mechanism_summary=repair_mechanism.model_dump() if repair_mechanism is not None else None,
    )
    agent_contract = AgentContract(
        role=AgentRole.FIX,
        run_id=run_id,
        input_refs=[],
        output_ref="fix/proposal",
        assumptions=["Applied narrow deterministic protocol-hold rewrite after LLM patch generation failed."],
        confidence=proposal.confidence,
        blocking_issues=proposal.safety_notes,
        output_summary=proposal.summary,
        status=AgentExecutionStatus.SUCCESS,
    )
    return patch, proposal, agent_contract


def _protocol_hold_fallback_result(
    *,
    source_code: str,
    run_id: str,
    design_intent: DesignIntentSpec,
    target: RepairTarget,
    mode: str | None,
    target_file: str,
    repair_mechanism: RepairMechanismReport | None,
    attempts: list[dict[str, object]] | None = None,
) -> tuple[PatchPreview, FixProposal, AgentContract] | None:
    if target != RepairTarget.DUT or mode != "protocol_hold_fix":
        return None
    fallback = _deterministic_protocol_hold_patch(
        source_code=source_code,
        run_id=run_id,
        design_intent=design_intent,
        target=target,
        mode=mode,
        target_file=target_file,
        repair_mechanism=repair_mechanism,
    )
    if fallback is None:
        return None
    patch, proposal, contract = fallback
    contract.assumptions = list(contract.assumptions) + ["Used narrow deterministic fallback after protocol-hold LLM patch generation failed or returned no diff."]
    contract.model_attempts = attempts or []
    return patch, proposal, contract


def _deterministic_tb_protocol_activity_patch(
    *,
    source_code: str,
    run_id: str,
    target: RepairTarget,
    mode: str | None,
    target_file: str,
    repair_mechanism: RepairMechanismReport | None = None,
) -> tuple[PatchPreview, FixProposal, AgentContract] | None:
    if target != RepairTarget.TB or mode not in {"tb_fix", "tb_fix_recovery"}:
        return None
    if "checker bug protocol activity not observed" not in source_code.lower():
        return None
    if "recovery stimulus: extra ready/valid observation window" in source_code.lower():
        return None

    final_check_match = re.search(
        r'(?P<indent>\s*)if\s*\(\s*tb_seen_protocol_activity\s*!==\s*1\'b1\s*\)\s*tb_fail\("checker bug protocol activity not observed[^"]*"\);',
        source_code,
        flags=re.IGNORECASE,
    )
    clock_match = re.search(r"always\s+#\d+\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*~\1;", source_code)
    ready_assignments = re.findall(
        r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*1'b([01]);",
        source_code,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    ready_name = None
    if clock_match is not None:
        clk_name = clock_match.group(1)
        reset_like = {clk_name.lower(), "rst", "rst_n", "reset", "reset_n", "aresetn", "hresetn"}
        candidate_bits: dict[str, set[str]] = {}
        for signal_name, bit in ready_assignments:
            lowered = signal_name.lower()
            if lowered in reset_like:
                continue
            candidate_bits.setdefault(signal_name, set()).add(bit)
        ready_name = next((name for name, bits in candidate_bits.items() if {"0", "1"}.issubset(bits)), None)
    else:
        clk_name = None
    if final_check_match is None or clk_name is None or ready_name is None:
        return None

    indent = final_check_match.group("indent") or "    "
    recovery_snippet = (
        f"{indent}// Recovery stimulus: extra ready/valid observation window\n"
        f"{indent}repeat (2) begin\n"
        f"{indent}  @(posedge {clk_name});\n"
        f"{indent}  #1;\n"
        f"{indent}end\n"
        f"{indent}{ready_name} = 1'b0;\n"
        f"{indent}repeat (2) begin\n"
        f"{indent}  @(posedge {clk_name});\n"
        f"{indent}  #1;\n"
        f"{indent}end\n"
        f"{indent}{ready_name} = 1'b1;\n"
        f"{indent}repeat (3) begin\n"
        f"{indent}  @(posedge {clk_name});\n"
        f"{indent}  #1;\n"
        f"{indent}end\n"
    )
    insert_at = final_check_match.start()
    patched_source = source_code[:insert_at] + recovery_snippet + source_code[insert_at:]
    if patched_source == source_code:
        return None

    unified_diff = "\n".join(
        difflib.unified_diff(
            source_code.splitlines(),
            patched_source.splitlines(),
            fromfile=target_file,
            tofile=target_file,
            lineterm="",
        )
    )
    proposal = FixProposal(
        summary="Deterministic TB recovery added a stronger ready/valid observation window before the checker final gate.",
        patch_available=True,
        safety_notes=["Narrow TB-only recovery for generated ready/valid checker activity gaps."],
        confidence=0.58,
        target=target,
        mode=mode,
        mechanism_ref="fix/mechanism" if repair_mechanism is not None else None,
        expected_effect_on_evidence=repair_mechanism.expected_effect_on_evidence if repair_mechanism is not None else None,
        repair_mechanism=repair_mechanism,
    )
    patch = PatchPreview(
        available=True,
        summary=proposal.summary,
        unified_diff=unified_diff,
        target_file=target_file,
        original_source=source_code,
        proposed_source=patched_source,
        target=target,
        mechanism_ref=proposal.mechanism_ref,
        expected_effect_on_evidence=proposal.expected_effect_on_evidence,
        repair_mechanism_summary=repair_mechanism.model_dump() if repair_mechanism is not None else None,
    )
    contract = AgentContract(
        role=AgentRole.FIX,
        run_id=run_id,
        input_refs=[],
        output_ref="fix/proposal",
        assumptions=["Applied narrow deterministic TB protocol-activity recovery after LLM patch generation failed."],
        confidence=proposal.confidence,
        blocking_issues=proposal.safety_notes,
        output_summary=proposal.summary,
        status=AgentExecutionStatus.SUCCESS,
    )
    return patch, proposal, contract


def _tb_protocol_recovery_fallback_result(
    *,
    source_code: str,
    run_id: str,
    target: RepairTarget,
    mode: str | None,
    target_file: str,
    repair_mechanism: RepairMechanismReport | None,
    attempts: list[dict[str, object]] | None = None,
) -> tuple[PatchPreview, FixProposal, AgentContract] | None:
    fallback = _deterministic_tb_protocol_activity_patch(
        source_code=source_code,
        run_id=run_id,
        target=target,
        mode=mode,
        target_file=target_file,
        repair_mechanism=repair_mechanism,
    )
    if fallback is None:
        return None
    patch, proposal, contract = fallback
    contract.assumptions = list(contract.assumptions) + [
        "Used narrow deterministic TB protocol-activity fallback after LLM patch generation failed or returned no diff."
    ]
    contract.model_attempts = attempts or []
    return patch, proposal, contract


def propose_patch(
    source_code: str,
    run_id: str,
    verdict: Verdict,
    *,
    target: RepairTarget = RepairTarget.DUT,
    mode: str | None = None,
    target_file: str = "dut.sv",
) -> tuple[PatchPreview, FixProposal, AgentContract]:
    if verdict not in {Verdict.DUT_BUG, Verdict.TB_ERROR}:
        proposal = FixProposal(
            summary="No patch generated for this verdict.",
            patch_available=False,
            safety_notes=["No high-confidence bug location."],
            confidence=0.45,
            target=target,
            mode=mode,
        )
        return (
            PatchPreview(
                available=False,
                summary=proposal.summary,
                target_file=target_file,
                original_source=source_code,
                proposed_source=source_code,
                target=target,
            ),
            proposal,
            AgentContract(
                role=AgentRole.FIX,
                run_id=run_id,
                input_refs=[],
                output_ref="fix/proposal",
                assumptions=[],
                confidence=proposal.confidence,
                blocking_issues=proposal.safety_notes,
                output_summary="Skipped patch generation.",
                status=AgentExecutionStatus.INSUFFICIENT_EVIDENCE,
            ),
        )

    proposal = FixProposal(
        summary="Deterministic fallback patch disabled for bug verdicts; use LLM-guided fix loop.",
        patch_available=False,
        safety_notes=["Fallback patch strategy is disabled to avoid unsafe over-general rewrites."],
        confidence=0.4,
        target=target,
        mode=mode,
    )
    return (
        PatchPreview(
            available=False,
            summary=proposal.summary,
            target_file=target_file,
            original_source=source_code,
            proposed_source=source_code,
            target=target,
        ),
        proposal,
        AgentContract(
            role=AgentRole.FIX,
            run_id=run_id,
            input_refs=[],
            output_ref="fix/proposal",
            assumptions=["Deterministic fallback patch disabled for bug verdicts."],
            confidence=proposal.confidence,
            blocking_issues=proposal.safety_notes,
            output_summary="No patch produced.",
            status=AgentExecutionStatus.INSUFFICIENT_EVIDENCE,
        ),
    )


def _no_patch_result(
    *,
    run_id: str,
    source_code: str,
    summary: str,
    safety_notes: list[str],
    confidence: float = 0.4,
    target: RepairTarget = RepairTarget.DUT,
    mode: str | None = None,
    target_file: str = "dut.sv",
    repair_mechanism: RepairMechanismReport | None = None,
) -> tuple[PatchPreview, FixProposal, AgentContract]:
    proposal = FixProposal(
        summary=summary,
        patch_available=False,
        safety_notes=safety_notes,
        confidence=confidence,
        target=target,
        mode=mode,
        mechanism_ref="fix/mechanism" if repair_mechanism is not None else None,
        expected_effect_on_evidence=repair_mechanism.expected_effect_on_evidence if repair_mechanism is not None else None,
        repair_mechanism=repair_mechanism,
    )
    return (
        PatchPreview(
            available=False,
            summary=proposal.summary,
            target_file=target_file,
            original_source=source_code,
            proposed_source=source_code,
            target=target,
            mechanism_ref=proposal.mechanism_ref,
            expected_effect_on_evidence=proposal.expected_effect_on_evidence,
            repair_mechanism_summary=repair_mechanism.model_dump() if repair_mechanism is not None else None,
        ),
        proposal,
        AgentContract(
            role=AgentRole.FIX,
            run_id=run_id,
            input_refs=[],
            output_ref="fix/proposal",
            assumptions=["LLM-guided fix requested; no deterministic rewrite applied."],
            confidence=proposal.confidence,
            blocking_issues=proposal.safety_notes,
            output_summary=proposal.summary,
            status=AgentExecutionStatus.INSUFFICIENT_EVIDENCE,
        ),
    )


def propose_patch_with_llm(
    *,
    source_code: str,
    run_id: str,
    verdict: Verdict,
    llm_client: LLMClient | None,
    findings_text: str,
    design_intent: DesignIntentSpec,
    location_ranking: BugLocationRanking,
    bug_type_ranking: BugTypeRanking,
    simulation_evidence: SimulationEvidence,
    suggest_mode: bool = False,
    target: RepairTarget = RepairTarget.DUT,
    mode: str | None = None,
    target_file: str = "dut.sv",
    repair_history: list[str] | None = None,
    attempt_index: int | None = None,
    findings: list[Finding] | None = None,
    llm_model_override: str | None = None,
    llm_policy_override: dict[str, object] | None = None,
) -> tuple[PatchPreview, FixProposal, AgentContract]:
    repair_mechanism = build_repair_mechanism(
        verdict=verdict,
        design_intent=design_intent,
        location_ranking=location_ranking,
        simulation_evidence=simulation_evidence,
        findings_text=findings_text,
        target=target,
        mode=mode,
        repair_history=repair_history,
    )
    if not suggest_mode and verdict not in {Verdict.DUT_BUG, Verdict.TB_ERROR, Verdict.COMPILE_ERROR}:
        return propose_patch(source_code=source_code, run_id=run_id, verdict=verdict, target=target, mode=mode, target_file=target_file)

    if llm_client is None or not llm_client.enabled:
        return _no_patch_result(
            run_id=run_id,
            source_code=source_code,
            summary="Fix agent unavailable because LLM is disabled.",
            safety_notes=["llm_unavailable"],
            confidence=0.0,
            target=target,
            mode=mode,
            target_file=target_file,
            repair_mechanism=repair_mechanism,
        )

    schema = {
        "type": "object",
        "properties": {
            "patched_source": {"type": "string"},
            "summary": {"type": "string"},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "blocking_issues": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["patched_source", "summary", "confidence", "blocking_issues"],
        "additionalProperties": False,
    }
    if target == RepairTarget.TB:
        target_instructions = (
            "You are fix_agent repairing generated testbench/checker source, not DUT logic.\n"
            "Only edit the TB/checker to improve stimulus, assertions, pass/fail markers, or checker correctness.\n"
            "Preserve DUT instantiation and avoid changing intended DUT behavior assumptions unless evidence shows the checker itself is wrong.\n"
            "CRITICAL TB CHECKER RULES:\n"
            "- Do NOT weaken or delete spec assertions/checkers just to make the test pass.\n"
            "- Do NOT change expected values to match observed DUT outputs unless the user spec/design intent explicitly supports that change.\n"
            "- Prefer fixing TB timing/sampling/checker logic over rewriting expected functional behavior.\n"
            "- Do NOT use force/release, drive DUT outputs directly, or overwrite DUT internal state from the TB.\n"
            "- Do NOT encode a hidden post-reset hold-cycle assumption unless the spec explicitly requires it.\n"
            "- If the first sample after reset release is ambiguous, move the first checker later and keep reset validation separate from post-reset progression checks.\n"
        )
    elif target == RepairTarget.STYLE:
        target_instructions = (
            "You are fix_agent proposing non-functional style cleanup only.\n"
            "Remove unused signals, fix naming conventions, or normalize whitespace/syntax.\n"
            "CRITICAL: Do not change behavior, interfaces, or logic flow.\n"
        )
    elif mode == "compile_fix" or verdict == Verdict.COMPILE_ERROR:
        target_instructions = (
            "You are fix_agent repairing compile-blocking source issues in RTL.\n"
            "Prefer the smallest syntax/interface/include fix that restores compilation.\n"
            "Do not introduce speculative behavioral rewrites.\n"
        )
    elif mode == "protocol_hold_fix":
        target_instructions = (
            "You are fix_agent repairing a self-driven ready/valid-style source or protocol channel source in DUT RTL.\n"
            "Rewrite the active beat management around valid/control, payload/address, and ready/backpressure as needed.\n"
            "You may refactor the full sequential update block for that channel, but keep module interfaces, reset semantics, and unrelated logic intact.\n"
        )
    else:
        target_instructions = (
            "You are fix_agent repairing DUT RTL behavior.\n"
            "Only edit RTL lines needed to address the supported bug evidence while preserving module structure and unrelated logic.\n"
            "Logic Refinement: Minor additions like a boundary check (e.g., if(timer < limit)) are acceptable if they align with the design intent, but avoid deep architectural changes unless necessary.\n"
            "Do not reinterpret a mismatch on the first checked cycle after reset release as a reset bug unless reset itself failed while asserted or the spec explicitly requires a post-reset hold cycle.\n"
            "If the checker likely started one cycle too early, prefer no RTL patch over adding helper state that delays normal DUT progression.\n"
        )
    guidance_lines = _contract_repair_guidance(design_intent=design_intent, simulation_evidence=simulation_evidence)
    history_lines = _repair_history_lines(repair_history)
    history_guidance = _repair_history_guidance(repair_history)
    attempt_text = f"Current repair attempt: {attempt_index}\n" if attempt_index is not None else ""
    priority_guidance = _failure_priority_guidance(simulation_evidence)
    failure_focus_lines = _primary_failure_focus(simulation_evidence=simulation_evidence, bug_type_ranking=bug_type_ranking)
    source_excerpt_lines = _source_excerpt_block(
        source_code=source_code,
        location_ranking=location_ranking,
        findings=findings,
    )
    guidance_lines.extend(_finding_repair_guidance(findings_text=findings_text, design_intent=design_intent))
    guidance_lines.extend(_source_pattern_guidance(source_code, design_intent))
    guidance_lines.extend(_anti_pattern_guidance(source_code, design_intent))
    guidance_lines.extend(_reset_release_dut_anti_pattern_guidance(design_intent, simulation_evidence))
    if target == RepairTarget.TB:
        guidance_lines.extend(_tb_sampling_guidance(simulation_evidence))
    guidance_lines = history_guidance + guidance_lines
    guidance_lines = priority_guidance + guidance_lines
    guidance_text = "\n".join(f"- {line}" for line in guidance_lines) if guidance_lines else "- No contract-specific repair guidance available."
    history_text = "\n".join(history_lines) + "\n" if history_lines else ""
    same_failure_history = bool(repair_history and any("same failure signature persisted" in item.lower() for item in repair_history if item))
    failure_focus_text = "\n".join(f"- {line}" for line in failure_focus_lines) + "\n" if failure_focus_lines else ""
    source_excerpt_text = "\n\n".join(source_excerpt_lines) + "\n" if source_excerpt_lines else ""
    protocol_hold_mode_text = (
        "Rewrite the active beat management so there is a clear distinction between launching a beat, holding an in-flight beat under backpressure, and consuming or re-arming after handshake.\n"
        if mode == "protocol_hold_fix"
        else ""
    )
    prompt = "".join(
        [
            target_instructions,
            "Propose a minimal safe patch.\n",
            "If evidence is insufficient, return the original source unchanged and explain why.\n",
            "PATCH SAFETY CONSTRAINTS:\n"
            "- Keep edits narrowly scoped to the failing mechanism.\n"
            "- Do not rewrite unrelated module regions.\n"
            "- Prefer localized line edits over whole-block rewrites unless required by evidence.\n",
            (
            "This is a retry after an earlier unsuccessful repair. Do not repeat the same ineffective edit; "
            "choose a materially different repair strategy that addresses the remaining observed failure. "
            "Do not reuse a previously failed repair mechanism when the same failure signature persisted after the attempt.\n"
                if history_lines
                else ""
            ),
            (
                "The previous applied patch left the failure signature unchanged. Consider that mechanism disproven and switch to a different repair shape instead of minor variations of the same branch ordering, hold logic, or staging idea.\n"
                if same_failure_history
                else ""
            ),
            protocol_hold_mode_text,
            attempt_text,
            f"Verdict: {verdict.value}\n",
            f"Repair mode: {mode or 'unspecified'}\n",
            f"Repair target: {target.value}\n",
            f"Repair mechanism: {repair_mechanism.model_dump()}\n",
            f"Design intent summary:\n{_compact_design_intent_summary(design_intent)}\n",
            f"Bug locations: {_compact_location_summary(location_ranking)}\n",
            f"Bug types: {_compact_bug_type_summary(bug_type_ranking)}\n",
            f"Simulation evidence summary:\n{_compact_simulation_summary(simulation_evidence)}\n",
            f"Findings: {findings_text}\n",
            "Failure-focused repair context:\n",
            failure_focus_text,
            ("Relevant source excerpts:\n" + source_excerpt_text) if source_excerpt_text else "",
            f"{_REPAIR_EXAMPLES}\n",
            "Contract-oriented repair guidance:\n",
            guidance_text,
            "\n",
            history_text,
            f"Source:\n{source_code}",
        ]
    )
    if hasattr(llm_client, "generate_structured_with_policy"):
        data, attempts = llm_client.generate_structured_with_policy(
            system_prompt="Return strict JSON only.",
            user_prompt=prompt,
            schema_name="fix_output",
            schema=schema,
            model=llm_model_override,
            agent_name="fix_agent",
            policy_override=llm_policy_override,
        )
    else:
        data = llm_client.generate_structured(
            system_prompt="Return strict JSON only.",
            user_prompt=prompt,
            schema_name="fix_output",
            schema=schema,
            model=llm_model_override,
            agent_name="fix_agent",
        )
        attempts = []
    if not data:
        fallback = _protocol_hold_fallback_result(
            source_code=source_code,
            run_id=run_id,
            design_intent=design_intent,
            target=target,
            mode=mode,
            target_file=target_file,
            repair_mechanism=repair_mechanism,
            attempts=attempts,
        )
        if fallback is not None:
            return fallback
        tb_fallback = _tb_protocol_recovery_fallback_result(
            source_code=source_code,
            run_id=run_id,
            target=target,
            mode=mode,
            target_file=target_file,
            repair_mechanism=repair_mechanism,
            attempts=attempts,
        )
        if tb_fallback is not None:
            return tb_fallback
        patch, proposal, contract = _no_patch_result(
            run_id=run_id,
            source_code=source_code,
            summary="LLM fix generation unavailable; no safe patch produced.",
            safety_notes=["LLM output missing/invalid. Deterministic text rewrite suppressed."],
            confidence=0.35,
            target=target,
            mode=mode,
            target_file=target_file,
            repair_mechanism=repair_mechanism,
        )
        contract.status = AgentExecutionStatus.UNAVAILABLE
        contract.model_attempts = attempts
        contract.failure_reason = next(
            (attempt.get("failure_reason") for attempt in reversed(attempts) if attempt.get("failure_reason")),
            "structured_output_unavailable",
        )
        return patch, proposal, contract

    patched = str(data.get("patched_source", ""))
    if target == RepairTarget.TB and patched:
        patched = _normalize_tb_source_for_safety(patched)
    if not patched or patched == source_code:
        fallback = _protocol_hold_fallback_result(
            source_code=source_code,
            run_id=run_id,
            design_intent=design_intent,
            target=target,
            mode=mode,
            target_file=target_file,
            repair_mechanism=repair_mechanism,
            attempts=attempts,
        )
        if fallback is not None:
            return fallback
        tb_fallback = _tb_protocol_recovery_fallback_result(
            source_code=source_code,
            run_id=run_id,
            target=target,
            mode=mode,
            target_file=target_file,
            repair_mechanism=repair_mechanism,
            attempts=attempts,
        )
        if tb_fallback is not None:
            return tb_fallback
        return _no_patch_result(
            run_id=run_id,
            source_code=source_code,
            summary=str(data.get("summary", "LLM did not provide an actionable code change.")),
            safety_notes=[str(x) for x in data.get("blocking_issues", [])] or ["No meaningful source diff from LLM output."],
            confidence=0.45,
            target=target,
            mode=mode,
            target_file=target_file,
            repair_mechanism=repair_mechanism,
        )
    if _is_whitespace_only_patch(source_code, patched):
        return _no_patch_result(
            run_id=run_id,
            source_code=source_code,
            summary="LLM patch only changed whitespace/newlines; ignored as non-actionable.",
            safety_notes=["Whitespace-only diff is treated as no-op for repair stages."],
            confidence=0.45,
            target=target,
            mode=mode,
            target_file=target_file,
            repair_mechanism=repair_mechanism,
        )

    diff = "".join(
        difflib.unified_diff(
            source_code.splitlines(keepends=True),
            patched.splitlines(keepends=True),
            fromfile=target_file,
            tofile=target_file,
        )
    )
    changed_line_count = sum(
        1
        for line in diff.splitlines()
        if (line.startswith("+") or line.startswith("-")) and not line.startswith("+++") and not line.startswith("---")
    )
    if changed_line_count > 180 and mode not in {"protocol_hold_fix", "tb_fix", "tb_fix_recovery"}:
        return _no_patch_result(
            run_id=run_id,
            source_code=source_code,
            summary="LLM patch was too broad for safe auto-apply; manual review required.",
            safety_notes=[f"Patch breadth exceeded safe threshold ({changed_line_count} changed lines)."],
            confidence=0.3,
            target=target,
            mode=mode,
            target_file=target_file,
            repair_mechanism=repair_mechanism,
        )
    confidence = data.get("confidence", 0.6)
    if not isinstance(confidence, (int, float)):
        confidence = 0.6
    confidence = max(0.0, min(1.0, float(confidence)))

    proposal = FixProposal(
        summary=str(data.get("summary", "LLM proposed patch candidate.")),
        patch_available=True,
        safety_notes=[str(x) for x in data.get("blocking_issues", [])],
        confidence=confidence,
        target=target,
        mode=mode,
        mechanism_ref="fix/mechanism",
        expected_effect_on_evidence=repair_mechanism.expected_effect_on_evidence,
        repair_mechanism=repair_mechanism,
    )
    return (
        PatchPreview(
            available=True,
            summary=proposal.summary,
            unified_diff=diff,
            target_file=target_file,
            original_source=source_code,
            proposed_source=patched,
            target=target,
            risk_notes=proposal.safety_notes,
            mechanism_ref=proposal.mechanism_ref,
            expected_effect_on_evidence=proposal.expected_effect_on_evidence,
            repair_mechanism_summary=repair_mechanism.model_dump(),
        ),
        proposal,
        AgentContract(
            role=AgentRole.FIX,
            run_id=run_id,
            input_refs=[],
            output_ref="fix/proposal",
            assumptions=["Patch content proposed by LLM; diff generated deterministically."],
            confidence=proposal.confidence,
            blocking_issues=proposal.safety_notes,
            output_summary="Generated patch preview using LLM-guided fix proposal.",
            status=AgentExecutionStatus.SUCCESS,
            model_attempts=attempts,
        ),
    )
