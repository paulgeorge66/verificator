from app.domain.agent_contracts import DesignIntentSpec, SimulationEvidence
from app.domain.enums import AgentExecutionStatus, AgentRole
from app.domain.models import AgentContract, PatchPreview
from app.services.llm_client import LLMClient


def review_patch(patch: PatchPreview, run_id: str) -> AgentContract:
    if not patch.available:
        return AgentContract(
            role=AgentRole.CRITIC,
            run_id=run_id,
            input_refs=[],
            output_ref="critic/review",
            assumptions=[],
            confidence=0.84,
            blocking_issues=["No patch to review."],
            output_summary="Patch absent; no approval needed.",
            status=AgentExecutionStatus.INSUFFICIENT_EVIDENCE,
        )
    return AgentContract(
        role=AgentRole.CRITIC,
        run_id=run_id,
        input_refs=[patch.target_file or "dut.sv"],
        output_ref="critic/review",
        assumptions=["Preview-only mode; user confirmation required for apply."],
        confidence=0.71,
        blocking_issues=[],
        output_summary="Patch preview approved for manual apply.",
        status=AgentExecutionStatus.SUCCESS,
    )


def review_patch_with_llm(
    *,
    patch: PatchPreview,
    run_id: str,
    llm_client: LLMClient | None,
    target: str | None = None,
    mode: str | None = None,
    design_intent: DesignIntentSpec | None = None,
    simulation_evidence: SimulationEvidence | None = None,
    findings_text: str | None = None,
) -> AgentContract:
    base = review_patch(patch=patch, run_id=run_id)
    if not patch.available:
        return base
    if llm_client is None or not llm_client.enabled:
        base.status = AgentExecutionStatus.UNAVAILABLE
        base.blocking_issues = ["llm_unavailable"]
        base.failure_reason = "llm_unavailable"
        base.output_summary = "Critic unavailable because LLM is disabled."
        return base

    schema = {
        "type": "object",
        "properties": {
            "approved": {"type": "boolean"},
            "summary": {"type": "string"},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "blocking_issues": {"type": "array", "items": {"type": "string"}},
            "risk_level": {"type": "string", "enum": ["low", "medium", "high"]},
        },
        "required": ["approved", "summary", "confidence", "blocking_issues", "risk_level"],
        "additionalProperties": False,
    }
    prompt = (
        "You are critic_agent, a senior RTL review engineer. Evaluate safety and plausibility of this patch diff.\n"
        "Return blockers if patch is risky, over-broad, weakens checks, or does not address the cited failure evidence.\n"
        "LENIENCY GUIDANCE:\n"
        "1. DO NOT block or flag minor syntax preferences like bit-width notation changes (e.g., changing '1' to '4'd1' or '4'b0001'). These are functionally equivalent in Verilog context.\n"
        "2. Focus on Logic: Does it fix the actual bug? Does it introduce a race condition? Is the reset behavior correct?\n"
        "3. Ignore white-space or minor stylistic normalization unless they violate a critical project convention.\n"
        f"Repair target: {target or getattr(patch, 'target', None) or 'unknown'}\n"
        f"Repair mode: {mode or 'unspecified'}\n"
        f"Design intent: {(design_intent.model_dump() if design_intent else 'unavailable')}\n"
        f"Simulation evidence: {(simulation_evidence.model_dump() if simulation_evidence else 'unavailable')}\n"
        f"Findings: {findings_text or 'unavailable'}\n"
        f"Diff:\n{patch.unified_diff or ''}"
    )
    if hasattr(llm_client, "generate_structured_with_policy"):
        data, attempts = llm_client.generate_structured_with_policy(
            system_prompt="Return strict JSON only.",
            user_prompt=prompt,
            schema_name="critic_output",
            schema=schema,
            agent_name="critic_agent",
        )
    else:
        data = llm_client.generate_structured(
            system_prompt="Return strict JSON only.",
            user_prompt=prompt,
            schema_name="critic_output",
            schema=schema,
            agent_name="critic_agent",
        )
        attempts = []
    if not data:
        base.status = AgentExecutionStatus.UNAVAILABLE
        base.blocking_issues = ["structured_output_unavailable"]
        base.failure_reason = next(
            (attempt.get("failure_reason") for attempt in reversed(attempts) if attempt.get("failure_reason")),
            "structured_output_unavailable",
        )
        base.model_attempts = attempts
        base.output_summary = "Critic unavailable after retries/escalation."
        return base

    confidence = data.get("confidence", base.confidence)
    if not isinstance(confidence, (int, float)):
        confidence = base.confidence
    confidence = max(0.0, min(1.0, float(confidence)))
    approved = bool(data.get("approved", True))
    blocking_issues = [str(x) for x in data.get("blocking_issues", [])]
    if not approved and not blocking_issues:
        blocking_issues = ["critic_rejected_patch_without_specific_blocker"]
    return AgentContract(
        role=AgentRole.CRITIC,
        run_id=run_id,
        input_refs=base.input_refs,
        output_ref="critic/review",
        assumptions=["LLM quality/safety review over patch preview."],
        confidence=confidence,
        blocking_issues=blocking_issues,
        output_summary=str(data.get("summary", base.output_summary)),
        status=AgentExecutionStatus.SUCCESS,
        model_attempts=attempts,
    )
