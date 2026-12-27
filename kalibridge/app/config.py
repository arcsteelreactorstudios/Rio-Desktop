"""Settings, read once from the environment (docker-compose fills it from .env)."""

import os
from dataclasses import dataclass
from pathlib import Path

VERSION = "1.0.0"
MIN_TOKEN_LENGTH = 24


@dataclass(frozen=True)
class Config:
    token: str
    container: str
    port: int
    default_timeout: float
    max_output_chars: int
    log_level: str
    data_dir: Path
    logs_dir: Path

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ.get
        token = env("KALIBRIDGE_TOKEN", "")
        if len(token) < MIN_TOKEN_LENGTH:
            raise SystemExit(
                f"KALIBRIDGE_TOKEN must be set to at least {MIN_TOKEN_LENGTH} characters. "
                "Run install.ps1, which generates one in .env."
            )
        return cls(
            token=token,
            container=env("KALIBRIDGE_CONTAINER", "kalibridge-kali"),
            port=int(env("KALIBRIDGE_INTERNAL_PORT", "8765")),
            default_timeout=float(env("KALIBRIDGE_DEFAULT_TIMEOUT") or 50),
            max_output_chars=int(env("KALIBRIDGE_MAX_OUTPUT_CHARS") or 30000),
            log_level=(env("KALIBRIDGE_LOG_LEVEL") or "INFO").upper(),
            data_dir=Path(env("KALIBRIDGE_DATA_DIR", "/data")),
            logs_dir=Path(env("KALIBRIDGE_LOGS_DIR", "/logs")),
        )
