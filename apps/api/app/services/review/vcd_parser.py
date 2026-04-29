from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re


@dataclass
class VcdSignalSummary:
    identifier: str
    name: str
    width: int
    transitions: int


@dataclass
class VcdSummary:
    timescale: str
    end_time: int
    signal_count: int
    signals: list[VcdSignalSummary]


def parse_vcd_summary(vcd_path: Path) -> VcdSummary | None:
    if not vcd_path.exists():
        return None

    timescale = "unknown"
    signals: dict[str, VcdSignalSummary] = {}
    end_time = 0
    current_time = 0

    var_re = re.compile(r"\$var\s+\w+\s+(\d+)\s+(\S+)\s+(\S+)")
    timescale_re = re.compile(r"\$timescale\s+(\S+)\s+\$end")

    for raw_line in vcd_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line:
            continue

        ts_match = timescale_re.search(line)
        if ts_match:
            timescale = ts_match.group(1)
            continue

        var_match = var_re.match(line)
        if var_match:
            width = int(var_match.group(1))
            identifier = var_match.group(2)
            name = var_match.group(3)
            signals[identifier] = VcdSignalSummary(
                identifier=identifier, name=name, width=width, transitions=0
            )
            continue

        if line.startswith("#"):
            try:
                current_time = int(line[1:])
                end_time = max(end_time, current_time)
            except ValueError:
                pass
            continue

        if line[0] in {"0", "1", "x", "X", "z", "Z"} and len(line) > 1:
            identifier = line[1:]
            if identifier in signals:
                signals[identifier].transitions += 1
            continue

        if line.startswith("b"):
            parts = line.split()
            if len(parts) == 2 and parts[1] in signals:
                signals[parts[1]].transitions += 1

    ordered = sorted(signals.values(), key=lambda item: item.transitions, reverse=True)
    return VcdSummary(
        timescale=timescale,
        end_time=end_time,
        signal_count=len(signals),
        signals=ordered[:20],
    )
