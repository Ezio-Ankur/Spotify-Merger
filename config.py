"""Application configuration loaded from environment variables / .env file.

This module centralizes all configuration so no other module needs to touch
``os.environ`` directly, and so secrets are never hardcoded anywhere in the
codebase.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Spotify OAuth scopes required to read every relevant piece of playlist
# data from source accounts and to write playlists to the destination
# account.
SPOTIFY_SCOPES = " ".join(
    [
        "playlist-read-private",
        "playlist-read-collaborative",
        "playlist-modify-public",
        "playlist-modify-private",
        "user-library-read",
    ]
)


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True, slots=True)
class Config:
    """Immutable application configuration.

    Attributes:
        client_id: Spotify application Client ID.
        client_secret: Spotify application Client Secret.
        redirect_uri: OAuth redirect URI registered on the Spotify app.
        project_root: Root directory of the project.
        backup_dir: Directory where per-account JSON backups are stored.
        log_dir: Directory where log files are written.
        cache_dir: Directory where per-account OAuth token caches live.
        log_level: Logging verbosity, e.g. ``"INFO"`` or ``"DEBUG"``.
    """

    client_id: str
    client_secret: str
    redirect_uri: str
    project_root: Path
    backup_dir: Path
    log_dir: Path
    cache_dir: Path
    log_level: str = "INFO"

    @classmethod
    def load(cls, env_file: Path | None = None) -> "Config":
        """Load configuration from a ``.env`` file and the environment.

        Args:
            env_file: Optional explicit path to a ``.env`` file. Defaults to
                ``<project_root>/.env``.

        Returns:
            A populated, validated :class:`Config` instance.

        Raises:
            ConfigError: If required credentials are missing.
        """
        project_root = Path(__file__).resolve().parent
        load_dotenv(dotenv_path=env_file or (project_root / ".env"))

        client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
        client_secret = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
        redirect_uri = os.getenv(
            "SPOTIFY_REDIRECT_URI", "http://127.0.0.1:8888/callback"
        ).strip()

        missing = [
            name
            for name, value in (
                ("SPOTIFY_CLIENT_ID", client_id),
                ("SPOTIFY_CLIENT_SECRET", client_secret),
            )
            if not value
        ]
        if missing:
            raise ConfigError(
                "Missing required environment variable(s): "
                f"{', '.join(missing)}. Copy .env.example to .env and fill "
                "in your Spotify Developer credentials."
            )

        backup_dir = project_root / os.getenv("BACKUP_DIR", "backups")
        log_dir = project_root / os.getenv("LOG_DIR", "logs")
        cache_dir = project_root / os.getenv("CACHE_DIR", "cache")
        log_level = os.getenv("LOG_LEVEL", "INFO").upper()

        for directory in (backup_dir, log_dir, cache_dir):
            directory.mkdir(parents=True, exist_ok=True)

        return cls(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
            project_root=project_root,
            backup_dir=backup_dir,
            log_dir=log_dir,
            cache_dir=cache_dir,
            log_level=log_level,
        )
