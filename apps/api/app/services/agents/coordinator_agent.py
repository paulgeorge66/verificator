from app.domain.enums import AgentRole
from app.domain.models import AgentContract


def start_contract(run_id: str) -> AgentContract:
    return AgentContract(
        role=AgentRole.COORDINATOR,
        run_id=run_id,
        input_refs=[],
        output_ref="coordinator/start",
        assumptions=["Deterministic execution boundary enforced outside LLM agents."],
        confidence=1.0,
        blocking_issues=[],
        output_summary="Started analysis pipeline.",
    )
