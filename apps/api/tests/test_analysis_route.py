from fastapi.testclient import TestClient

from app.main import app


def test_analysis_route_blocks_cleanly_when_llm_disabled_in_tests():
    client = TestClient(app)
    response = client.post(
        "/api/analysis",
        json={
            "source_code": "module m(input logic a, output logic y); assign y = a; endmodule",
            "language": "systemverilog",
            "simulator": "icarus",
            "timeout_sec": 5,
            "include_dirs": [],
            "extra_files": {},
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["overall_label"] == "INCONCLUSIVE"
    assert body["verification_outcome"] == "inconclusive"
    assert body["semantic_service_status"] == "disabled"
    assert any("llm_required_blocked" in item for item in body["timeline"])


def test_analysis_route_validates_empty_source():
    client = TestClient(app)
    response = client.post(
        "/api/analysis",
        json={
            "source_code": "",
            "language": "systemverilog",
            "simulator": "icarus",
            "timeout_sec": 5,
        },
    )

    assert response.status_code == 422
