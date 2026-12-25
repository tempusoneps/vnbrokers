# vnbrokers (v1.2.0)

Python SDK cho các sàn chứng khoán phái sinh Việt Nam (DNSE, Entrade).

## Cài đặt

```bash
uv add git+https://github.com/tempusoneps/vnbrokers.git
```

Cài branch cụ thể:

```bash
uv add git+https://github.com/tempusoneps/vnbrokers.git@develop
```

## Cấu hình

Thư mục mặc định để lưu token là `~/.config/vnbrokers/` (có thể đổi bằng biến môi trường `VNBROKERS_CONFIG_DIR`). Toàn bộ file token/OTP được ghi với quyền `0600`.

Biến môi trường hỗ trợ:

- `VNBROKERS_CONFIG_DIR`: thư mục lưu token mặc định (mặc định `~/.config/vnbrokers`)
- `VNBROKERS_USERNAME`: tên đăng nhập cho CLI
- `VNBROKERS_PASSWORD`: mật khẩu cho CLI (khuyến nghị dùng env var hoặc nhập qua prompt thay vì truyền `--password`)
- `VNBROKERS_GMAIL_TOKEN`: đường dẫn tới file Gmail OAuth token (`gmail_token.json`)
- `VNBROKERS_GMAIL_CREDENTIALS`: đường dẫn tới file OAuth client secrets (`credentials.json`)

## CLI

```bash
# Kiểm tra phiên bản
vnbrokers --version

# 1. DNSE Gmail OAuth: authorize Gmail một lần và lưu gmail_token.json
vnbrokers dnse-gmail-quickstart --credentials ./credentials.json
# Hoặc lưu ra đường dẫn tùy chọn:
vnbrokers dnse-gmail-quickstart --credentials ./credentials.json -o ./gmail_token.json

# 2. DNSE: sinh JWT + trading token (tự động lấy OTP mới nhất từ Gmail sau thời điểm request)
VNBROKERS_USERNAME=YOUR_USER VNBROKERS_PASSWORD=YOUR_PASS \
  vnbrokers token --broker dnse
# Nếu dùng gmail_token.json ở đường dẫn tùy chọn:
vnbrokers token --broker dnse --username YOUR_USER --gmail-token ./gmail_token.json -o ./dnse_token.txt

# 3. Entrade: sinh JWT token (nếu không truyền VNBROKERS_PASSWORD, CLI sẽ prompt ẩn mật khẩu)
vnbrokers token --broker entrade --username YOUR_USER -o ./entrade_token.txt
```

Đường dẫn mặc định khi không truyền `-o`:

- DNSE JWT token: `~/.config/vnbrokers/dnse/jwt_token.txt`
- DNSE trading token: `~/.config/vnbrokers/dnse/trading_token.txt`
- DNSE Gmail token: `~/.config/vnbrokers/dnse/gmail_token.json`
- Entrade JWT token: `~/.config/vnbrokers/entrade/jwt_token.txt`

Nếu truyền `-o` cho `vnbrokers token --broker dnse`, file JWT sẽ lưu đúng path bạn chọn và `trading_token.txt` được lưu cùng thư mục đó.

SDK không tự đọc các file token này. Bạn đọc token từ nơi đã lưu và truyền vào `Broker(...)`.

## Sử dụng

### DNSE

```python
from pathlib import Path
from vnbrokers.dnse import Broker
from vnbrokers.exceptions import BrokerError

config_dir = Path("~/.config/vnbrokers/dnse").expanduser()
bearer_token = (config_dir / "jwt_token.txt").read_text().strip()
trading_token = (config_dir / "trading_token.txt").read_text().strip()

with Broker(
    symbol="VN30F1M",
    account_no="00010011111",
    bearer_token=bearer_token,
    trading_token=trading_token,
    timeout=15.0,
) as broker:
    broker.pull_deal_data()
    broker.set_qty(1)
    try:
        broker.open_long_deal(1200.0)
    except BrokerError as err:
        print(f"Order failed: {err}")
```

### Entrade

```python
from pathlib import Path
from vnbrokers.entrade import Broker
from vnbrokers.exceptions import BrokerError

bearer_token = Path("~/.config/vnbrokers/entrade/jwt_token.txt").expanduser().read_text().strip()

with Broker(
    symbol="VN30F1M",
    investor_id="00010011111",
    investor_account_id="00010011112",
    bearer_token=bearer_token,
    timeout=15.0,
) as broker:
    broker.pull_deal_data()
    broker.set_qty(1)
    try:
        broker.open_long_deal(1200.0)
    except BrokerError as err:
        print(f"Order failed: {err}")
```

### Simulator

```python
from vnbrokers.simulator import Broker

with Broker(symbol="VN30F1M", trading_fee=0.3) as broker:
    broker.set_qty(1)
    broker.open_long_deal(1200.0)
    broker.close_all_open_deal(1205.0)
```

## Xử lý lỗi & An toàn

- Tất cả các lỗi đều raise exception kế thừa từ `BrokerError` (`BrokerValidationError`, `BrokerAuthError`, `BrokerOrderError`, `BrokerNetworkError`, `BrokerAPIError`, `BrokerConfigError`), không bao giờ gọi `exit()`.
- Mọi HTTP request đều có `timeout` (mặc định `15.0` giây). Session chỉ auto-retry cho request đọc (`GET`/`HEAD`/`OPTIONS`), **không** auto-retry `POST`/`PATCH`/`DELETE` để tránh đặt trùng lệnh.
- State vị thế local chỉ được cập nhật sau khi API xác nhận thành công.

## Phát triển & Kiểm thử

```bash
uv sync --extra dev
uv run ruff check src tests
uv run pytest
```

## Brokers được hỗ trợ

| Broker  | JWT Token | Trading Token |
|---------|-----------|---------------|
| DNSE    | ✓         | ✓             |
| Entrade | ✓         | —             |
