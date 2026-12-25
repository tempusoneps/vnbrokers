import logging
from pathlib import Path

import click
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from vnbrokers.config import default_gmail_token_path, write_secret_file

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def load_credentials(
    credentials_path: Path,
    token_path: Path | None = None,
) -> Credentials:
    resolved_token = (token_path or default_gmail_token_path()).expanduser()
    creds = None
    if resolved_token.exists():
        creds = Credentials.from_authorized_user_file(str(resolved_token), SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        return creds

    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), SCOPES)
    return flow.run_local_server(port=0)


def run(credentials_path: Path, output: Path | None = None) -> Path:
    token_path = (output or default_gmail_token_path()).expanduser()
    creds = load_credentials(credentials_path, token_path=token_path)
    write_secret_file(token_path, creds.to_json())
    logger.info("Gmail token saved to %s", token_path)
    click.echo(f"[dnse] Gmail token saved to {token_path}")
    return token_path


@click.command()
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
def quickstart(credentials: Path, output: Path | None) -> None:
    """Authorize Gmail and save token.json."""
    run(credentials, output)


if __name__ == "__main__":
    quickstart()
