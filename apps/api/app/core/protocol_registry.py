from __future__ import annotations

from typing import Any, TypedDict


class ProtocolDefinition(TypedDict):
    kind: str
    display_name: str
    expectation: str
    keywords: list[str]
    fix_principles: list[str]
    checker_logic_hint: str


PROTOCOL_REGISTRY: dict[str, ProtocolDefinition] = {
    "counter_increment": {
        "kind": "counter_increment",
        "display_name": "Counter",
        "expectation": "increment_by_one",
        "keywords": ["count", "counter", "increment", "plus one"],
        "fix_principles": [
            "increment by exactly one on each qualifying update",
            "avoid double-stepping or skipping counts",
            "ensure threshold comparisons use the intended terminal value"
        ],
        "checker_logic_hint": "Verify count increments only when guard/enable is active and resets to zero."
    },
    "ready_valid_hold": {
        "kind": "ready_valid_hold",
        "display_name": "Ready/Valid Handshake",
        "expectation": "hold_until_ready",
        "keywords": ["valid", "ready", "handshake", "backpressure", "stall"],
        "fix_principles": [
            "preserve valid asserted and keep payload stable while ready is low",
            "only advance to a new beat when a successful handshake (valid & ready) occurs",
            "ensure no beat is lost or duplicated during backpressure release"
        ],
        "checker_logic_hint": "Inject backpressure (ready=0) and verify valid/data remain stable until ready=1."
    },
    "reset_behavior": {
        "kind": "reset_behavior",
        "display_name": "Reset Logic",
        "expectation": "clear_to_zero",
        "keywords": ["reset", "clear", "initialize", "areset", "rst"],
        "fix_principles": [
            "drive state to reset value under reset guard",
            "ensure reset path is prioritized over normal operation",
            "avoid stale values immediately after reset release"
        ],
        "checker_logic_hint": "Assert reset and verify all registered outputs reach their defined reset state."
    },
    "backpressure_release": {
        "kind": "backpressure_release",
        "display_name": "Backpressure Release",
        "expectation": "assert_until_ready_then_release",
        "keywords": ["stall", "wait", "hold", "backpressure"],
        "fix_principles": [
            "assert stall when trigger is active and guard is low",
            "release stall promptly once the downstream ready rises"
        ],
        "checker_logic_hint": "Monitor stall signal relative to downstream ready and upstream request."
    },
    "register_hold": {
        "kind": "register_hold",
        "display_name": "Register Enable/Hold",
        "expectation": "hold_when_guard_low_update_when_high",
        "keywords": ["enable", "write enable", "we", "load", "gate"],
        "fix_principles": [
            "keep register stable when enable/guard is low",
            "update from source exactly once when enable/guard is high"
        ],
        "checker_logic_hint": "Toggle enable and verify register only updates on the active clock edge when enabled."
    },
    "fsm_transition": {
        "kind": "fsm_transition",
        "display_name": "FSM Transition",
        "expectation": "transition_within_window",
        "keywords": ["state", "fsm", "transition", "next state", "machine"],
        "fix_principles": [
            "allow transition from current state to next state when guard is satisfied",
            "avoid disturbing unrelated states or illegal transitions"
        ],
        "checker_logic_hint": "Sequence inputs to trigger specific state transitions and verify target state is reached."
    },
    "passthrough": {
        "kind": "passthrough",
        "display_name": "Data Passthrough",
        "expectation": "mirror_input",
        "keywords": ["pass", "through", "buffer", "mirror"],
        "fix_principles": [
            "keep output functionally aligned with input",
            "avoid unintended registered delay or modification of data"
        ],
        "checker_logic_hint": "Drive input with random patterns and verify output matches after expected latency."
    }
}


def get_protocol(kind: str) -> ProtocolDefinition | None:
    return PROTOCOL_REGISTRY.get(kind)


def get_all_kinds() -> list[str]:
    return list(PROTOCOL_REGISTRY.keys())


def get_principles(kind: str) -> list[str]:
    proto = get_protocol(kind)
    return proto["fix_principles"] if proto else []
