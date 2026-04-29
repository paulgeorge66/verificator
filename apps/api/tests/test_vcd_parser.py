from pathlib import Path

from app.core.config import settings
from app.services.review.vcd_parser import parse_vcd_summary


def test_parse_vcd_summary():
    tmp_root = Path(settings.workspace_root) / "test_vcd_parser"
    tmp_root.mkdir(parents=True, exist_ok=True)
    vcd = tmp_root / "wave.vcd"
    vcd.write_text(
        """$timescale 1ns $end
$scope module tb $end
$var wire 1 ! clk $end
$var wire 1 " done $end
$upscope $end
$enddefinitions $end
#0
0!
0"
#10
1!
#20
0!
1"
""",
        encoding="utf-8",
    )
    summary = parse_vcd_summary(vcd)
    assert summary is not None
    assert summary.signal_count == 2
    assert summary.end_time == 20
    assert any(signal.name == "clk" for signal in summary.signals)
