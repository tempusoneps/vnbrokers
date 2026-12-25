import os
from pathlib import Path

CONFIG_DIR_ENV = "VNBROKERS_CONFIG_DIR"
GMAIL_TOKEN_ENV = "VNBROKERS_GMAIL_TOKEN"
GMAIL_CREDENTIALS_ENV = "VNBROKERS_GMAIL_CREDENTIALS"


def get_config_dir() -> Path:
    """Return user-writable config directory for storing tokens outside site-packages."""
    custom = os.environ.get(CONFIG_DIR_ENV)
    if custom:
        return Path(custom).expanduser()
    return Path.home() / ".config" / "vnbrokers"


def default_dnse_auth_dir() -> Path:
    return get_config_dir() / "dnse"


def default_entrade_auth_dir() -> Path:
    return get_config_dir() / "entrade"


def default_gmail_token_path() -> Path:
    custom = os.environ.get(GMAIL_TOKEN_ENV)
    if custom:
        return Path(custom).expanduser()
    return default_dnse_auth_dir() / "gmail_token.json"


def default_gmail_credentials_path() -> Path:
    custom = os.environ.get(GMAIL_CREDENTIALS_ENV)
    if custom:
        return Path(custom).expanduser()
    return default_dnse_auth_dir() / "credentials.json"


def write_secret_file(path: Path, content: str) -> Path:
    """Write sensitive content (tokens/OTP) with restricted 0600 file permissions."""
    resolved = path.expanduser()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(resolved.parent, 0o700)
    except OSError:
        pass

    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(str(resolved), flags, 0o600)
    try:
        handle = os.fdopen(fd, "w", encoding="utf-8")
    except Exception:
        os.close(fd)
        raise

    with handle:
        handle.write(content)

    try:
        os.chmod(resolved, 0o600)
    except OSError:
        pass
    return resolved
