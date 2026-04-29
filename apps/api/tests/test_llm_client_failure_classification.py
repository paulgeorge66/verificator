from app.services.llm_client import LLMClient


def test_classify_failure_reason_marks_unterminated_string_as_malformed_json():
    reason = LLMClient._classify_failure_reason(
        "Unterminated string starting at: line 2 column 21 (char 22)"
    )
    assert reason == "malformed_json"


def test_classify_failure_reason_keeps_schema_incompatible_priority():
    reason = LLMClient._classify_failure_reason(
        "Invalid schema for response_format: json_schema mismatch"
    )
    assert reason == "schema_incompatible"
