from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


API_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_ENV_FILES = (API_ROOT / ".env", REPO_ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VERIFICATOR_",
        env_file=tuple(str(path) for path in DEFAULT_ENV_FILES),
        extra="ignore",
    )

    app_name: str = "Verificator API"
    api_prefix: str = "/api"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    workspace_root: Path = Path(".runs")
    run_db_path: Path = Path(".runs/runs.db")
    default_timeout_sec: int = 8
    max_timeout_sec: int = 30
    iverilog_cmd: str = "iverilog"
    vvp_cmd: str = "vvp"
    llm_provider: str = "auto"  # auto | openai | openrouter
    llm_model: str = "google/gemini-3-flash-preview"  # fallback when no default is set
    llm_model_default: str = "google/gemini-3-flash-preview"
    llm_model_analyst: str | None = "google/gemini-3-flash-preview"
    llm_model_analyst_escalation: str | None = "openai/gpt-5.3-codex"
    llm_model_simulation_reviewer: str | None = "google/gemini-3.1-flash-lite"
    llm_model_judge: str | None = "google/gemini-3-flash-preview"
    llm_model_judge_escalation: str | None = "openai/gpt-5.3-codex"
    llm_model_fix: str | None = "openai/gpt-5.3-codex"
    llm_model_fix_escalation: str | None = "openai/gpt-5.3-codex"
    llm_model_critic: str | None = "google/gemini-3-flash-preview"
    llm_model_critic_escalation: str | None = "openai/gpt-5.3-codex"
    llm_model_structured_fallback: str | None = "openai/gpt-5.3-codex"
    llm_openrouter_compat_models: str = "google/gemini-3-flash-preview"
    llm_same_model_retries: int = 1
    llm_escalation_attempts: int = 1
    llm_agent_policy_overrides: str | None = None
    llm_timeout_sec: int = 20
    llm_temperature: float = 0.2
    llm_temperature_analyst: float | None = 0.2
    llm_temperature_tb_coder: float | None = 0.3
    llm_temperature_simulation_reviewer: float | None = 0.0
    llm_temperature_judge: float | None = 0.1
    llm_temperature_fix: float | None = 0.2
    llm_temperature_critic: float | None = 0.1
    llm_max_output_tokens: int = 2048
    llm_max_output_tokens_analyst: int | None = 1600
    llm_max_output_tokens_simulation_reviewer: int | None = 1200
    llm_max_output_tokens_judge: int | None = 1200
    llm_max_output_tokens_fix: int | None = 4096
    llm_max_output_tokens_critic: int | None = 1200
    llm_base_url: str | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_app_url: str = "http://localhost:5173"
    openrouter_app_name: str = "Verificator"
    openai_api_key: str | None = None
    openrouter_api_key: str | None = None


settings = Settings()
