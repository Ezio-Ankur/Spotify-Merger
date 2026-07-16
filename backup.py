"""Persist and reload per-account playlist backups as JSON."""

from __future__ import annotations

import json
from pathlib import Path

from tqdm import tqdm

from models import AccountData
from utils import get_logger


class BackupManager:
    """Reads and writes per-account backup JSON files under ``backups/``."""

    def __init__(self, backup_dir: Path) -> None:
        self._backup_dir = backup_dir
        self._backup_dir.mkdir(parents=True, exist_ok=True)
        self._logger = get_logger()

    def backup_path(self, account_label: str) -> Path:
        """Return the JSON backup path for a given account label."""
        return self._backup_dir / f"{account_label}.json"

    def save(self, account_data: AccountData) -> Path:
        """Write an account's playlists to disk as JSON.

        Args:
            account_data: The data to persist.

        Returns:
            The path the data was written to.
        """
        path = self.backup_path(account_data.account_label)
        total_tracks = sum(len(p.tracks) for p in account_data.playlists)

        with tqdm(
            total=1,
            desc=f"[{account_data.account_label}] Backing up "
            f"({len(account_data.playlists)} playlists, {total_tracks} tracks)",
            unit="file",
        ) as bar:
            path.write_text(
                json.dumps(account_data.to_dict(), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            bar.update(1)

        self._logger.info(
            "Backed up account '%s' to %s (%d playlists, %d tracks)",
            account_data.account_label,
            path,
            len(account_data.playlists),
            total_tracks,
        )
        return path

    def load(self, account_label: str) -> AccountData:
        """Load a previously-saved account backup from disk.

        Raises:
            FileNotFoundError: If no backup exists for this account.
        """
        path = self.backup_path(account_label)
        if not path.exists():
            raise FileNotFoundError(f"No backup found for account '{account_label}' at {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        return AccountData.from_dict(data)

    def list_backups(self) -> list[str]:
        """Return account labels for every existing backup file."""
        return sorted(p.stem for p in self._backup_dir.glob("*.json"))
