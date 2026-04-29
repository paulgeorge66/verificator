from enum import Enum


class Severity(str, Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Verdict(str, Enum):
    COMPILE_ERROR = "compile_error"
    TB_ERROR = "tb_error"
    DUT_BUG = "dut_bug"
    INCONCLUSIVE = "inconclusive"


class ExecutionStatus(str, Enum):
    COMPILE_FAILED = "compile_failed"
    SIM_FAILED = "sim_failed"
    SIM_PASSED = "sim_passed"


class FunctionalStatus(str, Enum):
    FAILED = "failed"
    UNKNOWN = "unknown"
    PASSED = "passed"


class QualityLevel(str, Enum):
    CLEAN = "clean"
    MINOR_NIT = "minor_nit"
    MAJOR_RISK = "major_risk"
    BLOCKING_DEFECT = "blocking_defect"


class RootCause(str, Enum):
    DUT_BUG = "dut_bug"
    TB_BUG = "tb_bug"
    SPEC_GAP = "spec_gap"
    LINT_NIT = "lint_nit"
    STYLE_NIT = "style_nit"
    NO_ISSUE = "no_issue"
    INCONCLUSIVE = "inconclusive"


class OverallLabel(str, Enum):
    PASS_CLEAN = "PASS_CLEAN"
    PASS_WITH_NITS = "PASS_WITH_NITS"
    PASS_WITH_RISK = "PASS_WITH_RISK"
    FAIL_DUT = "FAIL_DUT"
    FAIL_TB = "FAIL_TB"
    FAIL_COMPILE = "FAIL_COMPILE"
    INCONCLUSIVE = "INCONCLUSIVE"


class AgentRole(str, Enum):
    COORDINATOR = "coordinator_agent"
    STATIC_ANALYSIS = "static_analysis_agent"
    ANALYST = "analyst_agent"
    TB_CODER = "tb_coder_agent"
    SIMULATION_REVIEWER = "simulation_reviewer_agent"
    JUDGE = "judge_agent"
    FIX = "fix_agent"
    CRITIC = "critic_agent"


class AgentExecutionStatus(str, Enum):
    SUCCESS = "success"
    UNAVAILABLE = "unavailable"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class SimulatorKind(str, Enum):
    ICARUS = "icarus"
    QUESTA = "questa"


class RepairStage(str, Enum):
    COMPILE_REPAIR = "compile_repair"
    TB_REPAIR = "tb_repair"
    FUNCTIONAL_REPAIR = "functional_repair"
    STYLE_CLEANUP = "style_cleanup"
    DONE = "done"
    BLOCKED = "blocked"


class ProposalStatus(str, Enum):
    PENDING_CONFIRMATION = "pending_confirmation"
    APPROVED = "approved"
    REJECTED = "rejected"
    APPLIED = "applied"
    SUPERSEDED = "superseded"


class RepairTarget(str, Enum):
    DUT = "dut"
    TB = "tb"
    STYLE = "style"


class RepairSessionStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    BLOCKED = "blocked"


class StageExecutionStatus(str, Enum):
    RUNNING = "running"
    PENDING_CONFIRMATION = "pending_confirmation"
    READY_TO_CONTINUE = "ready_to_continue"
    COMPLETED = "completed"
    BLOCKED = "blocked"
