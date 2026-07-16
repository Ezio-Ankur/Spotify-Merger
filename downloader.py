"""Downloads playlists and tracks from a source Spotify account."""

from __future__ import annotations

from typing import Any

import spotipy
from tqdm import tqdm

from models import AccountData, Playlist, Track
from utils import get_logger, retry_with_backoff


class PlaylistDownloader:
    """Fetches all playlists (and their tracks) for one authenticated account."""

    def __init__(self, client: spotipy.Spotify, account_label: str) -> None:
        self._client = client
        self._account_label = account_label
        self._logger = get_logger()

    @retry_with_backoff()
    def _get_current_user(self) -> dict[str, Any]:
        return self._client.current_user()

    @retry_with_backoff()
    def _get_playlists_page(self, offset: int, limit: int = 50) -> dict[str, Any]:
        return self._client.current_user_playlists(limit=limit, offset=offset)

    @retry_with_backoff()
    def _get_playlist_items_page(
        self, playlist_id: str, offset: int, limit: int = 100
    ) -> dict[str, Any]:
        # Deliberately no `fields` filter: Spotify has changed the name of
        # the per-item track key before (`track` -> `item` for some
        # responses), and requesting a specific field name that no longer
        # exists silently returns nothing rather than erroring. Fetching
        # the full object and parsing defensively in `_parse_track` is
        # more resilient to future schema changes.
        return self._client.playlist_items(
            playlist_id,
            offset=offset,
            limit=limit,
            additional_types=("track",),
        )

    @retry_with_backoff()
    def _get_saved_tracks_page(self, offset: int, limit: int = 50) -> dict[str, Any]:
        # GET /me/tracks — the user's "Liked Songs" library, distinct from
        # playlists. Spotify caps this endpoint's page size at 50.
        return self._client.current_user_saved_tracks(limit=limit, offset=offset)

    def download_all(
        self,
        include_playlists: bool = True,
        include_liked_songs: bool = False,
    ) -> AccountData:
        """Download this account's playlists and/or Liked Songs.

        Args:
            include_playlists: If True, download every playlist owned or
                followed by the authenticated user.
            include_liked_songs: If True, download the user's "Liked
                Songs" library (saved tracks) as an additional virtual
                playlist named ``"Liked Songs (<account_label>)"``.

        Returns:
            An :class:`AccountData` containing every playlist and/or the
            Liked Songs virtual playlist, each with its tracks.
        """
        me = self._get_current_user()
        user_id = me.get("id", "")
        account_data = AccountData(
            account_label=self._account_label, spotify_user_id=user_id
        )

        if include_playlists:
            raw_playlists = self._fetch_playlist_summaries()
            for raw in tqdm(
                raw_playlists,
                desc=f"[{self._account_label}] Downloading playlists",
                unit="playlist",
            ):
                try:
                    playlist = self._download_playlist(raw)
                    account_data.playlists.append(playlist)
                except Exception:
                    self._logger.exception(
                        "Failed to download playlist '%s' (%s) from account '%s'",
                        raw.get("name"),
                        raw.get("id"),
                        self._account_label,
                    )
                    continue

        if include_liked_songs:
            try:
                liked = self._download_liked_songs()
                account_data.playlists.append(liked)
            except Exception:
                self._logger.exception(
                    "Failed to download Liked Songs for account '%s'",
                    self._account_label,
                )

        return account_data

    def _download_liked_songs(self) -> Playlist:
        """Download the user's Liked Songs as a virtual :class:`Playlist`.

        Liked Songs isn't actually a playlist in Spotify's data model (it
        has no playlist ID, description, or public/private setting), so
        it's represented here as a synthetic read-only playlist so it can
        flow through the same merge/upload pipeline as real playlists.
        """
        playlist = Playlist(
            source_playlist_id="liked_songs",
            name="Liked Songs",
            description="Imported from Liked Songs.",
            public=False,
            collaborative=False,
            owner=self._account_label,
            source_account_label=self._account_label,
        )

        offset = 0
        limit = 50
        with tqdm(
            desc=f"[{self._account_label}] Downloading Liked Songs",
            unit="track",
        ) as bar:
            while True:
                page = self._get_saved_tracks_page(offset=offset, limit=limit)
                items = page.get("items", [])
                for item in items:
                    track = self._parse_track(item)
                    if track is not None:
                        playlist.tracks.append(track)
                bar.update(len(items))
                if page.get("next") is None or not items:
                    break
                offset += limit

        return playlist

    def _fetch_playlist_summaries(self) -> list[dict[str, Any]]:
        """Page through ``current_user_playlists`` and collect all summaries."""
        summaries: list[dict[str, Any]] = []
        offset = 0
        limit = 50
        while True:
            page = self._get_playlists_page(offset=offset, limit=limit)
            items = page.get("items", [])
            summaries.extend(items)
            if page.get("next") is None or not items:
                break
            offset += limit
        return summaries

    def _download_playlist(self, raw: dict[str, Any]) -> Playlist:
        """Download full track details for one playlist."""
        playlist_id = raw["id"]
        owner = (raw.get("owner") or {}).get("display_name") or (
            raw.get("owner") or {}
        ).get("id", "")

        playlist = Playlist(
            source_playlist_id=playlist_id,
            name=raw.get("name") or "Untitled Playlist",
            description=raw.get("description") or "",
            public=bool(raw.get("public", False)),
            collaborative=bool(raw.get("collaborative", False)),
            owner=owner,
            source_account_label=self._account_label,
        )

        offset = 0
        limit = 100
        while True:
            page = self._get_playlist_items_page(playlist_id, offset=offset, limit=limit)
            items = page.get("items", [])
            for item in items:
                track = self._parse_track(item)
                if track is not None:
                    playlist.tracks.append(track)
            if page.get("next") is None or not items:
                break
            offset += limit

        return playlist

    def _parse_track(self, item: dict[str, Any]) -> Track | None:
        """Convert a raw playlist-item JSON object into a :class:`Track`.

        Spotify has used different key names for the nested track object
        across API responses/rollouts (``"track"`` historically, ``"item"``
        in some current responses). Both are checked here so parsing keeps
        working regardless of which shape the API returns.

        Returns ``None`` only for entirely empty/malformed entries (e.g. a
        track that was removed and returns ``None`` from the API), or for
        podcast episodes rather than tracks.
        """
        raw_track = item.get("track") if item.get("track") is not None else item.get("item")
        if raw_track is None:
            return None

        # Skip podcast episodes if any slip through (additional_types
        # restricts this server-side, but be defensive).
        if raw_track.get("type") == "episode" or raw_track.get("episode") is True:
            return None

        is_local = bool(raw_track.get("is_local", item.get("is_local", False)))
        uri = raw_track.get("uri") if not is_local else None
        is_playable = raw_track.get("is_playable")
        is_available = True if is_playable is None else bool(is_playable)

        artists = [a.get("name", "") for a in raw_track.get("artists", []) or []]
        album = (raw_track.get("album") or {}).get("name", "")

        return Track(
            uri=uri,
            name=raw_track.get("name", "") or "Unknown Track",
            artists=artists,
            album=album,
            is_local=is_local,
            is_available=is_available,
            duration_ms=raw_track.get("duration_ms"),
            added_at=item.get("added_at"),
        )
