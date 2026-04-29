from __future__ import annotations

import re

from app.domain.enums import Severity
from app.domain.models import Finding


ALWAYS_BLOCK_RE = re.compile(r"\balways\s*@\s*\(([^)]*)\)")
ASSIGN_RE = re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*=")
CASE_RE = re.compile(r"\bcase\b")
CASE_BLOCK_RE = re.compile(r"\bcase\s*\([^)]*\)([\s\S]*?)\bendcase\b", re.MULTILINE)
CASE_LABEL_RE = re.compile(r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*:\s*begin\b", re.MULTILINE)


def _extract_branch_body(case_block: str, label: str) -> str:
    branch_re = re.compile(rf"\b{label}\s*:\s*begin([\s\S]*?)\bend\b", re.MULTILINE)
    m = branch_re.search(case_block)
    return m.group(1) if m else ""


def _collect_output_regs(source: str) -> set[str]:
    regs: set[str] = set()
    for raw_line in source.splitlines():
        line = raw_line.split("//", 1)[0]
        if "output" not in line or "reg" not in line:
            continue
        cleaned = re.sub(r"\[[^\]]+\]", " ", line)
        cleaned = cleaned.replace(",", " ")
        tokens = cleaned.split()
        if "output" not in tokens or "reg" not in tokens:
            continue
        try:
            reg_idx = tokens.index("reg")
        except ValueError:
            continue
        if reg_idx + 1 < len(tokens):
            candidate = tokens[reg_idx + 1]
            if re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", candidate):
                regs.add(candidate)
    return regs


def _find_seq_block_ranges(lines: list[str]) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        m = ALWAYS_BLOCK_RE.search(line)
        if not m:
            idx += 1
            continue
        sensitivity = m.group(1).lower()
        if "posedge" not in sensitivity and "negedge" not in sensitivity and "always_ff" not in line:
            idx += 1
            continue
        begin_depth = 0
        start = idx
        end = idx
        for j in range(idx, len(lines)):
            begin_depth += lines[j].count("begin")
            begin_depth -= lines[j].count("end")
            end = j
            if begin_depth <= 0 and j > idx:
                break
        ranges.append((start, end))
        idx = end + 1
    return ranges


def _detect_unused_signals(source: str) -> list[Finding]:
    findings: list[Finding] = []
    # Simplified regex to find declarations of wire, reg, logic
    decl_pattern = re.compile(r"\b(wire|reg|logic)\s+(?:\[[^\]]+\]\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\b")
    
    # Remove comments for cleaner search
    clean_source = re.sub(r"//.*", "", source)
    clean_source = re.sub(r"/\*[\s\S]*?\*/", "", clean_source)
    
    declarations = decl_pattern.findall(clean_source)
    for kind, name in declarations:
        # Check if the name appears elsewhere in the code (not just the declaration)
        # We look for the word boundary to avoid partial matches
        occurrences = len(re.findall(rf"\b{name}\b", clean_source))
        if occurrences <= 1:
            findings.append(
                Finding(
                    id=f"static-unused-signal-{name}",
                    stage="style",
                    severity=Severity.LOW,
                    title="Unused signal declaration",
                    detail=f"Signal `{name}` is declared as `{kind}` but never used in the logic.",
                )
            )
    return findings


def run_basic_rules(source: str) -> list[Finding]:
    findings: list[Finding] = []
    
    # New: Detect unused signals
    findings.extend(_detect_unused_signals(source))
    
    lines = source.splitlines()
    output_regs = _collect_output_regs(source)

    # Rule 1: Blocking assignment check scoped only to sequential always blocks.
    for start, end in _find_seq_block_ranges(lines):
        for idx in range(start, end + 1):
            line = lines[idx]
            stripped = line.strip()
            if "<=" in stripped or "==" in stripped or "!=" in stripped:
                continue
            if stripped.startswith("//"):
                continue
            if ASSIGN_RE.search(stripped):
                findings.append(
                    Finding(
                        id=f"static-blocking-seq-{idx + 1}",
                        stage="static",
                        severity=Severity.MEDIUM,
                        title="Possible blocking assignment in sequential logic",
                        detail="Found '=' inside edge-triggered always block; consider non-blocking '<='.",
                        line=idx + 1,
                    )
                )
                break
        if any(f.id.startswith("static-blocking-seq-") for f in findings):
            break

    # Rule 2: missing default in case.
    if CASE_RE.search(source) and "default" not in source:
        findings.append(
            Finding(
                id="static-case-default",
                stage="static",
                severity=Severity.LOW,
                title="Case statement without default",
                detail="Potential latch or unexpected X-propagation due to missing default branch.",
            )
        )

    # Rule 3/4: combinational assignment completeness + handshake timing intent.
    if "always @(*)" in source or "always @ *" in source:
        case_m = CASE_BLOCK_RE.search(source)
        case_body = case_m.group(1) if case_m else ""
        labels = [m.group(1) for m in CASE_LABEL_RE.finditer(case_body) if m.group(1) != "default"]
        pre_case_text = source[: case_m.start()] if case_m else source

        assigned_regs = {
            name
            for name in output_regs
            if re.search(rf"\b{name}\s*=", source)
        }
        for reg in sorted(assigned_regs):
            has_global_default = re.search(rf"\b{reg}\s*=", pre_case_text) is not None
            assigned_labels = [
                label for label in labels if re.search(rf"\b{reg}\s*=", _extract_branch_body(case_body, label))
            ]
            default_body = _extract_branch_body(case_body, "default")
            has_default_assignment = re.search(rf"\b{reg}\s*=", default_body) is not None
            needs_complete_coverage = bool(labels) and len(assigned_labels) != len(labels)
            if not has_global_default and needs_complete_coverage and not has_default_assignment:
                findings.append(
                    Finding(
                        id=f"static-incomplete-comb-{reg}",
                        stage="static",
                        severity=Severity.HIGH if reg in {"shake_valid", "shake_data_out"} else Severity.MEDIUM,
                        title="Incomplete combinational assignment may infer latch/X",
                        detail=f"Signal `{reg}` is assigned in combinational logic without complete default/state coverage.",
                    )
                )

        handshake_tokens = ["shake_ready", "shake_valid", "hready", "htrans", "hwrite"]
        if any(token in source for token in handshake_tokens) and assigned_regs:
            findings.append(
                Finding(
                    id="static-handshake-comb-intent",
                    stage="static",
                    severity=Severity.MEDIUM,
                    title="Handshake control/data driven from combinational path",
                    detail="ready/valid-style outputs are controlled in combinational logic; verify timing intent and glitch safety.",
                )
            )

    return findings
