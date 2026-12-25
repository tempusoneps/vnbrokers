# DNSE Broker

## Tài liệu tham khảo

- Google Gmail API (lấy `credentials.json`): https://developers.google.com/gmail/api/guides
- DNSE Lightspeed API: https://hdsd.dnse.com.vn/san-pham-dich-vu/lightspeed-api/ii.-trading-api

## Sử dụng

```python
from vnbrokers.dnse import Broker

bearer_token = open("./dnse_token.txt").read().strip()
trading_token = open("./trading_token.txt").read().strip()

with Broker(
    symbol="VN30F2503",
    account_no="00010011111",
    bearer_token=bearer_token,
    trading_token=trading_token,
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
