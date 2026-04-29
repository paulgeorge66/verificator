from app.domain.enums import AgentExecutionStatus
from app.domain.models import PatchPreview
from app.services.agents.critic_agent import review_patch_with_llm


class _FakeLLM:
    enabled = True

    def generate_structured_with_policy(self, **kwargs):
        return (
            {
                "approved": False,
                "summary": "Patch is too broad and risky.",
                "confidence": 0.74,
                "blocking_issues": ["patch_scope_too_broad"],
                "risk_level": "high",
            },
            [],
        )


def test_critic_agent_respects_explicit_approval_field():
    contract = review_patch_with_llm(
        patch=PatchPreview(
            available=True,
            summary="candidate",
            unified_diff="--- dut.sv\n+++ dut.sv\n@@ -1 +1 @@\n-assign y=b;\n+assign y=a;\n",
            target_file="dut.sv",
            original_source="module m(input logic a,b, output logic y); assign y=b; endmodule",
            proposed_source="module m(input logic a,b, output logic y); assign y=a; endmodule",
        ),
        run_id="r1",
        llm_client=_FakeLLM(),
    )
    assert contract.status == AgentExecutionStatus.SUCCESS
    assert "patch_scope_too_broad" in contract.blocking_issues
