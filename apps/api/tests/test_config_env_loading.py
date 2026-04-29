from pathlib import Path

from app.core.config import DEFAULT_ENV_FILES, Settings


def test_default_env_files_cover_api_and_repo_root():
    resolved = [path.resolve() for path in DEFAULT_ENV_FILES]
    assert any(path.name == ".env" and path.parent.name == "api" for path in resolved)
    assert any(path.name == ".env" and path.parent.name == "verificator" for path in resolved)


def test_repo_root_env_can_override_api_env(tmp_path: Path):
    api_env = tmp_path / "api.env"
    repo_env = tmp_path / "root.env"
    api_env.write_text("VERIFICATOR_LLM_PROVIDER=openrouter\n", encoding="utf-8")
    repo_env.write_text("VERIFICATOR_LLM_PROVIDER=openai\n", encoding="utf-8")

    loaded = Settings(_env_file=(api_env, repo_env))

    assert loaded.llm_provider == "openai"
