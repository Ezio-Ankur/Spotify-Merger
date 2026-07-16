"""Recreates merged playlists in the destination Spotify account.

Supports resuming interrupted uploads by persisting progress to a state
file (``cache/upload_state.json``) after every batch of tracks added.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import spotipy
from tqdm import tqdm

from models import MergeReport, Playlist
from utils import chunked, get_logger, retry_with_backoff

TRACK_BATCH_SIZE = 100


class UploadStateStore:
    """Persists per-playlist upload progress so runs can be resumed.

    The state file maps a stable playlist key (derived from its name and
    source label) to the destination playlist ID and the number of tracks
    already successfully added, so a re-run can skip completed playlists
    and continue partially-completed ones from where they left off.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._state: dict[str, dict[str, Any]] = self._load()

    def _load(self) -> dict[str, dict[str, Any]]:
        if self._path.exists():
            try:
                return json.loads(self._path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return {}
        return {}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(
            json.dumps(self._state, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    @staticmethod
    def key_for(playlist: Playlist) -> str:
        return f"{playlist.source_account_label}::{playlist.name}"

    def get(self, playlist: Playlist) -> dict[str, Any] | None:
        return self._state.get(self.key_for(playlist))

    def mark_created(self, playlist: Playlist, destination_playlist_id: str) -> None:
        entry = self._state.setdefault(self.key_for(playlist), {})
        entry["destination_playlist_id"] = destination_playlist_id
        entry.setdefault("tracks_added", 0)
        entry["total_tracks"] = len(playlist.tracks)
        self._save()

    def update_progress(self, playlist: Playlist, tracks_added: int) -> None:
        entry = self._state.setdefault(self.key_for(playlist), {})
        entry["tracks_added"] = tracks_added
        self._save()

    def mark_complete(self, playlist: Playlist) -> None:
        entry = self._state.setdefault(self.key_for(playlist), {})
        entry["complete"] = True
        self._save()

    def is_complete(self, playlist: Playlist) -> bool:
        entry = self._state.get(self.key_for(playlist))
        return bool(entry and entry.get("complete"))


class PlaylistUploader:
    """Creates playlists and uploads tracks to the destination account."""

    def __init__(
        self,
        client: spotipy.Spotify,
        state_path: Path,
        report: MergeReport,
    ) -> None:
        self._client = client
        self._state = UploadStateStore(state_path)
        self._logger = get_logger()
        self._report = report
        self._destination_user_id = self._get_current_user_id()

    @retry_with_backoff()
    def _get_current_user_id(self) -> str:
        return self._client.current_user()["id"]

    @retry_with_backoff()
    def _create_playlist(self, playlist: Playlist) -> str:
        # Uses POST /me/playlists (via current_user_playlist_create) rather
        # than the deprecated POST /users/{user_id}/playlists (via
        # user_playlist_create). Spotify removed the latter for
        # Development Mode apps as part of its February 2026 Web API
        # migration; requests to it now return 403 Forbidden.
        result = self._client.current_user_playlist_create(
            name=playlist.name,
            public=playlist.public,
            collaborative=playlist.collaborative,
            description=playlist.description[:300],
        )
        return result["id"]

    @retry_with_backoff()
    def _add_tracks_batch(self, destination_playlist_id: str, uris: list[str]) -> None:
        self._client.playlist_add_items(destination_playlist_id, uris)

    def upload_all(self, playlists: list[Playlist]) -> None:
        """Create each playlist (or resume it) and upload its tracks.

        Playlists already marked complete in the state store are skipped
        entirely, enabling safe resumption after an interruption.
        """
        for playlist in tqdm(playlists, desc="Uploading playlists", unit="playlist"):
            try:
                self._upload_one(playlist)
            except Exception:
                self._logger.exception(
                    "Failed to fully upload playlist '%s'; it can be resumed "
                    "on the next run.",
                    playlist.name,
                )
                continue

    def _upload_one(self, playlist: Playlist) -> None:
        if self._state.is_complete(playlist):
            self._logger.info(
                "Skipping already-completed playlist '%s' (resume).", playlist.name
            )
            return

        uploadable_uris = [
            t.uri for t in playlist.tracks if t.uri and not t.is_local and t.is_available
        ]
        # Unavailable/local tracks are already reflected in the report by
        # the merger; nothing further to count here.

        existing = self._state.get(playlist)
        if existing and existing.get("destination_playlist_id"):
            destination_id = existing["destination_playlist_id"]
            already_added = int(existing.get("tracks_added", 0))
            self._logger.info(
                "Resuming playlist '%s' (%d/%d tracks already added).",
                playlist.name,
                already_added,
                len(uploadable_uris),
            )
        else:
            destination_id = self._create_playlist(playlist)
            self._state.mark_created(playlist, destination_id)
            already_added = 0
            self._report.playlists_created += 1
            self._logger.info(
                "Created destination playlist '%s' (id=%s).",
                playlist.name,
                destination_id,
            )

        remaining_uris = uploadable_uris[already_added:]
        added_so_far = already_added

        for batch in chunked(remaining_uris, TRACK_BATCH_SIZE):
            try:
                self._add_tracks_batch(destination_id, batch)
                added_so_far += len(batch)
                self._report.tracks_uploaded += len(batch)
                self._state.update_progress(playlist, added_so_far)
            except Exception:
                self._report.tracks_failed_upload += len(batch)
                self._logger.exception(
                    "Failed to add a batch of %d tracks to playlist '%s' "
                    "(destination id=%s). These tracks were skipped; "
                    "re-run to retry remaining tracks.",
                    len(batch),
                    playlist.name,
                    destination_id,
                )
                # Persist progress made so far and stop this playlist so a
                # resume can continue precisely after the last good batch.
                self._state.update_progress(playlist, added_so_far)
                return

        self._state.mark_complete(playlist)
