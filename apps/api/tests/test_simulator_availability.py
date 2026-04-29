from app.core.errors import ApiDomainError
from app.services.simulator_router import get_simulator


def test_icarus_simulator_is_registered():
    simulator = get_simulator("icarus")

    assert simulator.name == "icarus"


def test_unknown_simulator_is_rejected():
    try:
        get_simulator("not-a-simulator")
    except ApiDomainError as exc:
        assert "Unsupported simulator" in str(exc)
        assert exc.code == "UNSUPPORTED_SIMULATOR"
    else:
        raise AssertionError("unsupported simulator should raise ApiDomainError")
