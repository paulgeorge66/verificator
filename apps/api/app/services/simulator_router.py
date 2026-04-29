from app.domain.enums import SimulatorKind
from app.core.errors import ApiDomainError
from app.services.simulators.iverilog import IcarusAdapter
from app.services.simulators.questa import QuestaAdapter


def get_simulator(kind: SimulatorKind):
    if kind == SimulatorKind.ICARUS:
        return IcarusAdapter()
    if kind == SimulatorKind.QUESTA:
        adapter = QuestaAdapter()
        if not adapter.check_available():
            raise ApiDomainError(
                code="SIMULATOR_UNAVAILABLE",
                message="Requested simulator is not configured.",
                details={"simulator": "questa"},
            )
        return adapter
    raise ApiDomainError(
        code="UNSUPPORTED_SIMULATOR",
        message=f"Unsupported simulator: {kind}",
        details={"simulator": str(kind)},
    )
