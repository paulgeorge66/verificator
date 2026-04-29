import pytest

from app.domain.models import AnalysisRequest


def test_analysis_request_valid():
    model = AnalysisRequest(
        source_code="module m; endmodule",
        language="systemverilog",
        simulator="icarus",
        timeout_sec=8,
    )
    assert model.timeout_sec == 8


def test_analysis_request_rejects_blank_source():
    with pytest.raises(ValueError):
        AnalysisRequest(source_code=" ", language="systemverilog", simulator="icarus")
