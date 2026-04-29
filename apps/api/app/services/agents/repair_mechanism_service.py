from __future__ import annotations

import hashlib

from app.domain.agent_contracts import BugLocationRanking, DesignIntentSpec, RepairMechanismReport, SimulationEvidence
from app.domain.enums import RepairTarget, Verdict


def build_repair_mechanism(
    *,
    verdict: Verdict,
    design_intent: DesignIntentSpec,
    location_ranking: BugLocationRanking,
    simulation_evidence: SimulationEvidence,
    findings_text: str,
    target: RepairTarget,
    mode: str | None,
    repair_history: list[str] | None = None,
) -> RepairMechanismReport:
    contracts = design_intent.behavior_contracts or []
    primary_contract = contracts[0] if contracts else {}
    primary_failure = simulation_evidence.failures[0] if simulation_evidence.failures else None
    contract_kind = (
        getattr(primary_failure, "contract_kind", None)
        or str(primary_contract.get("kind") or "").strip()
        or verdict.value
    )
    contract_signal = (
        getattr(primary_failure, "contract_signal", None)
        or getattr(primary_failure, "signal", None)
        or str(primary_contract.get("signal") or "").strip()
        or "target signal"
    )
    expected_behavior = (
        getattr(primary_failure, "expected_behavior", None)
        or str(primary_contract.get("expectation") or "").strip()
        or "restore intended behavior"
    )
    location = (location_ranking.candidates[0] if location_ranking.candidates else "").strip() or contract_signal

    mechanism_change = _mechanism_change_for_contract(
        contract_kind=contract_kind,
        contract_signal=contract_signal,
        expected_behavior=expected_behavior,
        target=target,
        mode=mode,
    )
    failure_mechanism = _failure_mechanism_text(
        contract_kind=contract_kind,
        contract_signal=contract_signal,
        expected_behavior=expected_behavior,
        findings_text=findings_text,
    )
    risk_notes = _mechanism_risk_notes(
        target=target,
        mode=mode,
        contract_kind=contract_kind,
        repair_history=repair_history,
    )
    mechanism_key_basis = "|".join(
        part
        for part in [
            target.value,
            mode or "",
            contract_kind,
            contract_signal,
            location,
            mechanism_change,
        ]
        if part
    )
    mechanism_key = hashlib.sha256(mechanism_key_basis.encode("utf-8")).hexdigest()[:16]
    return RepairMechanismReport(
        failure_mechanism=failure_mechanism,
        proposed_mechanism_change=mechanism_change,
        target_region=location,
        expected_effect_on_evidence=(
            f"Evidence should move away from `{expected_behavior}` failure on `{contract_signal}` and either clear the current "
            "failure signature or replace it with a more specific follow-up signal."
        ),
        risk_notes=risk_notes,
        mechanism_key=mechanism_key,
    )


def mechanism_tag(report: RepairMechanismReport | None) -> str | None:
    if report is None:
        return None
    return report.mechanism_key or None


def _failure_mechanism_text(
    *,
    contract_kind: str,
    contract_signal: str,
    expected_behavior: str,
    findings_text: str,
) -> str:
    detail = findings_text.split("|", 1)[0].strip()
    if contract_kind:
        return (
            f"{contract_kind} failure on `{contract_signal}`: expected `{expected_behavior}`. "
            f"Observed evidence summary: {detail or 'see simulation findings'}"
        )
    return detail or "Observed failure mechanism remains inconclusive."


def _mechanism_change_for_contract(
    *,
    contract_kind: str,
    contract_signal: str,
    expected_behavior: str,
    target: RepairTarget,
    mode: str | None,
) -> str:
    if target == RepairTarget.TB:
        return (
            "tighten generated checker/stimulus logic so the checker measures the intended contract deterministically and "
            "does not misclassify DUT behavior"
        )
    if target == RepairTarget.STYLE:
        return "apply a non-functional cleanup that preserves behavior and keeps current evidence unchanged except style noise"
    if mode == "compile_fix" or contract_kind == "compile_error":
        return "make the smallest compile-blocking edit that restores parser/interface consistency without changing behavior"
    if contract_kind == "ready_valid_hold":
        return (
            f"separate advertised beat state from next-beat computation so `{contract_signal}` and its payload remain stable until handshake completion"
        )
    if contract_kind == "backpressure_release":
        return "introduce an explicit stall/release path so backpressure asserts while blocked and releases only after the ready condition is satisfied"
    if contract_kind == "register_hold":
        return f"gate updates so `{contract_signal}` holds under the low-enable condition and only updates on qualifying cycles"
    if contract_kind == "fsm_transition":
        return "repair the state-transition guard or terminal condition so the FSM can reach the expected next state without disturbing unrelated states"
    if contract_kind == "windowed_response":
        return "align the response-generation path so the response is emitted inside the required observation window"
    if contract_kind == "stability_window":
        return f"hold `{contract_signal}` stable for the full guarded window instead of recomputing it during the window"
    if contract_kind == "counter_increment":
        return f"rewrite the update path so `{contract_signal}` increments by exactly one on each qualifying cycle"
    if contract_kind == "reset_behavior":
        return f"restore the reset path so `{contract_signal}` reaches its specified reset state deterministically"
    return f"apply a localized repair around `{contract_signal}` to restore `{expected_behavior}`"


def _mechanism_risk_notes(
    *,
    target: RepairTarget,
    mode: str | None,
    contract_kind: str,
    repair_history: list[str] | None,
) -> list[str]:
    notes: list[str] = []
    if target == RepairTarget.TB:
        notes.append("Do not alter DUT semantics while repairing checker/testbench logic.")
    elif target == RepairTarget.STYLE:
        notes.append("Do not change functionality while performing style cleanup.")
    else:
        notes.append("Keep unrelated logic and interfaces unchanged.")
    if mode == "protocol_hold_fix" or contract_kind == "ready_valid_hold":
        notes.append("Preserve handshake semantics on launch, stall, and handshake-release cycles.")
    if repair_history:
        notes.append("Do not reuse a previously disproved repair mechanism for the same failure signature.")
    return notes
