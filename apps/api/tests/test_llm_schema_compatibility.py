from __future__ import annotations

from app.services.agents.analyst_agent import build_analyst_schema
from app.services.agents.judge_agent import build_judge_schema


def _assert_strict_object_schema(schema: dict) -> None:
    if not isinstance(schema, dict):
        return
    if schema.get("type") == "object":
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        assert set(required).issubset(set(properties.keys()))
        if "additionalProperties" in schema:
            assert schema["additionalProperties"] is False
        for child in properties.values():
            _assert_strict_object_schema(child)
    if schema.get("type") == "array":
        _assert_strict_object_schema(schema.get("items", {}))


def test_analyst_schema_requires_all_object_properties() -> None:
    _assert_strict_object_schema(build_analyst_schema())


def test_judge_schema_requires_all_object_properties() -> None:
    _assert_strict_object_schema(build_judge_schema())
