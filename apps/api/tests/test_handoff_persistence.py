from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.domain.agent_contracts import (
    AnalystReport,
    BugLocationRanking,
    BugTypeRanking,
    DesignIntentSpec,
    FixProposal,
    JudgementReport,
    SimulationEvidence,
    StaticAnalysisReport,
    TestbenchDraft,
)
from app.core.config import settings
from app.main import app


def test_agent_handoffs_match_persisted_agent_json_files():
    client = TestClient(app)
    payload = {
        "source_code": """
module m(input logic a, output logic y);
  assign y = a;
endmodule
""",
        "language": "systemverilog",
        "simulator": "icarus",
        "timeout_sec": 5,
        "include_dirs": [],
        "extra_files": {},
    }
    response = client.post("/api/analysis", json=payload)
    assert response.status_code == 200
    body = response.json()

    run_id = body["run_id"]
    api_handoffs = body["agent_handoffs"]
    agent_dir = Path(settings.workspace_root) / run_id / "agents"
    assert agent_dir.exists()

    files = sorted(agent_dir.glob("*.json"))
    assert len(files) == len(api_handoffs)

    for index, file_path in enumerate(files):
        persisted = json.loads(file_path.read_text(encoding="utf-8"))
        persisted_contract = persisted["contract"]
        api_contract = api_handoffs[index]

        assert persisted_contract["run_id"] == run_id
        assert persisted_contract["role"] == api_contract["role"]
        assert persisted_contract["output_ref"] == api_contract["output_ref"]
        assert persisted_contract["input_refs"] == api_contract["input_refs"]
        assert persisted_contract["output_summary"] == api_contract["output_summary"]


def test_persisted_agent_outputs_validate_against_typed_schemas():
    client = TestClient(app)
    payload = {
        "source_code": """
module m(input logic a, output logic y);
  assign y = a;
endmodule
""",
        "language": "systemverilog",
        "simulator": "icarus",
        "timeout_sec": 5,
        "include_dirs": [],
        "extra_files": {},
    }
    response = client.post("/api/analysis", json=payload)
    assert response.status_code == 200
    body = response.json()

    run_id = body["run_id"]
    agent_dir = Path(settings.workspace_root) / run_id / "agents"
    role_to_model = {
        "static_analysis_agent": StaticAnalysisReport,
        "analyst_agent": AnalystReport,
        "tb_coder_agent": TestbenchDraft,
        "simulation_reviewer_agent": SimulationEvidence,
        "judge_agent": JudgementReport,
        "fix_agent": FixProposal,
    }

    for file_path in sorted(agent_dir.glob("*.json")):
        payload = json.loads(file_path.read_text(encoding="utf-8"))
        role = payload["contract"].get("role")
        if role not in role_to_model:
            continue
        role_to_model[role](**payload["output"])
