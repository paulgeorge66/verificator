from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ENV_EXAMPLE = ROOT / "apps" / "api" / ".env.example"


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def test_env_example_documents_supported_provider_keys():
    values = _parse_env_file(ENV_EXAMPLE)

    assert values["VERIFICATOR_LLM_PROVIDER"] == "auto"
    assert "VERIFICATOR_OPENAI_API_KEY" in values
    assert "VERIFICATOR_OPENROUTER_API_KEY" in values
    assert values["VERIFICATOR_OPENROUTER_BASE_URL"].startswith("https://")


def test_env_example_keeps_runtime_state_under_runs_directory():
    values = _parse_env_file(ENV_EXAMPLE)

    assert values["VERIFICATOR_WORKSPACE_ROOT"] == ".runs"
    assert values["VERIFICATOR_RUN_DB_PATH"] == ".runs/runs.db"


def test_env_example_uses_current_model_routing_defaults():
    values = _parse_env_file(ENV_EXAMPLE)

    assert values["VERIFICATOR_LLM_MODEL_DEFAULT"] == "google/gemini-3-flash-preview"
    assert values["VERIFICATOR_LLM_MODEL_ANALYST"] == "google/gemini-3-flash-preview"
    assert values["VERIFICATOR_LLM_MODEL_JUDGE"] == "google/gemini-3-flash-preview"
    assert values["VERIFICATOR_LLM_MODEL_CRITIC"] == "google/gemini-3-flash-preview"
    assert values["VERIFICATOR_LLM_MODEL_SIMULATION_REVIEWER"] == "google/gemini-3.1-flash-lite"
    assert values["VERIFICATOR_LLM_MODEL_FIX"] == "openai/gpt-5.3-codex"
    assert values["VERIFICATOR_LLM_MODEL_STRUCTURED_FALLBACK"] == "openai/gpt-5.3-codex"
