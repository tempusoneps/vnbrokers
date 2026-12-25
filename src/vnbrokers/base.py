import logging
from abc import ABC, abstractmethod
from typing import Any

import pandas as pd

from vnbrokers.exceptions import BrokerValidationError

logger = logging.getLogger(__name__)

LONG_DEAL_TYPE = "NB"
SHORT_DEAL_TYPE = "NS"


class BaseBroker(ABC):
    TRADING_FEE = 0.0

    def __init__(self, symbol: str, trading_fee: float | None = None) -> None:
        if not symbol or not str(symbol).strip():
            raise BrokerValidationError("symbol must be a non-empty string")
        resolved_fee = self.TRADING_FEE if trading_fee is None else trading_fee
        if resolved_fee < 0:
            raise BrokerValidationError("trading_fee must be >= 0")

        self.symbol = symbol
        self.trading_fee = resolved_fee
        self.do_date = ""
        self.opened_qty = 0
        self.entry_price = 0.0
        self.exit_price = 0.0
        self.entry_time = ""
        self.is_long_open = False
        self.is_short_open = False
        self.history: list[str] = []
        self._trades = pd.DataFrame(
            columns=("EntryTime", "EntryPrice", "ExitTime", "ExitPrice", "Type", "Profit")
        )
        self.mode = "live"
        self.number_of_deal = 0
        self.qty = 0
        self.profit = 0.0
        self.total_profit = 0.0
        self.stoploss = 0.0
        self.force_stoploss = 0.0
        self.take_profit = 0.0
        self.deal_id: Any = 0
        self.trigger = False
        self.logs: list[str] = []

    def close(self) -> None:
        """Release underlying resources (e.g. HTTP sessions) if owned by the broker."""
        return None

    def __enter__(self) -> "BaseBroker":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _resolve_qty(self) -> int:
        if self.qty < 0:
            raise BrokerValidationError("qty must be >= 0")
        return self.qty if self.qty > 0 else 1

    def _reset_position_state(self) -> None:
        self.opened_qty = 0
        self.is_long_open = False
        self.is_short_open = False
        self.entry_time = ""
        self.entry_price = 0.0
        self.deal_id = 0

    def set_qty(self, new_qty: int) -> None:
        if new_qty < 0:
            raise BrokerValidationError("qty must be >= 0")
        self.qty = new_qty

    def set_stoploss(self, price: float) -> None:
        self.stoploss = price

    def set_force_stoploss(self, price: float) -> None:
        self.force_stoploss = price

    def set_take_profit(self, price: float) -> None:
        self.take_profit = price

    def set_trigger(self, is_trigger: bool) -> None:
        self.trigger = is_trigger

    def open_long_deal(self, price: float, order_type: str = "LO") -> Any:
        self.trigger_before()
        effective_qty = self._resolve_qty()
        response = None
        if self.mode == "live":
            response = self.open_deal(LONG_DEAL_TYPE, price, order_type)

        self.opened_qty = effective_qty
        self.entry_price = price
        self.is_long_open = True
        self.is_short_open = False
        self.history.append(f"(Long) with price {price} at {self.do_date}")
        self.trigger_after()
        return response

    def open_short_deal(self, price: float, order_type: str = "LO") -> Any:
        self.trigger_before()
        effective_qty = self._resolve_qty()
        response = None
        if self.mode == "live":
            response = self.open_deal(SHORT_DEAL_TYPE, price, order_type)

        self.opened_qty = effective_qty
        self.entry_price = price
        self.is_short_open = True
        self.is_long_open = False
        self.history.append(f"(Short) with price {price} at {self.do_date}")
        self.trigger_after()
        return response

    def close_all_open_deal(self, expected_price: float) -> bool:
        self.trigger_before()
        closed = False
        if self.has_opened_deal():
            self.qty = self.opened_qty
            if self.is_long_open:
                self.close_long_deal(expected_price, "MTL")
                closed = True
            elif self.is_short_open:
                self.close_short_deal(expected_price, "MTL")
                closed = True
        self.trigger_after()
        return closed

    def close_long_deal(self, price: float, order_type: str = "LO") -> Any:
        self.trigger_before()
        response = None
        if self.mode == "live":
            response = self.open_deal(SHORT_DEAL_TYPE, price, order_type)

        self.exit_price = price
        profit = round(price - self.entry_price - self.trading_fee, 1)
        self.profit = profit
        self.opened_qty = 0
        self.is_long_open = False
        if self.mode == "live":
            self.history.append(
                f"  --- (Close - Long) with price {price} at {self.do_date}, profit: {profit}"
            )
        elif self.mode == "dev":
            self.total_profit += profit
            self.history.append(
                f"  --- (Close - Long) with price {price} at {self.do_date}, "
                f"profit: {profit}, total profit: {self.total_profit}"
            )
            self._trades.loc[len(self._trades)] = [
                self.entry_time,
                self.entry_price,
                self.do_date,
                price,
                "Long",
                profit,
            ]
        self.trigger_after()
        return response

    def close_short_deal(self, price: float, order_type: str = "LO") -> Any:
        self.trigger_before()
        response = None
        if self.mode == "live":
            response = self.open_deal(LONG_DEAL_TYPE, price, order_type)

        self.exit_price = price
        profit = round(self.entry_price - price - self.trading_fee, 1)
        self.profit = profit
        self.opened_qty = 0
        self.is_short_open = False
        if self.mode == "live":
            self.history.append(
                f"  --- (Close - Short) with price {price} at {self.do_date}, profit: {profit}"
            )
        elif self.mode == "dev":
            self.total_profit += profit
            self.history.append(
                f"  --- (Close - Short) with price {price} at {self.do_date}, "
                f"profit: {profit}, total profit: {self.total_profit}"
            )
            self._trades.loc[len(self._trades)] = [
                self.entry_time,
                self.entry_price,
                self.do_date,
                price,
                "Short",
                profit,
            ]
        self.trigger_after()
        return response

    @abstractmethod
    def open_deal(self, deal_type: str, price: float, order_type: str = "LO") -> Any:
        pass

    @abstractmethod
    def close_all_orders(self) -> Any:
        pass

    @abstractmethod
    def cancel_order(self, order_id: Any) -> Any:
        pass

    @abstractmethod
    def pull_deal_data(self) -> Any:
        pass

    def set_risk_reward(self) -> Any:
        return None

    def has_opened_deal(self) -> bool:
        return self.opened_qty > 0

    def trigger_before(self) -> None:
        if not self.trigger:
            return
        order_type = "Long" if self.is_long_open else ("Short" if self.is_short_open else "None")
        msg = (
            f"Before. Ordered qty: {self.opened_qty}, order_type: {order_type}, "
            f"entry_price: {self.entry_price}, entry_time: {self.entry_time}"
        )
        self.log(msg)

    def trigger_after(self) -> None:
        if not self.trigger:
            return
        msg = f"After. Ordered qty: {self.opened_qty}."
        self.log(msg)

    def log(self, msg: str) -> None:
        if self.mode == "live":
            self.logs.append(msg)
            logger.debug(msg)
