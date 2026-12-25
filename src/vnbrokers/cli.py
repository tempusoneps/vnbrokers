import time
from pathlib import Path

import click

from vnbrokers import __version__
from vnbrokers.config import (
    GMAIL_TOKEN_ENV,
    default_dnse_auth_dir,
    default_entrade_auth_dir,
    write_secret_file,
)
from vnbrokers.exceptions import BrokerError
from vnbrokers.http import DEFAULT_TIMEOUT, create_session, request_json

BROKER_CONFIGS = {
    "dnse": {
        "login_url": "https://services.entrade.com.vn/dnse-auth-service/login",
        "auth_dir_fn": default_dnse_auth_dir,
    },
    "entrade": {
        "login_url": "https://services.entrade.com.vn/entrade-api/v2/auth",
        "auth_dir_fn": default_entrade_auth_dir,
    },
}


def generate_dnse_trading_token(
    jwt_token: str,
    auth_dir: Path,
    trading_token_path: Path | None = None,
    gmail_token_path: Path | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> Path:
    session = create_session()
    try:
        click.echo("Requesting email OTP...")
        requested_at = time.time()
        request_json(
            session,
            "GET",
            "https://services.entrade.com.vn/dnse-auth-service/api/email-otp",
            headers={"Authorization": f"Bearer {jwt_token}"},
            timeout=timeout,
            expect_json=False,
        )

        from vnbrokers.dnse.gmail.get_otp import fetch_latest_otp

        otp = fetch_latest_otp(
            output=auth_dir / "email_otp.txt",
            token_path=gmail_token_path,
            requested_at=requested_at,
        )

        payload = request_json(
            session,
            "POST",
            "https://services.entrade.com.vn/dnse-order-service/trading-token",
            headers={"Authorization": f"Bearer {jwt_token}", "otp": otp},
            timeout=timeout,
        )
    finally:
        session.close()

    trading = payload.get("tradingToken") if isinstance(payload, dict) else None
    if not trading:
        raise click.ClickException("Trading token not found in response")

    trading_path = (trading_token_path or (auth_dir / "trading_token.txt")).expanduser()
    write_secret_file(trading_path, trading)
    click.echo(f"[dnse] Trading token saved to {trading_path}")
    return trading_path


@click.group()
@click.version_option(version=__version__)
def cli() -> None:
    """Vietnam Brokers CLI (DNSE, Entrade)."""


@cli.command()
@click.option("--broker", type=click.Choice(["dnse", "entrade"]), required=True)
@click.option(
    "--username",
    required=True,
    envvar="VNBROKERS_USERNAME",
    help="Account username (or set VNBROKERS_USERNAME).",
)
@click.option(
    "--password",
    required=True,
    prompt=True,
    hide_input=True,
    envvar="VNBROKERS_PASSWORD",
    help="Account password (prefer VNBROKERS_PASSWORD env var or interactive prompt).",
)
@click.option(
    "--output",
    "-o",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="Path to save the JWT token file.",
)
@click.option(
    "--gmail-token",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    envvar=GMAIL_TOKEN_ENV,
    help="Path to Gmail OAuth token.json (DNSE only; or set VNBROKERS_GMAIL_TOKEN).",
)
@click.option(
    "--timeout",
    type=float,
    default=DEFAULT_TIMEOUT,
    show_default=True,
    help="HTTP request timeout in seconds.",
)
def token(
    broker: str,
    username: str,
    password: str,
    output: Path | None,
    gmail_token: Path | None,
    timeout: float,
) -> None:
    """Generate and save tokens for a broker."""
    config = BROKER_CONFIGS[broker]
    login_url = config["login_url"]

    session = create_session()
    try:
        payload = request_json(
            session,
            "POST",
            login_url,
            json={"username": username, "password": password},
            timeout=timeout,
        )
    except BrokerError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        session.close()

    jwt = payload.get("token") if isinstance(payload, dict) else None
    if not jwt:
        raise click.ClickException("JWT token not found in response")

    auth_dir = config["auth_dir_fn"]()
    token_path = (output or (auth_dir / "jwt_token.txt")).expanduser()
    write_secret_file(token_path, jwt)
    click.echo(f"[{broker}] JWT token saved to {token_path}")

    if broker == "dnse":
        try:
            generate_dnse_trading_token(
                jwt,
                token_path.parent,
                gmail_token_path=gmail_token,
                timeout=timeout,
            )
        except BrokerError as exc:
            raise click.ClickException(str(exc)) from exc


@cli.command("dnse-gmail-quickstart")
@click.option(
    "--credentials",
    "-c",
    type=click.Path(path_type=Path, dir_okay=False, exists=True),
    required=True,
    help="Path to Gmail OAuth client secrets JSON.",
)
@click.option(
    "--output",
    "-o",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="Path to save Gmail token.json.",
)
def dnse_gmail_quickstart(credentials: Path, output: Path | None) -> None:
    """Authorize Gmail and save token.json."""
    from vnbrokers.dnse.gmail.quickstart import run

    try:
        run(credentials, output)
    except BrokerError as exc:
        raise click.ClickException(str(exc)) from exc
