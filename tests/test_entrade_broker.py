from unittest.mock import MagicMock

import pytest
import requests

from vnbrokers.entrade import Broker
from vnbrokers.exceptions import (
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
        investor_id="inv-100",
        investor_account_id="acc-200",
        bearer_token="entrade-jwt",
        timeout=12.0,
        session=mock_session,
    )
    return broker, mock_session


def test_open_long_propagates_error_and_does_not_mutate_state():
    broker, session = _make_broker()
    broker.set_qty(3)
    session.request.return_value = _resp(400, {"error": "rejected"})

    with pytest.raises(BrokerOrderError):
        broker.open_long_deal(1250.0)

    assert broker.is_long_open is False
    assert broker.opened_qty == 0
    assert broker.entry_price == 0.0
    assert broker.history == []


def test_open_deal_omits_price_for_mtl():
    broker, session = _make_broker()
    session.request.return_value = _resp(200, {"id": "e1"})

    broker.open_short_deal(1250.0, order_type="MTL")

    assert broker.is_short_open is True
    assert broker.opened_qty == 1
    _, kwargs = session.request.call_args
    assert "price" not in kwargs["json"]
    assert kwargs["json"]["orderType"] == "MTL"
    assert kwargs["timeout"] == 12.0


def test_pull_deal_data_resets_when_no_active_deal():
    broker, session = _make_broker()
    broker.is_long_open = True
    broker.opened_qty = 2
    broker.deal_id = 55

    session.request.return_value = _resp(
        200,
        {
            "data": [
                {
                    "id": 55,
                    "symbol": "VN30F1M",
                    "status": "CLOSED",
                    "averageCostPrice": 1240.0,
                    "openQuantity": 0,
                    "modifiedDate": "2026-06-18T03:00:00Z",
                    "side": "NB",
                }
            ]
        },
    )

    assert broker.pull_deal_data() is None
    assert broker.is_long_open is False
    assert broker.is_short_open is False
    assert broker.opened_qty == 0
    assert broker.deal_id == 0


def test_set_risk_uses_investor_account_id_and_computed_cut_loss_rate():
    broker, session = _make_broker()
    broker.deal_id = 77
    broker.entry_price = 1000.0
    broker.set_force_stoploss(980.0)
    broker.set_take_profit(1030.0)
    session.request.side_effect = [
        _resp(200, {"risk": "ok"}),
        _resp(200, {"reward": "ok"}),
    ]

    result = broker.set_risk_reward()

    assert result == {"risk": {"risk": "ok"}, "reward": {"reward": "ok"}}
    assert session.request.call_count == 2

    risk_call = session.request.call_args_list[0].kwargs
    assert risk_call["method"] == "PATCH"
    assert risk_call["params"] == {"investorAccountId": "acc-200"}
    assert risk_call["json"]["cutLossRate"] == 0.02
    assert risk_call["json"]["investorId"] == "inv-100"
    assert risk_call["json"]["investorAccountId"] == "acc-200"

    reward_call = session.request.call_args_list[1].kwargs
    assert reward_call["method"] == "POST"
    assert reward_call["json"] == {"id": 77, "takeProfitPrice": 1030.0}


def test_set_risk_validation():
    broker, _ = _make_broker()
    with pytest.raises(BrokerValidationError):
        broker.set_risk()

    broker.deal_id = 1
    with pytest.raises(BrokerValidationError):
        broker.set_risk(cut_loss_rate=1.5)


def test_close_all_orders_cancels_new_and_pending():
    broker, session = _make_broker()
    session.request.side_effect = [
        _resp(
            200,
            {
                "data": [
                    {"id": "a1", "orderStatus": "New"},
                    {"id": "a2", "orderStatus": "Pending"},
                    {"id": "a3", "orderStatus": "Cancelled"},
                ]
            },
        ),
        _resp(200, {}),
        _resp(200, {}),
    ]

    cancelled = broker.close_all_orders()
    assert cancelled == ["a1", "a2"]
