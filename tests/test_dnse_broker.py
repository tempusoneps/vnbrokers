from unittest.mock import MagicMock

import pytest
import requests

from vnbrokers.dnse import Broker
from vnbrokers.exceptions import (
    BrokerAuthError,
    BrokerNetworkError,
    BrokerOrderError,
    BrokerValidationError,
)


def _resp(status_code: int = 200, data=None, text: str = "") -> MagicMock:
    r = MagicMock(spec=requests.Response)
    r.status_code = status_code
    if data is not None:
        r.json.return_value = data
        r.content = b"{}"
        r.text = str(data)
    else:
        r.json.side_effect = ValueError("not json")
        r.content = text.encode("utf-8")
        r.text = text
    return r


def _make_broker(session: MagicMock | None = None) -> tuple[Broker, MagicMock]:
    mock_session = session or MagicMock(spec=requests.Session)
    broker = Broker(
        symbol="VN30F1M",
        account_no="00010011111",
        bearer_token="jwt-token",
        trading_token="trade-token",
        timeout=10.0,
        session=mock_session,
    )
    return broker, mock_session


def test_init_validation():
    with pytest.raises(BrokerValidationError):
        Broker("", "acc", "jwt", "trade")
    with pytest.raises(BrokerValidationError):
        Broker("VN30F1M", "acc", "jwt", "trade", timeout=0)


def test_open_long_does_not_mutate_state_on_api_failure():
    broker, session = _make_broker()
    broker.set_qty(2)
    session.request.return_value = _resp(400, {"message": "Insufficient margin"})

    with pytest.raises(BrokerOrderError):
        broker.open_long_deal(1250.5)

    assert broker.is_long_open is False
    assert broker.number_of_stocks == 0
    assert broker.entry_price == 0.0
    assert broker.history == []


def test_open_long_success_and_default_qty():
    broker, session = _make_broker()
    session.request.return_value = _resp(200, {"id": "ord-1"})

    result = broker.open_long_deal(1250.56)

    assert result == {"id": "ord-1"}
    assert broker.is_long_open is True
    assert broker.is_short_open is False
    assert broker.number_of_stocks == 1
    assert broker.entry_price == 1250.56
    _, kwargs = session.request.call_args
    assert kwargs["timeout"] == 10.0
    assert kwargs["headers"]["Content-Type"] == "application/json"
    assert kwargs["headers"]["Trading-Token"] == "trade-token"
    assert kwargs["json"]["price"] == 1250.6
    assert kwargs["json"]["quantity"] == 1


def test_close_long_preserves_state_on_network_error():
    broker, session = _make_broker()
    broker.is_long_open = True
    broker.number_of_stocks = 2
    broker.entry_price = 1250.0
    broker.set_qty(2)
    session.request.side_effect = requests.Timeout("timeout")

    with pytest.raises(BrokerNetworkError):
        broker.close_long_deal(1260.0)

    assert broker.is_long_open is True
    assert broker.number_of_stocks == 2


def test_close_all_open_deal_returns_status():
    broker, session = _make_broker()
    assert broker.close_all_open_deal(1250.0) is False

    broker.is_short_open = True
    broker.number_of_stocks = 3
    broker.entry_price = 1260.0
    session.request.return_value = _resp(200, {"id": "ord-close"})

    assert broker.close_all_open_deal(1250.0) is True
    assert broker.is_short_open is False
    assert broker.number_of_stocks == 0
    assert broker.profit == 9.7


def test_pull_deal_data_filters_symbol_and_resets_when_only_closed_deals():
    broker, session = _make_broker()
    # First pull: OPEN long deal for VN30F1M (while another symbol is also present)
    session.request.return_value = _resp(
        200,
        {
            "data": [
                {
                    "id": 999,
                    "symbol": "VN30F2M",
                    "status": "OPEN",
                    "costPrice": 1300.0,
                    "loanPackageId": 1306,
                    "openQuantity": 5,
                    "modifiedDate": "2026-06-18T02:00:00Z",
                    "side": "NS",
                },
                {
                    "id": 101,
                    "symbol": "VN30F1M",
                    "status": "OPEN",
                    "costPrice": 1255.0,
                    "loanPackageId": 1306,
                    "openQuantity": 2,
                    "modifiedDate": "2026-06-18T02:30:00Z",
                    "side": "NB",
                },
            ]
        },
    )

    deal = broker.pull_deal_data()
    assert deal is not None
    assert broker.deal_id == 101
    assert broker.is_long_open is True
    assert broker.is_short_open is False
    assert broker.number_of_stocks == 2
    assert broker.number_of_deal == 2

    # Second pull: API returns historical CLOSED deals (len > 0, no OPEN deals)
    session.request.return_value = _resp(
        200,
        {
            "data": [
                {
                    "id": 101,
                    "symbol": "VN30F1M",
                    "status": "CLOSED",
                    "costPrice": 1255.0,
                    "loanPackageId": 1306,
                    "openQuantity": 0,
                    "modifiedDate": "2026-06-18T03:00:00Z",
                    "side": "NB",
                }
            ]
        },
    )

    deal_after = broker.pull_deal_data()
    assert deal_after is None
    assert broker.is_long_open is False
    assert broker.is_short_open is False
    assert broker.number_of_stocks == 0
    assert broker.deal_id == 0
    assert broker.number_of_deal == 1


def test_set_risk_reward_validates_and_never_exits():
    broker, session = _make_broker()
    with pytest.raises(BrokerValidationError):
        broker.set_risk_reward()

    broker.deal_id = 42
    broker.entry_price = 1250.0
    broker.set_force_stoploss(1245.0)
    broker.set_take_profit(1262.0)
    session.request.return_value = _resp(200, {"status": "ok"})

    res = broker.set_risk_reward()
    assert res == {"status": "ok"}
    _, kwargs = session.request.call_args
    assert kwargs["json"]["stopLossDeltaPrice"] == 5.0
    assert kwargs["json"]["takeProfitDeltaPrice"] == 12.0


def test_close_all_orders_and_cancel_order_error_handling():
    broker, session = _make_broker()
    session.request.side_effect = [
        _resp(
            200,
            {
                "orders": [
                    {"id": "o1", "orderStatus": "New"},
                    {"id": "o2", "orderStatus": "Filled"},
                ]
            },
        ),
        _resp(200, {"cancelled": True}),
    ]

    cancelled = broker.close_all_orders()
    assert cancelled == ["o1"]

    session.request.side_effect = [_resp(401, {"error": "expired"})]
    with pytest.raises(BrokerAuthError):
        broker.cancel_order("o1")
