from __future__ import annotations

import json
import os
import time
from typing import Any

from app.core.config import settings


class LLMClient:
    _TERMINAL_FAILURE_REASONS = {"budget_exhausted", "auth_error"}
    _HEALTH_PROBE_CACHE_TTL_SEC = 90
    _HEALTH_PROBE_CACHE_STALE_FALLBACK_SEC = 300
    _health_probe_cache: dict[str, Any] | None = None
    _health_probe_cache_ts: float = 0.0
    _AGENT_POLICY_DEFAULTS = {
        "analyst_agent": {"same_model_retries": 1, "escalation_attempts": 1, "allow_compat_fallback": True},
        "judge_agent": {"same_model_retries": 1, "escalation_attempts": 1, "allow_compat_fallback": True},
        "fix_agent": {"same_model_retries": 1, "escalation_attempts": 1, "allow_compat_fallback": True},
        "critic_agent": {"same_model_retries": 0, "escalation_attempts": 1, "allow_compat_fallback": False},
        "simulation_reviewer_agent": {"same_model_retries": 0, "escalation_attempts": 0, "allow_compat_fallback": False},
    }

    def __init__(self) -> None:
        self._service_unavailable_reason: str | None = None
        if os.getenv("PYTEST_CURRENT_TEST") and os.getenv("VERIFICATOR_LLM_ALLOW_IN_TESTS") != "1":
            self.provider = "disabled-for-tests"
            self.api_key = None
            self.base_url = None
            self._client = None
            return

        self.provider = self._resolve_provider()
        self.api_key = self._resolve_api_key(self.provider)
        self.base_url = self._resolve_base_url(self.provider)
        self._client = None
        if not self.api_key:
            return
        try:
            from openai import OpenAI  # type: ignore

            default_headers: dict[str, str] = {}
            if self.provider == "openrouter":
                default_headers["HTTP-Referer"] = settings.openrouter_app_url
                default_headers["X-Title"] = settings.openrouter_app_name

            kwargs: dict[str, Any] = {
                "api_key": self.api_key,
                "timeout": settings.llm_timeout_sec,
            }
            if self.base_url:
                kwargs["base_url"] = self.base_url
            if default_headers:
                kwargs["default_headers"] = default_headers

            self._client = OpenAI(**kwargs)
        except Exception:
            self._client = None

    @property
    def enabled(self) -> bool:
        return self._client is not None

    @staticmethod
    def _resolve_provider() -> str:
        requested = settings.llm_provider.strip().lower()
        if requested in {"openai", "openrouter"}:
            return requested
        if os.getenv("OPENROUTER_API_KEY"):
            return "openrouter"
        return "openai"

    @staticmethod
    def _resolve_api_key(provider: str) -> str | None:
        if provider == "openai" and settings.llm_base_url:
            if settings.openai_api_key or os.getenv("OPENAI_API_KEY"):
                return settings.openai_api_key or os.getenv("OPENAI_API_KEY")
            return "local-openai-compatible"
        if provider == "openrouter":
            return (
                settings.openrouter_api_key
                or settings.openai_api_key
                or os.getenv("OPENROUTER_API_KEY")
                or os.getenv("OPENAI_API_KEY")
            )
        return settings.openai_api_key or os.getenv("OPENAI_API_KEY")

    @staticmethod
    def _resolve_base_url(provider: str) -> str | None:
        if settings.llm_base_url:
            return settings.llm_base_url
        if provider == "openrouter":
            return settings.openrouter_base_url
        return None

    @staticmethod
    def resolve_model(agent_name: str | None = None) -> str:
        if agent_name:
            agent_key = agent_name.strip().lower()
            mapping: dict[str, str | None] = {
                "analyst_agent": settings.llm_model_analyst,
                "simulation_reviewer_agent": settings.llm_model_simulation_reviewer,
                "judge_agent": settings.llm_model_judge,
                "fix_agent": settings.llm_model_fix,
                "critic_agent": settings.llm_model_critic,
            }
            chosen = mapping.get(agent_key)
            if chosen:
                return chosen
        if settings.llm_model_default:
            return settings.llm_model_default
        return settings.llm_model

    @staticmethod
    def resolve_escalation_model(agent_name: str | None = None) -> str | None:
        if not agent_name:
            return settings.llm_model_structured_fallback
        agent_key = agent_name.strip().lower()
        mapping: dict[str, str | None] = {
            "analyst_agent": settings.llm_model_analyst_escalation,
            "judge_agent": settings.llm_model_judge_escalation,
            "fix_agent": settings.llm_model_fix_escalation,
            "critic_agent": settings.llm_model_critic_escalation,
        }
        resolved = mapping.get(agent_key)
        if resolved:
            return resolved
        return settings.llm_model_structured_fallback

    @staticmethod
    def resolve_max_output_tokens(agent_name: str | None = None) -> int:
        if agent_name:
            agent_key = agent_name.strip().lower()
            mapping: dict[str, int | None] = {
                "analyst_agent": settings.llm_max_output_tokens_analyst,
                "simulation_reviewer_agent": settings.llm_max_output_tokens_simulation_reviewer,
                "judge_agent": settings.llm_max_output_tokens_judge,
                "fix_agent": settings.llm_max_output_tokens_fix,
                "critic_agent": settings.llm_max_output_tokens_critic,
            }
            chosen = mapping.get(agent_key)
            if isinstance(chosen, int) and chosen > 0:
                    return chosen
        return max(256, int(settings.llm_max_output_tokens))

    @staticmethod
    def resolve_temperature(agent_name: str | None = None) -> float:
        def _clamp(value: float) -> float:
            return max(0.0, min(2.0, float(value)))

        if agent_name:
            agent_key = agent_name.strip().lower()
            mapping: dict[str, float | None] = {
                "analyst_agent": settings.llm_temperature_analyst,
                "tb_coder_agent": settings.llm_temperature_tb_coder,
                "simulation_reviewer_agent": settings.llm_temperature_simulation_reviewer,
                "judge_agent": settings.llm_temperature_judge,
                "fix_agent": settings.llm_temperature_fix,
                "critic_agent": settings.llm_temperature_critic,
            }
            chosen = mapping.get(agent_key)
            if chosen is not None:
                return _clamp(chosen)
        return _clamp(settings.llm_temperature)

    @classmethod
    def _base_policy(cls) -> dict[str, int | bool]:
        return {
            "same_model_retries": max(0, int(settings.llm_same_model_retries)),
            "escalation_attempts": max(0, int(settings.llm_escalation_attempts)),
            "allow_compat_fallback": False,
        }

    @classmethod
    def _settings_policy_overrides(cls) -> dict[str, dict[str, Any]]:
        raw = settings.llm_agent_policy_overrides
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except Exception:
            return {}
        if not isinstance(parsed, dict):
            return {}
        result: dict[str, dict[str, Any]] = {}
        for agent_name, value in parsed.items():
            if isinstance(agent_name, str) and isinstance(value, dict):
                result[agent_name.strip().lower()] = value
        return result

    @classmethod
    def _policy_for_agent(cls, agent_name: str | None) -> dict[str, int | bool]:
        base_policy = cls._base_policy()
        if not agent_name:
            return dict(base_policy)
        agent_key = agent_name.strip().lower()
        policy = {**base_policy, **cls._AGENT_POLICY_DEFAULTS.get(agent_key, {})}
        policy.update(cls._settings_policy_overrides().get(agent_key, {}))
        policy["same_model_retries"] = max(0, int(policy.get("same_model_retries", 0)))
        policy["escalation_attempts"] = max(0, int(policy.get("escalation_attempts", 0)))
        policy["allow_compat_fallback"] = bool(policy.get("allow_compat_fallback", False))
        return policy

    @staticmethod
    def _classify_failure_reason(error_text: str | None) -> str:
        lowered = (error_text or "").lower()
        if "invalid schema" in lowered or ("response_format" in lowered and "schema" in lowered):
            return "schema_incompatible"
        if any(
            token in lowered
            for token in (
                "unterminated string",
                "expecting ',' delimiter",
                "expecting property name enclosed in double quotes",
                "invalid \\escape",
                "extra data",
                "jsondecodeerror",
            )
        ):
            return "malformed_json"
        if "402" in lowered or "credits" in lowered or "budget" in lowered or "quota" in lowered:
            return "budget_exhausted"
        if "401" in lowered or "unauthorized" in lowered or "invalid api key" in lowered or "authentication" in lowered:
            return "auth_error"
        if "timeout" in lowered:
            return "timeout"
        if lowered:
            return "provider_error"
        return "structured_output_unavailable"

    def _prompted_json_fallback(
        self,
        *,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        schema: dict[str, Any],
        max_output_tokens: int,
        agent_name: str | None = None,
    ) -> dict[str, Any] | None:
        schema_text = json.dumps(schema, ensure_ascii=False)
        response = self._client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": (
                        "Return valid JSON only. Do not wrap it in markdown.\n"
                        f"Target object name: {schema_name}\n"
                        f"JSON schema to satisfy exactly:\n{schema_text}\n\n"
                        f"{user_prompt}"
                    ),
                },
            ],
            temperature=self.resolve_temperature(agent_name),
            max_tokens=max_output_tokens,
        )
        text = response.choices[0].message.content or ""
        if not text:
            raise RuntimeError("empty_output")
        data = json.loads(text)
        if not isinstance(data, dict):
            raise RuntimeError("non_object_json")
        return data

    def generate_completion(
        self,
        *,
        prompt: str,
        system_prompt: str = "You are a helpful assistant.",
        model_policy: str | None = None,
        max_output_tokens_override: int | None = None,
    ) -> str:
        if not self.enabled:
            return ""
        
        model_name = self.resolve_model(model_policy)
        max_output_tokens = max_output_tokens_override or self.resolve_max_output_tokens(model_policy)
        temperature = self.resolve_temperature(model_policy)
        
        print(f"[LLM] Requesting completion from {model_name} (timeout={settings.llm_timeout_sec}s)...")
        start_time = time.time()
        try:
            response = self._client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                temperature=temperature,
                max_tokens=max_output_tokens,
            )
            duration = time.time() - start_time
            if not response or not response.choices:
                print(f"[LLM] Error: No choices returned from {model_name}")
                return ""
            
            content = response.choices[0].message.content or ""
            print(f"[LLM] Received completion from {model_name} in {duration:.2f}s ({len(content)} chars)")
            return content
        except Exception as exc:
            duration = time.time() - start_time
            print(f"[LLM] Error from {model_name} after {duration:.2f}s: {exc}")
            failure_reason = self._classify_failure_reason(str(exc))
            if failure_reason in self._TERMINAL_FAILURE_REASONS:
                self._service_unavailable_reason = failure_reason
            raise exc

    def generate_structured_with_policy(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        schema: dict[str, Any],
        model: str | None = None,
        agent_name: str | None = None,
        policy_override: dict[str, Any] | None = None,
        max_output_tokens_override: int | None = None,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        if not self.enabled:
            return None, []
        if self._service_unavailable_reason:
            return (
                None,
                [
                    {
                        "agent_name": agent_name or "",
                        "attempt": 0,
                        "model": model or self.resolve_model(agent_name=agent_name),
                        "failure_reason": self._service_unavailable_reason,
                        "structured_output_valid": False,
                        "escalated": False,
                        "transport": "service_short_circuit",
                    }
                ],
            )

        primary_model = model or self.resolve_model(agent_name=agent_name)
        escalation_model = self.resolve_escalation_model(agent_name=agent_name)
        policy = self._policy_for_agent(agent_name)
        if policy_override:
            policy = {**policy, **policy_override}
        if isinstance(max_output_tokens_override, int) and max_output_tokens_override > 0:
            max_output_tokens = max(64, int(max_output_tokens_override))
        else:
            max_output_tokens = self.resolve_max_output_tokens(agent_name=agent_name)
        temperature = self.resolve_temperature(agent_name=agent_name)
        attempts: list[dict[str, Any]] = []

        candidate_models: list[tuple[str, int]] = []
        same_model_retries = int(policy["same_model_retries"])
        escalation_attempts = int(policy["escalation_attempts"])
        allow_compat_fallback = bool(policy["allow_compat_fallback"])

        for _ in range(max(1, same_model_retries + 1)):
            candidate_models.append((primary_model, 0))
        if escalation_model and escalation_model != primary_model and escalation_attempts > 0:
            for _ in range(escalation_attempts):
                candidate_models.append((escalation_model, 1))

        if self.provider == "openrouter" and allow_compat_fallback:
            compat_raw = settings.llm_openrouter_compat_models
            compat_models = [item.strip() for item in compat_raw.split(",") if item.strip()]
            existing = {model_name for model_name, _ in candidate_models}
            for compat_model in compat_models:
                if compat_model not in existing:
                    candidate_models.append((compat_model, 1))
                    existing.add(compat_model)
                    break

        candidate_models = candidate_models[:3]

        attempt_idx = 0
        for model_name, escalation_level in candidate_models:
            attempt_idx += 1
            attempt_record: dict[str, Any] = {
                "agent_name": agent_name or "",
                "attempt": attempt_idx,
                "model": model_name,
                "failure_reason": None,
                "structured_output_valid": False,
                "escalated": escalation_level > 0,
                "transport": "json_schema",
            }
            print(f"[LLM] Attempt {attempt_idx}: Structured completion from {model_name} (agent={agent_name})...")
            start_time = time.time()
            try:
                response = self._client.chat.completions.create(
                    model=model_name,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format={
                        "type": "json_schema",
                        "json_schema": {
                            "name": schema_name,
                            "schema": schema,
                            "strict": True,
                        }
                    },
                    temperature=temperature,
                    max_tokens=max_output_tokens,
                )
                duration = time.time() - start_time
                if not response or not response.choices:
                    print(f"[LLM] Attempt {attempt_idx} failed (no_choices) after {duration:.2f}s")
                    attempt_record["failure_reason"] = "no_choices"
                    attempts.append(attempt_record)
                    continue
                
                text = response.choices[0].message.content or ""
                if not text:
                    print(f"[LLM] Attempt {attempt_idx} failed (empty_output) after {duration:.2f}s")
                    attempt_record["failure_reason"] = "empty_output"
                    attempts.append(attempt_record)
                    continue
                data = json.loads(text)
                if not isinstance(data, dict):
                    print(f"[LLM] Attempt {attempt_idx} failed (non_object_json) after {duration:.2f}s")
                    attempt_record["failure_reason"] = "non_object_json"
                    attempts.append(attempt_record)
                    continue
                print(f"[LLM] Attempt {attempt_idx} succeeded in {duration:.2f}s")
                attempt_record["structured_output_valid"] = True
                attempts.append(attempt_record)
                return data, attempts
            except Exception as exc:
                duration = time.time() - start_time
                print(f"[LLM] Attempt {attempt_idx} failed after {duration:.2f}s: {exc}")
                failure_reason = self._classify_failure_reason(str(exc))
                attempt_record["failure_reason"] = failure_reason
                attempts.append(attempt_record)
                if failure_reason in self._TERMINAL_FAILURE_REASONS:
                    self._service_unavailable_reason = failure_reason
                    break
                if failure_reason in {"schema_incompatible", "malformed_json"}:
                    prompted_attempt = {
                        "agent_name": agent_name or "",
                        "attempt": attempt_idx,
                        "model": model_name,
                        "failure_reason": None,
                        "structured_output_valid": False,
                        "escalated": escalation_level > 0,
                        "transport": "prompted_json",
                    }
                    try:
                        data = self._prompted_json_fallback(
                        model_name=model_name,
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        schema_name=schema_name,
                        schema=schema,
                        max_output_tokens=max_output_tokens,
                        agent_name=agent_name,
                    )
                        prompted_attempt["structured_output_valid"] = True
                        attempts.append(prompted_attempt)
                        return data, attempts
                    except Exception as fallback_exc:
                        prompted_failure = self._classify_failure_reason(str(fallback_exc))
                        prompted_attempt["failure_reason"] = prompted_failure
                        attempts.append(prompted_attempt)
                        if prompted_failure in self._TERMINAL_FAILURE_REASONS:
                            self._service_unavailable_reason = prompted_failure
                            break
                continue
        return None, attempts

    @classmethod
    def _probe_policy_for_agent(cls, agent_name: str) -> dict[str, Any]:
        return {
            "same_model_retries": 0,
            "escalation_attempts": 0,
            "allow_compat_fallback": False,
        }

    @classmethod
    def _effective_attempt_budget(cls, agent_name: str | None = None, *, probe: bool = False) -> int:
        policy = cls._probe_policy_for_agent(agent_name or "") if probe and agent_name else cls._policy_for_agent(agent_name)
        primary_attempts = max(1, int(policy.get("same_model_retries", 0)) + 1)
        escalation_attempts = max(0, int(policy.get("escalation_attempts", 0)))
        return min(3, primary_attempts + escalation_attempts)

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        schema: dict[str, Any],
        model: str | None = None,
        agent_name: str | None = None,
    ) -> dict[str, Any] | None:
        data, _ = self.generate_structured_with_policy(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema_name=schema_name,
            schema=schema,
            model=model,
            agent_name=agent_name,
        )
        return data

    def semantic_health_snapshot(self, *, probe: bool = False) -> dict[str, Any]:
        tracked_agents = ("analyst_agent", "judge_agent", "fix_agent")
        snapshot: dict[str, Any] = {
            "provider": self.provider,
            "enabled": self.enabled,
            "base_url": self.base_url,
            "max_output_tokens": self.resolve_max_output_tokens(),
            "timeout_sec": settings.llm_timeout_sec,
            "service_unavailable_reason": self._service_unavailable_reason,
            "probe_policy": {
                "same_model_retries": 0,
                "escalation_attempts": 0,
                "allow_compat_fallback": False,
                "max_output_tokens_cap": 256,
            },
            "agents": {
                agent_name: {
                    "model": self.resolve_model(agent_name),
                    "escalation_model": self.resolve_escalation_model(agent_name),
                    "max_output_tokens": self.resolve_max_output_tokens(agent_name),
                    "policy": self._policy_for_agent(agent_name),
                    "attempt_budget": self._effective_attempt_budget(agent_name),
                    "estimated_worst_case_seconds": self._effective_attempt_budget(agent_name) * settings.llm_timeout_sec,
                }
                for agent_name in tracked_agents
            },
            "probe_ran": probe,
        }
        if not probe or not self.enabled:
            if not self.enabled:
                snapshot["status"] = "disabled"
                snapshot["status_message"] = "Semantic services are disabled; runs will use deterministic infrastructure only."
                snapshot["recommended_action"] = "Provide a valid API key to restore semantic design-intent, judge, and repair guidance."
            elif self._service_unavailable_reason:
                snapshot["status"] = "degraded"
                snapshot["probe_results"] = {}
                snapshot["status_message"] = f"Semantic services are currently degraded ({self._service_unavailable_reason})."
                snapshot["recommended_action"] = "Retry later or switch provider/model settings before depending on auto-repair."
            else:
                snapshot["status"] = "ready"
                snapshot["status_message"] = "Semantic services are configured and appear ready for live runs."
                snapshot["recommended_action"] = "Start repair normally."
            return snapshot

        now = time.time()
        if (
            self.__class__._health_probe_cache is not None
            and now - self.__class__._health_probe_cache_ts <= self._HEALTH_PROBE_CACHE_TTL_SEC
        ):
            cached = dict(self.__class__._health_probe_cache)
            cached["probe_ran"] = True
            cached["status_message"] = cached.get("status_message") or "Using a recent semantic health probe snapshot."
            return cached

        # Use minimal inline schemas for health probing to avoid circular imports
        probe_results: dict[str, Any] = {}
        probe_configs = [
            ("analyst_agent", "{\"type\":\"object\",\"properties\":{\"summary\":{\"type\":\"string\"}},\"required\":[\"summary\"]}", "Respond with a JSON object containing a summary string."),
            ("judge_agent", "{\"type\":\"object\",\"properties\":{\"verdict\":{\"type\":\"string\"}},\"required\":[\"verdict\"]}", "Respond with a JSON object containing a verdict string.")
        ]

        for agent_name, schema_json, user_prompt in probe_configs:
            schema = json.loads(schema_json)
            data, attempts = self.generate_structured_with_policy(
                system_prompt="Return strict JSON only.",
                user_prompt=user_prompt,
                schema_name=f"{agent_name}_probe",
                schema=schema,
                agent_name=agent_name,
                policy_override=self._probe_policy_for_agent(agent_name),
                max_output_tokens_override=256,
            )
            probe_results[agent_name] = {
                "available": data is not None,
                "attempts": attempts,
                "last_failure_reason": next(
                    (attempt.get("failure_reason") for attempt in reversed(attempts) if attempt.get("failure_reason")),
                    None,
                ),
            }
        snapshot["status"] = "ready" if all(item["available"] for item in probe_results.values()) else "degraded"
        snapshot["probe_results"] = probe_results
        if snapshot["status"] == "degraded" and not self._service_unavailable_reason:
            snapshot["service_unavailable_reason"] = next(
                (
                    item["last_failure_reason"]
                    for item in probe_results.values()
                    if item.get("last_failure_reason")
                ),
                None,
            )
        if (
            snapshot["status"] == "degraded"
            and snapshot.get("service_unavailable_reason") == "provider_error"
            and self.__class__._health_probe_cache is not None
            and now - self.__class__._health_probe_cache_ts <= self._HEALTH_PROBE_CACHE_STALE_FALLBACK_SEC
        ):
            cached = dict(self.__class__._health_probe_cache)
            cached["probe_ran"] = True
            cached["status_message"] = "Using the most recent successful semantic probe after a transient provider error."
            cached["recommended_action"] = "Start repair normally. If semantic behavior still looks unstable, retry later or switch providers/models."
            cached["probe_results"] = probe_results
            return cached
        if snapshot["status"] == "ready":
            snapshot["status_message"] = "Semantic services responded to the live probe."
            snapshot["recommended_action"] = "Start repair normally."
            self.__class__._health_probe_cache = dict(snapshot)
            self.__class__._health_probe_cache_ts = now
        else:
            reason = snapshot.get("service_unavailable_reason") or "provider_error"
            if reason == "schema_incompatible":
                snapshot["status_message"] = "Semantic services are reachable, but strict structured output is currently incompatible."
                snapshot["recommended_action"] = "Retry with compatibility fallback or switch to a provider/model that accepts the current schema."
            elif reason == "budget_exhausted":
                snapshot["status_message"] = "Semantic services are reachable, but the current provider budget is exhausted."
                snapshot["recommended_action"] = "Retry after replenishing provider credits or switch to another configured provider."
            elif reason == "auth_error":
                snapshot["status_message"] = "Semantic services rejected authentication."
                snapshot["recommended_action"] = "Check the configured API key and provider selection before rerunning repair."
            else:
                snapshot["status_message"] = "Semantic services are degraded and may not produce reliable intent, judge, or fix outputs."
                snapshot["recommended_action"] = "Retry later or switch providers/models before relying on auto-repair."
        return snapshot
