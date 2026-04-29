from app.core.config import settings
from app.services.llm_client import LLMClient


def test_resolve_model_prefers_agent_specific_mapping():
    old_default = settings.llm_model_default
    old_analyst = settings.llm_model_analyst
    try:
        settings.llm_model_default = "google/gemini-3-flash-preview"
        settings.llm_model_analyst = "google/gemini-3.1-flash-lite"
        assert LLMClient.resolve_model("analyst_agent") == "google/gemini-3.1-flash-lite"
    finally:
        settings.llm_model_default = old_default
        settings.llm_model_analyst = old_analyst


def test_resolve_model_falls_back_to_default_then_legacy():
    old_default = settings.llm_model_default
    old_legacy = settings.llm_model
    try:
        settings.llm_model_default = "google/gemini-3-flash-preview"
        settings.llm_model = "google/gemini-legacy"
        assert LLMClient.resolve_model("unknown_agent") == "google/gemini-3-flash-preview"

        settings.llm_model_default = ""
        assert LLMClient.resolve_model("unknown_agent") == "google/gemini-legacy"
    finally:
        settings.llm_model_default = old_default
        settings.llm_model = old_legacy


def test_resolve_escalation_model_prefers_agent_specific_mapping():
    old_fallback = settings.llm_model_structured_fallback
    old_analyst_escalation = settings.llm_model_analyst_escalation
    try:
        settings.llm_model_structured_fallback = "openai/gpt-5.3-codex"
        settings.llm_model_analyst_escalation = "openai/gpt-5.3-codex"
        assert LLMClient.resolve_escalation_model("analyst_agent") == "openai/gpt-5.3-codex"
    finally:
        settings.llm_model_structured_fallback = old_fallback
        settings.llm_model_analyst_escalation = old_analyst_escalation


def test_resolve_max_output_tokens_uses_agent_override_when_set():
    old_global = settings.llm_max_output_tokens
    old_analyst = settings.llm_max_output_tokens_analyst
    try:
        settings.llm_max_output_tokens = 2048
        settings.llm_max_output_tokens_analyst = 1337
        assert LLMClient.resolve_max_output_tokens("analyst_agent") == 1337
    finally:
        settings.llm_max_output_tokens = old_global
        settings.llm_max_output_tokens_analyst = old_analyst


def test_policy_override_can_disable_compat_fallback_for_analyst():
    old_overrides = settings.llm_agent_policy_overrides
    try:
        settings.llm_agent_policy_overrides = '{"analyst_agent":{"same_model_retries":0,"escalation_attempts":1,"allow_compat_fallback":false}}'
        policy = LLMClient._policy_for_agent("analyst_agent")
        assert policy["same_model_retries"] == 0
        assert policy["escalation_attempts"] == 1
        assert policy["allow_compat_fallback"] is False
    finally:
        settings.llm_agent_policy_overrides = old_overrides


def test_effective_attempt_budget_matches_policy_configuration():
    old_retries = settings.llm_same_model_retries
    old_escalation = settings.llm_escalation_attempts
    old_overrides = settings.llm_agent_policy_overrides
    try:
        settings.llm_same_model_retries = 1
        settings.llm_escalation_attempts = 1
        settings.llm_agent_policy_overrides = '{"analyst_agent":{"same_model_retries":1,"escalation_attempts":1}}'
        assert LLMClient._effective_attempt_budget("analyst_agent") == 3
    finally:
        settings.llm_same_model_retries = old_retries
        settings.llm_escalation_attempts = old_escalation
        settings.llm_agent_policy_overrides = old_overrides
