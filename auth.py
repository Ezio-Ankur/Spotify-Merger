"""Spotify OAuth authentication with per-account token caches."""

from __future__ import annotations

from pathlib import Path

import spotipy
from spotipy.oauth2 import SpotifyOAuth

from config import SPOTIFY_SCOPES, Config
from utils import get_logger


class DuplicateAccountError(RuntimeError):
    """Raised when the user declines to proceed after an account collision."""


class AuthManager:
    """Creates authenticated Spotipy clients with per-account token caches.

    Each account (source or destination) gets its own cache file under the
    configured cache directory so that re-running the app does not require
    re-authenticating every account every time.

    Also guards against the most common mistake when migrating between
    multiple Spotify accounts in one run: the browser silently reusing an
    already-logged-in session, so two labels (e.g. ``source_1`` and
    ``source_2``) end up pointing at the *same* Spotify account without
    the user noticing. Every successful login's Spotify user ID is
    recorded, and any later label that resolves to an ID already seen in
    this run triggers an interactive warning + retry rather than silently
    continuing.
    """

    def __init__(self, config: Config) -> None:
        self._config = config
        self._logger = get_logger()
        # Maps Spotify user ID -> the first account_label that authenticated as it.
        self._seen_user_ids: dict[str, str] = {}

    def _cache_path(self, account_label: str) -> Path:
        return self._config.cache_dir / f".cache-{account_label}"

    def _authenticate_once(self, account_label: str) -> tuple[spotipy.Spotify, dict]:
        """Run one OAuth login attempt and return the client + profile."""
        cache_path = self._cache_path(account_label)
        self._logger.info(
            "Authenticating account '%s' (cache: %s)", account_label, cache_path
        )

        auth_manager = SpotifyOAuth(
            client_id=self._config.client_id,
            client_secret=self._config.client_secret,
            redirect_uri=self._config.redirect_uri,
            scope=SPOTIFY_SCOPES,
            cache_path=str(cache_path),
            open_browser=True,
            # Always show Spotify's "Authorize access" consent screen,
            # rather than silently skipping it when the browser already
            # has an active session for some account. This at least makes
            # it visible *which* account is about to be used, even though
            # Spotify's OAuth page doesn't offer an account switcher.
            show_dialog=True,
        )

        client = spotipy.Spotify(auth_manager=auth_manager)
        try:
            me = client.current_user()
        except spotipy.exceptions.SpotifyException as exc:
            self._logger.error(
                "Authentication failed for account '%s': %s", account_label, exc
            )
            raise
        return client, me

    def authenticate(self, account_label: str) -> spotipy.Spotify:
        """Authenticate an account, detecting accidental account reuse.

        If the Spotify account returned resolves to a user ID already used
        by a *different* label earlier in this run, the user is warned,
        the stale cache for this label is deleted, and they're prompted to
        fully log out of Spotify in their browser (or use a private
        window) before retrying — rather than silently proceeding with
        the same account under two different labels.

        Args:
            account_label: A short unique label for this account (e.g.
                ``"source_1"`` or ``"destination"``), used to name its
                token cache file so distinct accounts never collide.

        Returns:
            A ready-to-use, authenticated ``spotipy.Spotify`` client,
            guaranteed to belong to a Spotify account not already used
            under a different label in this run (unless the user
            explicitly chooses to proceed anyway).

        Raises:
            spotipy.SpotifyException: If authentication fails outright.
            DuplicateAccountError: If the user chooses to abort rather
                than proceed after a repeated account collision.
        """
        while True:
            client, me = self._authenticate_once(account_label)
            user_id = me.get("id", "")
            display_name = me.get("display_name") or user_id or "unknown"

            existing_label = self._seen_user_ids.get(user_id)
            if existing_label is not None and existing_label != account_label:
                print(
                    f"\n⚠️  WARNING: '{account_label}' logged in as the SAME "
                    f"Spotify account ('{display_name}', id={user_id}) as "
                    f"'{existing_label}'.\n"
                    "This almost always means your browser stayed logged "
                    "into one Spotify account instead of switching.\n"
                )
                self._logger.warning(
                    "Account collision: '%s' and '%s' both resolved to "
                    "Spotify user '%s' (%s).",
                    existing_label,
                    account_label,
                    display_name,
                    user_id,
                )
                self._cache_path(account_label).unlink(missing_ok=True)

                choice = input(
                    "Type 'r' to log out and retry with a different account, "
                    "or 'p' to proceed anyway (same account intentionally): "
                ).strip().lower()

                if choice == "p":
                    self._logger.warning(
                        "User chose to proceed with duplicate account for '%s'.",
                        account_label,
                    )
                else:
                    input(
                        "Go to https://open.spotify.com and https://accounts.spotify.com, "
                        "log out completely (or open a private/incognito window), "
                        f"then press Enter to retry authenticating '{account_label}'..."
                    )
                    continue  # retry the loop

            self._seen_user_ids.setdefault(user_id, account_label)
            self._logger.info(
                "Authenticated account '%s' as Spotify user '%s' (%s)",
                account_label,
                display_name,
                user_id,
            )
            return client
