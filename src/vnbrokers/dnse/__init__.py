import logging
from typing import Any

import pandas as pd
import requests

from vnbrokers.base import LONG_DEAL_TYPE, SHORT_DEAL_TYPE, BaseBroker
from vnbrokers.exceptions import BrokerOrderError, BrokerValidationError
from vnbrokers.http import DEFAULT_TIMEOUT, USER_AGENT, create_session, request_json

logger = logging.getLogger(__name__)

DEFAULT_DNSE_LOAN_PACKAGE_ID = 1306
DNSE_BASE_URL = "https://services.entrade.com.vn"
TRADING_FEE = 0.3


class Broker(BaseBroker):
    TRADING_FEE = TRADING_FEE

    def __init__(
        self,
        symbol: str,
        account_no: str,
        bearer_token: str,
        trading_token: str,
        loan_package_id: int | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        session: requests.Session | None = None,
    ) -> None:
        super().__init__(symbol)
        if not account_no or not str(account_no).strip():
            raise BrokerValidationError("account_no must be a non-empty string")
        if not bearer_token or not str(bearer_token).strip():
            raise BrokerValidationError("bearer_token must be a non-empty string")
        if not trading_token or not str(trading_token).strip():
            raise BrokerValidationError("trading_token must be a non-empty string")
        if timeout <= 0:
            raise BrokerValidationError("timeout must be positive")

        self.loan_package_id = (
            loan_package_id if loan_package_id is not None else DEFAULT_DNSE_LOAN_PACKAGE_ID
        )
        self.account_no = str(account_no)
        self.bearer_token = bearer_token.strip()
        self.trading_token = trading_token.strip()
        self.timeout = timeout
        self._owns_session = session is None
        self.session = session or create_session()

    @property
    def number_of_stocks(self) -> int:
        return self.opened_qty

    @number_of_stocks.setter
    def number_of_stocks(self, value: int) -> None:
        self.opened_qty = value

    def close(self) -> None:
        if self._owns_session:
            self.session.close()

    def _auth_headers(self, include_trading_token: bool = False) -> dict[str, str]:
        headers = {
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.bearer_token}",
        }
        if include_trading_token:
            headers["Trading-Token"] = self.trading_token
        return headers

    def set_loan_package_id(self, new_id: int) -> None:
        self.loan_package_id = new_id

    def open_deal(self, deal_type: str, price: float, order_type: str = "LO") -> Any:
        if deal_type not in (LONG_DEAL_TYPE, SHORT_DEAL_TYPE):
            raise BrokerValidationError(f"Invalid deal_type: {deal_type!r}")
        if price < 0:
            raise BrokerValidationError("price must be >= 0")

        effective_qty = self._resolve_qty()
        self.qty = effective_qty

        url = f"{DNSE_BASE_URL}/dnse-order-service/derivative/orders"
        data = {
            "symbol": self.symbol,
            "side": deal_type,
            "orderType": order_type,
            "price": round(price, 1),
            "quantity": effective_qty,
            "loanPackageId": self.loan_package_id,
            "accountNo": self.account_no,
        }

        logger.info(
            "DNSE placing %s order: symbol=%s qty=%s price=%s type=%s",
            deal_type,
            self.symbol,
            effective_qty,
            data["price"],
            order_type,
        )
        return request_json(
            self.session,
            "POST",
            url,
            headers=self._auth_headers(include_trading_token=True),
            json=data,
            timeout=self.timeout,
            error_cls=BrokerOrderError,
        )

    def set_risk_reward(self) -> Any:
        deal_id = self.deal_id
        if not deal_id:
            raise BrokerValidationError("Cannot set risk/reward without an active deal_id")
        if self.entry_price <= 0 or self.force_stoploss <= 0 or self.take_profit <= 0:
            raise BrokerValidationError(
                "entry_price, force_stoploss, and take_profit must all be > 0"
            )

        risk = round(abs(self.entry_price - self.force_stoploss), 1)
        reward = round(abs(self.take_profit - self.entry_price), 1)
        if risk <= 0 or reward <= 0:
            raise BrokerValidationError("Computed risk and reward deltas must both be > 0")

        url = f"{DNSE_BASE_URL}/dnse-derivative-deal-risk/pnl-configs/{deal_id}"
        data = {
            "takeProfitEnabled": True,
            "stopLossEnabled": True,
            "takeProfitStrategy": "DELTA_PRICE",
            "takeProfitOrderType": "FASTEST",
            "takeProfitDeltaPrice": reward,
            "stopLossStrategy": "DELTA_PRICE",
            "stopLossOrderType": "FASTEST",
            "stopLossDeltaPrice": risk,
        }

        logger.info(
            "DNSE setting risk/reward for deal_id=%s risk=%s reward=%s",
            deal_id,
            risk,
            reward,
        )
        return request_json(
            self.session,
            "POST",
            url,
            headers=self._auth_headers(include_trading_token=True),
            json=data,
            timeout=self.timeout,
        )

    def close_all_orders(self) -> list[Any]:
        url = f"{DNSE_BASE_URL}/dnse-order-service/derivative/orders"
        payload = request_json(
            self.session,
            "GET",
            url,
            headers=self._auth_headers(),
            params={"accountNo": self.account_no},
            timeout=self.timeout,
        )
        orders = payload.get("orders", []) if isinstance(payload, dict) else []
        if not isinstance(orders, list):
            return []

        cancelled_ids: list[Any] = []
        for order in orders:
            if not isinstance(order, dict):
                continue
            if order.get("orderStatus") == "New" and order.get("id"):
                self.cancel_order(order["id"])
                cancelled_ids.append(order["id"])
        return cancelled_ids

    def cancel_order(self, order_id: Any) -> Any:
        if not order_id:
            raise BrokerValidationError("order_id must be provided")

        url = f"{DNSE_BASE_URL}/dnse-order-service/derivative/orders/{order_id}"
        logger.info("DNSE cancelling order_id=%s", order_id)
        return request_json(
            self.session,
            "DELETE",
            url,
            headers=self._auth_headers(include_trading_token=True),
            params={"accountNo": self.account_no},
            timeout=self.timeout,
            expect_json=False,
            error_cls=BrokerOrderError,
        )

    def pull_deal_data(self) -> dict[str, Any] | None:
        url = f"{DNSE_BASE_URL}/dnse-derivative-core/deals"
        payload = request_json(
            self.session,
            "GET",
            url,
            headers=self._auth_headers(),
            params={"accountNo": self.account_no},
            timeout=self.timeout,
        )

        data = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(data, list):
            data = []

        self.number_of_deal = len(data)
        matched_deal: dict[str, Any] | None = None

        for deal in data:
            if not isinstance(deal, dict):
                continue
            if "symbol" in deal and deal["symbol"] != self.symbol:
                continue
            if (
                deal.get("status") == "OPEN"
                and deal.get("costPrice")
                and deal.get("loanPackageId") == self.loan_package_id
            ):
                matched_deal = deal
                break

        if matched_deal is None:
            self._reset_position_state()
            return None

        self.opened_qty = int(matched_deal["openQuantity"])
        self.entry_price = float(matched_deal["costPrice"])
        self.deal_id = matched_deal["id"]
        entry_time = pd.to_datetime(matched_deal["modifiedDate"]) + pd.DateOffset(hours=7)
        self.entry_time = entry_time.strftime("%Y-%m-%d %H:%M:%S")
        side = matched_deal.get("side")
        self.is_long_open = side == LONG_DEAL_TYPE
        self.is_short_open = side == SHORT_DEAL_TYPE
        return matched_deal
