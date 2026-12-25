import logging
from typing import Any

import pandas as pd
import requests

from vnbrokers.base import LONG_DEAL_TYPE, SHORT_DEAL_TYPE, BaseBroker
from vnbrokers.exceptions import BrokerOrderError, BrokerValidationError
from vnbrokers.http import DEFAULT_TIMEOUT, USER_AGENT, create_session, request_json

logger = logging.getLogger(__name__)

BANK_MARGIN_PORTFOLIO_ID = 123
ENTRADE_BASE_URL = "https://services.entrade.com.vn"
TRADING_FEE = 0.7


class Broker(BaseBroker):
    TRADING_FEE = TRADING_FEE

    def __init__(
        self,
        symbol: str,
        investor_id: str,
        investor_account_id: str,
        bearer_token: str,
        bank_margin_portfolio_id: int | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        session: requests.Session | None = None,
    ) -> None:
        super().__init__(symbol)
        if not investor_id or not str(investor_id).strip():
            raise BrokerValidationError("investor_id must be a non-empty string")
        if not investor_account_id or not str(investor_account_id).strip():
            raise BrokerValidationError("investor_account_id must be a non-empty string")
        if not bearer_token or not str(bearer_token).strip():
            raise BrokerValidationError("bearer_token must be a non-empty string")
        if timeout <= 0:
            raise BrokerValidationError("timeout must be positive")

        self.bankMarginPortfolioId = (
            bank_margin_portfolio_id
            if bank_margin_portfolio_id is not None
            else BANK_MARGIN_PORTFOLIO_ID
        )
        self.investorId = str(investor_id)
        self.investorAccountId = str(investor_account_id)
        self.bearer_token = bearer_token.strip()
        self.timeout = timeout
        self._owns_session = session is None
        self.session = session or create_session()

    def close(self) -> None:
        if self._owns_session:
            self.session.close()

    def _auth_headers(self) -> dict[str, str]:
        return {
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.bearer_token}",
        }

    def open_deal(self, deal_type: str, price: float, order_type: str = "LO") -> Any:
        if deal_type not in (LONG_DEAL_TYPE, SHORT_DEAL_TYPE):
            raise BrokerValidationError(f"Invalid deal_type: {deal_type!r}")
        if price < 0:
            raise BrokerValidationError("price must be >= 0")

        effective_qty = self._resolve_qty()
        self.qty = effective_qty

        url = f"{ENTRADE_BASE_URL}/entrade-api/derivative/orders"
        data: dict[str, Any] = {
            "symbol": self.symbol,
            "side": deal_type,
            "orderType": order_type,
            "quantity": effective_qty,
            "bankMarginPortfolioId": self.bankMarginPortfolioId,
            "investorId": self.investorId,
        }
        if order_type != "MTL":
            data["price"] = round(price, 1)

        logger.info(
            "Entrade placing %s order: symbol=%s qty=%s price=%s type=%s",
            deal_type,
            self.symbol,
            effective_qty,
            data.get("price"),
            order_type,
        )
        return request_json(
            self.session,
            "POST",
            url,
            headers=self._auth_headers(),
            json=data,
            timeout=self.timeout,
            error_cls=BrokerOrderError,
        )

    def close_all_orders(self) -> list[Any]:
        url = f"{ENTRADE_BASE_URL}/entrade-api/derivative/orders"
        payload = request_json(
            self.session,
            "GET",
            url,
            headers=self._auth_headers(),
            params={
                "startIndex": 1,
                "endIndex": 100,
                "investorId": self.investorId,
            },
            timeout=self.timeout,
        )
        orders = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(orders, list):
            return []

        cancelled_ids: list[Any] = []
        for order in orders:
            if not isinstance(order, dict):
                continue
            if order.get("orderStatus") in ("New", "Pending") and order.get("id"):
                self.cancel_order(order["id"])
                cancelled_ids.append(order["id"])
        return cancelled_ids

    def cancel_order(self, order_id: Any) -> Any:
        if not order_id:
            raise BrokerValidationError("order_id must be provided")

        url = f"{ENTRADE_BASE_URL}/entrade-api/derivative/orders/{order_id}"
        logger.info("Entrade cancelling order_id=%s", order_id)
        return request_json(
            self.session,
            "DELETE",
            url,
            headers=self._auth_headers(),
            timeout=self.timeout,
            expect_json=False,
            error_cls=BrokerOrderError,
        )

    def pull_deal_data(self) -> dict[str, Any] | None:
        url = f"{ENTRADE_BASE_URL}/entrade-api/derivative/deals"
        payload = request_json(
            self.session,
            "GET",
            url,
            headers=self._auth_headers(),
            params={
                "endIndex": 100,
                "startIndex": 1,
                "investorId": self.investorId,
            },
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
            if deal.get("status") == "ACTIVE" and deal.get("averageCostPrice"):
                matched_deal = deal
                break

        if matched_deal is None:
            self._reset_position_state()
            return None

        self.opened_qty = int(matched_deal["openQuantity"])
        self.entry_price = float(matched_deal["averageCostPrice"])
        self.deal_id = matched_deal["id"]
        entry_time = pd.to_datetime(matched_deal["modifiedDate"]) + pd.DateOffset(hours=7)
        self.entry_time = entry_time.strftime("%Y-%m-%d %H:%M:%S")
        side = matched_deal.get("side")
        self.is_long_open = side == LONG_DEAL_TYPE
        self.is_short_open = side == SHORT_DEAL_TYPE
        return matched_deal

    def set_risk_reward(self, cut_loss_rate: float | None = None) -> dict[str, Any]:
        risk_response = self.set_risk(cut_loss_rate=cut_loss_rate)
        reward_response = self.set_reward()
        return {"risk": risk_response, "reward": reward_response}

    def set_risk(self, cut_loss_rate: float | None = None) -> Any:
        if not self.deal_id:
            raise BrokerValidationError("Cannot set risk without an active deal_id")

        if cut_loss_rate is None:
            if self.entry_price <= 0 or self.force_stoploss <= 0:
                raise BrokerValidationError(
                    "entry_price and force_stoploss must be > 0 when cut_loss_rate is not given"
                )
            rate = round(abs(self.entry_price - self.force_stoploss) / self.entry_price, 4)
        else:
            rate = float(cut_loss_rate)

        if not (0 < rate < 1):
            raise BrokerValidationError(f"cut_loss_rate must be between 0 and 1, got {rate}")

        url = f"{ENTRADE_BASE_URL}/entrade-api/risk_configs"
        data = {
            "cutLossRate": rate,
            "investorId": self.investorId,
            "investorAccountId": self.investorAccountId,
            "trailingEnabled": False,
        }

        logger.info(
            "Entrade setting risk config: investorAccountId=%s cutLossRate=%s",
            self.investorAccountId,
            rate,
        )
        return request_json(
            self.session,
            "PATCH",
            url,
            headers=self._auth_headers(),
            params={"investorAccountId": self.investorAccountId},
            json=data,
            timeout=self.timeout,
        )

    def set_reward(self) -> Any:
        if not self.deal_id:
            raise BrokerValidationError("Cannot set reward without an active deal_id")
        if self.take_profit <= 0:
            raise BrokerValidationError("take_profit must be > 0")

        url = f"{ENTRADE_BASE_URL}/entrade-api/deal_risks"
        data = {
            "id": self.deal_id,
            "takeProfitPrice": round(self.take_profit, 1),
        }

        logger.info(
            "Entrade setting take-profit: deal_id=%s takeProfitPrice=%s",
            self.deal_id,
            data["takeProfitPrice"],
        )
        return request_json(
            self.session,
            "POST",
            url,
            headers=self._auth_headers(),
            json=data,
            timeout=self.timeout,
        )
