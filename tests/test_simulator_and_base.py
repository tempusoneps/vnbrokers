import pytest

from vnbrokers import BaseBroker
from vnbrokers.dnse import Broker as DnseBroker
from vnbrokers.entrade import Broker as EntradeBroker
from vnbrokers.exceptions import BrokerValidationError
from vnbrokers.simulator import Broker as SimulatorBroker


def test_all_brokers_inherit_from_base_broker():
    assert issubclass(DnseBroker, BaseBroker)
    assert issubclass(EntradeBroker, BaseBroker)
    assert issubclass(SimulatorBroker, BaseBroker)


def test_simulator_open_and_close_long_and_short():
    sim = SimulatorBroker("VN30F1M", trading_fee=0.3)
    sim.set_qty(2)

    order = sim.open_long_deal(1250.0)
    assert order == {
        "symbol": "VN30F1M",
        "side": "NB",
        "orderType": "LO",
        "price": 1250.0,
        "quantity": 2,
    }
    assert sim.is_long_open is True
    assert sim.is_short_open is False
    assert sim.opened_qty == 2
    assert sim.has_opened_deal() is True
    assert sim.pull_deal_data()["side"] == "NB"

    assert sim.close_all_open_deal(1255.0) is True
    assert sim.has_opened_deal() is False
    assert sim.profit == 4.7
    assert sim.pull_deal_data() is None
    assert sim.close_all_open_deal(1255.0) is False


def test_simulator_validation():
    with pytest.raises(BrokerValidationError):
        SimulatorBroker("")
    with pytest.raises(BrokerValidationError):
        SimulatorBroker("VN30F1M", trading_fee=-1.0)

    sim = SimulatorBroker("VN30F1M")
    with pytest.raises(BrokerValidationError):
        sim.open_deal("INVALID", 1200.0)
    with pytest.raises(BrokerValidationError):
        sim.cancel_order("")
