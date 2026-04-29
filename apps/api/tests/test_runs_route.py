import sqlite3

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app


def test_runs_list_and_detail():
    db_path = settings.run_db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS runs (
              run_id TEXT PRIMARY KEY,
              created_at TEXT NOT NULL,
              verdict TEXT NOT NULL,
              simulator TEXT NOT NULL,
              summary TEXT NOT NULL,
              payload_json TEXT NOT NULL
            )
            """
        )
        conn.execute("DELETE FROM runs")

    client = TestClient(app)
    payload = {
        "source_code": "module m(input logic a, output logic y); assign y=a; endmodule",
        "language": "systemverilog",
        "simulator": "icarus",
        "timeout_sec": 5,
        "include_dirs": [],
        "extra_files": {},
    }
    response = client.post("/api/analysis", json=payload)
    assert response.status_code == 200
    run_id = response.json()["run_id"]

    list_response = client.get("/api/runs")
    assert list_response.status_code == 200
    runs = list_response.json()
    assert any(item["run_id"] == run_id for item in runs)

    detail_response = client.get(f"/api/runs/{run_id}")
    assert detail_response.status_code == 200
    assert detail_response.json()["run_id"] == run_id

    delete_response = client.delete(f"/api/runs/{run_id}")
    assert delete_response.status_code == 204

    detail_after_delete = client.get(f"/api/runs/{run_id}")
    assert detail_after_delete.status_code == 404
