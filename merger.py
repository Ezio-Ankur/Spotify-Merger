"""Merge logic: combines playlists from multiple accounts per user-chosen options."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from models import AccountData, MergeReport, Playlist, Track
from utils import get_logger


class MergeStrategy(str, Enum):
    """How playlists from multiple accounts should be combined."""

    PRESERVE_SEPARATE = "preserve_separate"
    MERGE_BY_NAME = "merge_by_name"
    ONE_GIANT_PLAYLIST = "one_giant_playlist"


@dataclass(slots=True)
class MergeOptions:
    """User-configurable options controlling how the merge behaves.

    Attributes:
        strategy: The high-level merge strategy to apply.
        dedupe_within_playlist: Remove duplicate tracks inside each
            resulting playlist.
        dedupe_globally: Remove tracks that already appear in an earlier
            playlist from every later playlist (across the whole library).
        giant_playlist_name: Name to use when ``strategy`` is
            ``ONE_GIANT_PLAYLIST``.
        skip_empty_playlists: Skip playlists that end up with zero
            tracks (e.g. all local/unavailable) rather than creating them.
    """

    strategy: MergeStrategy = MergeStrategy.PRESERVE_SEPARATE
    dedupe_within_playlist: bool = True
    dedupe_globally: bool = False
    giant_playlist_name: str = "All Tracks (Merged)"
    skip_empty_playlists: bool = True


class PlaylistMerger:
    """Combines playlists from multiple :class:`AccountData` objects into
    a final list of :class:`Playlist` objects ready for upload, according
    to a :class:`MergeOptions` configuration.
    """

    def __init__(self, options: MergeOptions) -> None:
        self._options = options
        self._logger = get_logger()
        self.report = MergeReport()

    def merge(self, accounts: list[AccountData]) -> list[Playlist]:
        """Merge all accounts' playlists according to the configured strategy.

        Args:
            accounts: One :class:`AccountData` per source account.

        Returns:
            The final list of playlists to recreate in the destination
            account.
        """
        self.report.total_accounts = len(accounts)
        all_playlists = [p for acc in accounts for p in acc.playlists]
        self.report.total_playlists_downloaded = len(all_playlists)
        self.report.total_tracks_downloaded = sum(len(p.tracks) for p in all_playlists)

        # Track local/unavailable counts up-front (informational; these
        # tracks are filtered out during upload regardless of strategy).
        for p in all_playlists:
            for t in p.tracks:
                if t.is_local:
                    self.report.local_tracks_skipped += 1
                elif not t.is_available:
                    self.report.unavailable_tracks += 1

        if self._options.strategy is MergeStrategy.PRESERVE_SEPARATE:
            merged = self._preserve_separate(all_playlists)
        elif self._options.strategy is MergeStrategy.MERGE_BY_NAME:
            merged = self._merge_by_name(all_playlists)
        elif self._options.strategy is MergeStrategy.ONE_GIANT_PLAYLIST:
            merged = self._one_giant_playlist(all_playlists)
        else:  # pragma: no cover - defensive
            raise ValueError(f"Unknown merge strategy: {self._options.strategy}")

        if self._options.dedupe_within_playlist:
            for p in merged:
                p.tracks, removed = self._dedupe(p.tracks)
                self.report.duplicate_tracks_removed += removed

        if self._options.dedupe_globally:
            merged, removed = self._dedupe_globally(merged)
            self.report.duplicate_tracks_removed += removed

        if self._options.skip_empty_playlists:
            before = len(merged)
            merged = [p for p in merged if self._has_uploadable_tracks(p)]
            self.report.playlists_skipped += before - len(merged)

        return merged

    @staticmethod
    def _has_uploadable_tracks(playlist: Playlist) -> bool:
        return any(t.uri and not t.is_local for t in playlist.tracks)

    @staticmethod
    def _dedupe(tracks: list[Track]) -> tuple[list[Track], int]:
        """Remove duplicate tracks (by URI, or name+artist for local tracks)."""
        seen: set[str] = set()
        result: list[Track] = []
        removed = 0
        for t in tracks:
            key = t.dedupe_key
            if key in seen:
                removed += 1
                continue
            seen.add(key)
            result.append(t)
        return result, removed

    @staticmethod
    def _dedupe_globally(playlists: list[Playlist]) -> tuple[list[Playlist], int]:
        """Remove tracks from later playlists if already seen in an earlier one."""
        seen: set[str] = set()
        removed = 0
        for p in playlists:
            kept: list[Track] = []
            for t in p.tracks:
                key = t.dedupe_key
                if key in seen:
                    removed += 1
                    continue
                seen.add(key)
                kept.append(t)
            p.tracks = kept
        return playlists, removed

    def _preserve_separate(self, playlists: list[Playlist]) -> list[Playlist]:
        """Keep every playlist as its own distinct playlist in the destination.

        When two source accounts each have a playlist with the same name,
        both are preserved but disambiguated with an account suffix to
        avoid confusion in the destination account.
        """
        name_counts: dict[str, int] = {}
        for p in playlists:
            name_counts[p.name] = name_counts.get(p.name, 0) + 1

        result: list[Playlist] = []
        seen_names: dict[str, int] = {}
        for p in playlists:
            new_name = p.name
            if name_counts[p.name] > 1:
                seen_names[p.name] = seen_names.get(p.name, 0) + 1
                new_name = f"{p.name} ({p.source_account_label})"
            result.append(
                Playlist(
                    source_playlist_id=p.source_playlist_id,
                    name=new_name,
                    description=p.description,
                    public=p.public,
                    collaborative=p.collaborative,
                    owner=p.owner,
                    tracks=list(p.tracks),
                    source_account_label=p.source_account_label,
                )
            )
        return result

    def _merge_by_name(self, playlists: list[Playlist]) -> list[Playlist]:
        """Combine playlists that share an identical (case-insensitive) name."""
        groups: dict[str, list[Playlist]] = {}
        order: list[str] = []
        for p in playlists:
            key = p.name.strip().lower()
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append(p)

        merged: list[Playlist] = []
        for key in order:
            group = groups[key]
            first = group[0]
            combined_tracks: list[Track] = []
            for p in group:
                combined_tracks.extend(p.tracks)
            descriptions = {p.description for p in group if p.description}
            merged.append(
                Playlist(
                    source_playlist_id=first.source_playlist_id,
                    name=first.name,
                    description=" | ".join(sorted(descriptions))[:300],
                    public=first.public,
                    collaborative=any(p.collaborative for p in group),
                    owner=first.owner,
                    tracks=combined_tracks,
                    source_account_label="+".join(
                        sorted({p.source_account_label for p in group})
                    ),
                )
            )
        return merged

    def _one_giant_playlist(self, playlists: list[Playlist]) -> list[Playlist]:
        """Combine every track from every playlist into a single playlist."""
        all_tracks: list[Track] = []
        for p in playlists:
            all_tracks.extend(p.tracks)

        giant = Playlist(
            source_playlist_id="giant-merged",
            name=self._options.giant_playlist_name,
            description="Every unique track merged from all source accounts.",
            public=False,
            collaborative=False,
            owner="",
            tracks=all_tracks,
            source_account_label="all",
        )
        return [giant]
