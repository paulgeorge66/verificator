from app.domain.models import AnalysisRequest


def test_analysis_request_accepts_extra_files_and_include_dirs():
    request = AnalysisRequest(
        source_code="`include \"defs.svh\"\nmodule m(output logic y); assign y = `ONE; endmodule",
        language="systemverilog",
        simulator="icarus",
        timeout_sec=5,
        include_dirs=["inc"],
        extra_files={"inc/defs.svh": "`define ONE 1'b1\n"},
    )

    assert request.include_dirs == ["inc"]
    assert request.extra_files == {"inc/defs.svh": "`define ONE 1'b1\n"}
