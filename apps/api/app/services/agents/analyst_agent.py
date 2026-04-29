from __future__ import annotations

import json
from typing import Any

from app.core.protocol_registry import get_all_kinds
from app.domain.agent_contracts import AnalystReport, BugLocationRanking, BugTypeRanking, DesignIntentSpec
from app.domain.enums import AgentExecutionStatus, AgentRole
from app.domain.models import AgentContract, Finding
from app.services.llm_client import LLMClient


def build_analyst_schema() -> dict[str, object]:
    contract_properties = {
        "kind": {
            "type": "string",
            "enum": get_all_kinds(),
            "minLength": 1,
        },
        "signal": {"type": "string", "minLength": 1},
        "source_signal": {"type": "string", "minLength": 1},
        "guard_signal": {"type": "string", "minLength": 1},
        "trigger_signal": {"type": "string", "minLength": 1},
        "from_state": {"type": "string", "minLength": 1},
        "to_state": {"type": "string", "minLength": 1},
        "window_cycles": {"type": "string", "minLength": 1},
        "expectation": {"type": "string", "minLength": 1},
    }
    return {
        "type": "object",
        "properties": {
            "design_intent": {"type": "string"},
            "behavior_hypotheses": {"type": "array", "items": {"type": "string"}},
            "behavior_contracts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": contract_properties,
                    "required": ["kind", "expectation"],
                    "additionalProperties": False,
                },
            },
            "location_ranking": {
                "type": "object",
                "properties": {
                    "candidates": {"type": "array", "items": {"type": "string"}},
                    "rationale": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["candidates", "rationale", "confidence"],
            },
            "bug_type_ranking": {
                "type": "object",
                "properties": {
                    "candidates": {"type": "array", "items": {"type": "string"}},
                    "rationale": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["candidates", "rationale", "confidence"],
            },
            "checker_hints": {"type": "array", "items": {"type": "string"}},
            "summary": {"type": "string"},
        },
        "required": [
            "design_intent",
            "behavior_hypotheses",
            "behavior_contracts",
            "location_ranking",
            "bug_type_ranking",
            "checker_hints",
            "summary",
        ],
        "additionalProperties": False,
    }


def _build_findings_summary(findings: list[Finding]) -> str:
    if not findings:
        return "None."
    lines = []
    for f in findings:
        lines.append(f"- [{f.severity}] {f.title}: {f.detail}")
    return "\n".join(lines)


def _ranking_payload(
    data: dict[str, Any],
    *,
    prefix: str,
) -> dict[str, Any]:
    structured = data.get(f"{prefix}_ranking")
    if isinstance(structured, dict):
        return structured
    candidate_key = f"{prefix}_candidates"
    confidence_key = f"{prefix}_confidence"
    rationale_key = f"{prefix}_rationale"
    if prefix == "bug_type":
        candidate_key = "type_candidates"
        confidence_key = "type_confidence"
        rationale_key = "type_rationale"
    return {
        "candidates": [str(x) for x in data.get(candidate_key, [])],
        "rationale": str(data.get(rationale_key, data.get("summary", "Analysis complete."))),
        "confidence": float(data.get(confidence_key, 0.0) or 0.0),
    }


def _build_analyst_system_prompt(
    *,
    module_name: str,
    source_code: str,
    findings: list[Finding],
    user_context: str | None = None,
) -> str:
    findings_summary = _build_findings_summary(findings)
    valid_kinds = ", ".join(get_all_kinds())

    return (
        "You are analyst_agent, a paranoid RTL auditor and specification architect. Your primary mission is to define the CORRECT intended behavior, not to justify the current implementation.\n"
        f"CRITICAL: When defining 'behavior_contracts', the 'kind' field MUST be one of: [{valid_kinds}].\n"
        "HIERARCHY OF TRUTH:\n"
        "1. USER CONTEXT (MANDATORY): If provided, these are your Absolute Requirements. If the RTL code contradicts these requirements, the code is WRONG. Never infer an intent that matches a bug if it violates the User Context.\n"
        "2. STANDARD PROTOCOLS: If you see signals like 'ready', 'valid', 'awvalid', etc., assume standard industry handshake rules (e.g., AXI-Stream stability) unless the User Context explicitly says otherwise.\n"
        "3. RTL LOGIC: Only use RTL logic to fill in missing details that do not conflict with #1 and #2.\n\n"
        "JSON OUTPUT RULES:\n"
        "- NO CONTRADICTIONS: Ensure 'behavior_contracts' are logically consistent. For example, a signal cannot be 'held stable' and 'increment every cycle' simultaneously.\n"
        "- DATA INTEGRITY: In ready/valid protocols, 'valid' and 'data' MUST hold stable while 'ready' is low. Do not infer 'always increment' intent if it breaks this stability.\n"
        "- NO PLACEHOLDERS: Do not use 'unknown' or 'n/a'.\n\n"
        f"DUT Module: {module_name}\n"
        f"User Context (ABSOLUTE REQUIREMENTS): {user_context or 'None provided.'}\n"
        f"Known Static Issues:\n{findings_summary}\n\n"
        f"Source Code:\n{source_code}"
    )

def analyze_semantic_context(
    *,
    source_code: str,
    module_name: str,
    findings: list[Finding],
    run_id: str,
    llm_client: LLMClient,
    user_context: str | None = None,
) -> tuple[AnalystReport, AgentContract]:
    if llm_client is None or not llm_client.enabled:
        return _fallback_report(run_id)

    schema = build_analyst_schema()
    system_prompt = _build_analyst_system_prompt(
        module_name=module_name,
        source_code=source_code,
        findings=findings,
        user_context=user_context,
    )

    data, attempts = llm_client.generate_structured_with_policy(
        system_prompt=system_prompt,
        user_prompt="Analyze the provided RTL and findings.",
        schema_name="analyst_output",
        schema=schema,
        agent_name="analyst_agent",
    )

    if not data:
        return _fallback_report(run_id, attempts)

    confidence = data.get("design_confidence", data.get("confidence", 0.8))
    if not isinstance(confidence, (int, float)):
        confidence = 0.8

    report = AnalystReport(
        design_intent=DesignIntentSpec(
            inferred_spec=str(data.get("design_intent", "unknown")),
            spec_source="inferred",
            behavior_hypotheses=[str(x) for x in data.get("behavior_hypotheses", [])],
            behavior_contracts=data.get("behavior_contracts", []),
            assumptions=[],
            confidence=max(0.0, min(1.0, float(confidence))),
        ),
        location_ranking=BugLocationRanking(**_ranking_payload(data, prefix="location")),
        bug_type_ranking=BugTypeRanking(**_ranking_payload(data, prefix="bug_type")),
        checker_hints=[str(x) for x in data.get("checker_hints", [])],
        summary=str(data.get("summary", "Analysis complete.")),
    )

    contract = AgentContract(
        role=AgentRole.ANALYST,
        run_id=run_id,
        input_refs=["source_code"],
        output_ref="analyst/report",
        output_summary=report.summary,
        confidence=report.design_intent.confidence,
        status=AgentExecutionStatus.SUCCESS,
        model_attempts=attempts,
    )

    return report, contract


def _fallback_report(run_id: str, attempts: list[dict[str, Any]] | None = None) -> tuple[AnalystReport, AgentContract]:
    report = AnalystReport(
        design_intent=DesignIntentSpec(
            inferred_spec="unknown", spec_source="inferred", confidence=0.0
        ),
        location_ranking=BugLocationRanking(candidates=[], rationale="Analysis failed", confidence=0.0),
        bug_type_ranking=BugTypeRanking(candidates=[], rationale="Analysis failed", confidence=0.0),
        checker_hints=[],
        summary="Semantic analysis unavailable.",
    )
    contract = AgentContract(
        role=AgentRole.ANALYST,
        run_id=run_id,
        output_summary="Analyst unavailable.",
        confidence=0.0,
        status=AgentExecutionStatus.UNAVAILABLE,
        model_attempts=attempts or [],
    )
    return report, contract
