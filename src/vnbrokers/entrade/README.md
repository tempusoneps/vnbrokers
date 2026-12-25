# Entrade Broker

## Tài liệu tham khảo

- Entrade API: https://services.entrade.com.vn/

## Sử dụng

```python
from vnbrokers.entrade import Broker

bearer_token = open("./entrade_token.txt").read().strip()

with Broker(
    symbol="VN30F2503",
    investor_id="00010011111",
    investor_account_id="00010011112",
    bearer_token=bearer_token,
    timeout=15.0,
) as broker:
    broker.pull_deal_data()
    broker.set_qty(1)
    broker.open_long_deal(1370.0, order_type="MTL")

    broker.pull_deal_data()
    broker.set_force_stoploss(1364.0)
    broker.set_take_profit(1390.0)
    broker.set_risk_reward()

    broker.close_all_open_deal(1380.0)
```
