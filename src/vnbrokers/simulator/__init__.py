from typing import Any

from vnbrokers.base import LONG_DEAL_TYPE, SHORT_DEAL_TYPE, BaseBroker
from vnbrokers.exceptions import BrokerValidationError

TRADING_FEE = 0.0


class Broker(BaseBroker):
    TRADING_FEE = TRADING_FEE

    def __init__(self, symbol: str, trading_fee: float | None = None) -> None:
        super().__init__(symbol, trading_fee=trading_fee)

    def open_deal(self, deal_type: str, price: float, order_type: str = "LO") -> dict[str, Any]:
        if deal_type not in (LONG_DEAL_TYPE, SHORT_DEAL_TYPE):
            raise BrokerValidationError(f"Invalid deal_type: {deal_type!r}")
        if price < 0:
            raise BrokerValidationError("price must be >= 0")

        effective_qty = self._resolve_qty()
        self.qty = effective_qty
        self.number_of_deal += 1
        rounded_price = round(price, 1)
        self.log(
            f"[Simulator] open_deal: symbol={self.symbol}, side={deal_type}, "
            f"order_type={order_type}, price={rounded_price}, qty={effective_qty}"
        )
        return {
            "symbol": self.symbol,
            "side": deal_type,
            "orderType": order_type,
            "price": rounded_price,
            "quantity": effective_qty,
        }

    def close_all_orders(self) -> list[Any]:
        self.log(f"[Simulator] close_all_orders: symbol={self.symbol}")
        return []

    def cancel_order(self, order_id: Any) -> dict[str, Any]:
        if not order_id:
            raise BrokerValidationError("order_id must be provided")
        self.log(f"[Simulator] cancel_order: order_id={order_id}")
        return {"id": order_id, "cancelled": True}

    def pull_deal_data(self) -> dict[str, Any] | None:
        self.log(f"[Simulator] pull_deal_data: symbol={self.symbol}, opened_qty={self.opened_qty}")
        if not self.has_opened_deal():
            return None
        return {
            "symbol": self.symbol,
            "opened_qty": self.opened_qty,
            "entry_price": self.entry_price,
            "side": LONG_DEAL_TYPE if self.is_long_open else SHORT_DEAL_TYPE,
        }
