"""Data models used throughout the application.

All models are plain ``dataclasses`` so they serialize to/from JSON easily
for the local backup files without pulling in an extra dependency.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional


@dataclass(slots=True)
class Track:
    """A single track belonging to a playlist.

    Attributes:
        uri: Spotify URI, e.g. ``spotify:track:xxxx``. ``None`` for tracks
            that are unavailable in the current market or otherwise
            missing a URI.
        name: Track title.
        artists: List of artist names.
        album: Album name.
        is_local: True if this is a locally-uploaded file rather than a
            catalog track. Local tracks cannot be re-added via the API.
        is_available: False if Spotify reported the track as unplayable /
            unavailable (e.g. removed from catalog, region-restricted).
        duration_ms: Track duration in milliseconds, if known.
        added_at: ISO-8601 timestamp of when the track was added to the
            source playlist, if known.
    """

    uri: Optional[str]
    name: str
    artists: list[str] = field(default_factory=list)
    album: str = ""
    is_local: bool = False
    is_available: bool = True
    duration_ms: Optional[int] = None
    added_at: Optional[str] = None

    @property
    def dedupe_key(self) -> str:
        """A stable key used to detect duplicate tracks.

        Prefers the Spotify URI (most reliable). Falls back to a
        normalized name+artist combination for local/unavailable tracks
        that lack a URI.
        """
        if self.uri:
            return self.uri
        artist_part = ",".join(sorted(a.lower().strip() for a in self.artists))
        return f"local:{self.name.lower().strip()}::{artist_part}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Track":
        return cls(
            uri=data.get("uri"),
            name=data.get("name", ""),
            artists=list(data.get("artists", [])),
            album=data.get("album", ""),
            is_local=bool(data.get("is_local", False)),
            is_available=bool(data.get("is_available", True)),
            duration_ms=data.get("duration_ms"),
            added_at=data.get("added_at"),
        )


@dataclass(slots=True)
class Playlist:
    """A Spotify playlist and its tracks.

    Attributes:
        source_playlist_id: The playlist's ID on its *source* account.
        name: Playlist name.
        description: Playlist description text.
        public: Whether the playlist is public.
        collaborative: Whether the playlist is collaborative.
        owner: Display name (or id) of the playlist owner on the source
            account, kept for reporting purposes.
        tracks: The playlist's tracks, in order.
        source_account_label: Label identifying which source account this
            playlist came from (e.g. "account_1").
    """

    source_playlist_id: str
    name: str
    description: str = ""
    public: bool = False
    collaborative: bool = False
    owner: str = ""
    tracks: list[Track] = field(default_factory=list)
    source_account_label: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Playlist":
        return cls(
            source_playlist_id=data.get("source_playlist_id", ""),
            name=data.get("name", ""),
            description=data.get("description", "") or "",
            public=bool(data.get("public", False)),
            collaborative=bool(data.get("collaborative", False)),
            owner=data.get("owner", ""),
            tracks=[Track.from_dict(t) for t in data.get("tracks", [])],
            source_account_label=data.get("source_account_label", ""),
        )


@dataclass(slots=True)
class AccountData:
    """All playlists downloaded from one source account.

    Attributes:
        account_label: Local label used to identify this account
            throughout the run (e.g. "account_1"), also used to name its
            token cache and backup files.
        spotify_user_id: The Spotify user id of the authenticated account.
        playlists: Playlists downloaded from this account.
    """

    account_label: str
    spotify_user_id: str
    playlists: list[Playlist] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_label": self.account_label,
            "spotify_user_id": self.spotify_user_id,
            "playlists": [p.to_dict() for p in self.playlists],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AccountData":
        return cls(
            account_label=data.get("account_label", ""),
            spotify_user_id=data.get("spotify_user_id", ""),
            playlists=[Playlist.from_dict(p) for p in data.get("playlists", [])],
        )


@dataclass(slots=True)
class MergeReport:
    """Summary statistics produced by the merge step and the upload step.

    All counts are cumulative across the whole run and are printed as the
    final summary report.
    """

    total_accounts: int = 0
    total_playlists_downloaded: int = 0
    total_tracks_downloaded: int = 0
    duplicate_tracks_removed: int = 0
    playlists_skipped: int = 0
    unavailable_tracks: int = 0
    local_tracks_skipped: int = 0
    playlists_created: int = 0
    tracks_uploaded: int = 0
    tracks_failed_upload: int = 0

    def as_lines(self) -> list[str]:
        """Render the report as human-readable lines for console/log output."""
        return [
            "===== Spotify Merge Summary Report =====",
            f"Accounts processed:        {self.total_accounts}",
            f"Playlists downloaded:      {self.total_playlists_downloaded}",
            f"Tracks downloaded:         {self.total_tracks_downloaded}",
            f"Duplicate tracks removed:  {self.duplicate_tracks_removed}",
            f"Playlists skipped:         {self.playlists_skipped}",
            f"Unavailable tracks:        {self.unavailable_tracks}",
            f"Local tracks skipped:      {self.local_tracks_skipped}",
            f"Playlists created (dest):  {self.playlists_created}",
            f"Tracks uploaded:           {self.tracks_uploaded}",
            f"Tracks failed to upload:   {self.tracks_failed_upload}",
            "=========================================",
        ]
