from __future__ import annotations

import re


PORT_RE = re.compile(
    r"\b(input|output|inout)\b\s*(?:reg|wire|logic)?\s*(\[[^\]]+\])?\s*([a-zA-Z_][a-zA-Z0-9_]*)",
    re.MULTILINE,
)
MODULE_RE = re.compile(r"\bmodule\s+([a-zA-Z_][a-zA-Z0-9_]*)")


def extract_module_name(source: str) -> str | None:
    match = MODULE_RE.search(source)
    return match.group(1) if match else None


def extract_module_names(source: str) -> list[str]:
    names: list[str] = []
    for match in MODULE_RE.finditer(source):
        name = match.group(1)
        if name not in names:
            names.append(name)
    return names


def _extract_module_block(source: str, module_name: str | None) -> str:
    if not module_name:
        return source
    pattern = re.compile(
        rf"\bmodule\s+{re.escape(module_name)}\b(?P<body>.*?)(?:\bendmodule\b)",
        re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(source)
    if not match:
        return source
    return match.group(0)


def extract_ports(source: str, module_name: str | None = None) -> list[dict[str, str]]:
    scoped_source = _extract_module_block(source, module_name)
    ports: list[dict[str, str]] = []
    for match in PORT_RE.finditer(scoped_source):
        ports.append(
            {
                "direction": match.group(1),
                "width": (match.group(2) or "").strip(),
                "name": match.group(3),
            }
        )
    return ports
