#!/usr/bin/env python3
"""Command-line entry point for the Spotify playlist migration/merge tool.

Run with:
    python main.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from auth import AuthManager
from backup import BackupManager
from config import Config, ConfigError
from downloader import PlaylistDownloader
from merger import MergeOptions, MergeStrategy, PlaylistMerger
from models import AccountData
from uploader import PlaylistUploader
from utils import get_logger, setup_logging


def prompt_int(message: str, default: int | None = None, minimum: int = 1) -> int:
    """Prompt for an integer, re-asking on invalid input."""
    while True:
        raw = input(message).strip()
        if not raw and default is not None:
            return default
        try:
            value = int(raw)
            if value < minimum:
                print(f"Please enter a number >= {minimum}.")
                continue
            return value
        except ValueError:
            print("Please enter a valid whole number.")


def prompt_choice(message: str, options: dict[str, str]) -> str:
    """Prompt for one of several labeled choices; returns the chosen key."""
    print(message)
    for key, description in options.items():
        print(f"  [{key}] {description}")
    while True:
        raw = input(f"Choose one of {list(options.keys())}: ").strip()
        if raw in options:
            return raw
        print("Invalid choice, try again.")


def prompt_yes_no(message: str, default: bool = True) -> bool:
    """Prompt for a yes/no answer."""
    suffix = "[Y/n]" if default else "[y/N]"
    raw = input(f"{message} {suffix}: ").strip().lower()
    if not raw:
        return default
    return raw in ("y", "yes")


def prompt_import_scope() -> tuple[bool, bool]:
    """Ask what to import from each source account.

    Returns:
        A ``(include_playlists, include_liked_songs)`` tuple.
    """
    choice = prompt_choice(
        "\nWhat do you want to import from each source account?",
        {
            "1": "Playlists only",
            "2": "Liked Songs only",
            "3": "Both playlists and Liked Songs",
        },
    )
    return {
        "1": (True, False),
        "2": (False, True),
        "3": (True, True),
    }[choice]


def collect_source_accounts(
    auth_manager: AuthManager,
    backup_manager: BackupManager,
) -> list[AccountData]:
    """Authenticate, download, and back up every source account."""
    num_accounts = prompt_int(
        "How many source Spotify accounts do you want to import from? "
    )
    include_playlists, include_liked_songs = prompt_import_scope()

    accounts: list[AccountData] = []
    for i in range(1, num_accounts + 1):
        label = f"source_{i}"
        print(f"\n--- Authenticating source account {i}/{num_accounts} ({label}) ---")
        client = auth_manager.authenticate(label)

        downloader = PlaylistDownloader(client, account_label=label)
        account_data = downloader.download_all(
            include_playlists=include_playlists,
            include_liked_songs=include_liked_songs,
        )

        backup_manager.save(account_data)
        accounts.append(account_data)

    return accounts


def build_merge_options() -> MergeOptions:
    """Interactively build a :class:`MergeOptions` from user choices."""
    strategy_key = prompt_choice(
        "\nHow should playlists be combined?",
        {
            "1": "Preserve all playlists separately",
            "2": "Merge playlists that share an identical name",
            "3": "Create one giant playlist with every unique track",
        },
    )
    strategy_map = {
        "1": MergeStrategy.PRESERVE_SEPARATE,
        "2": MergeStrategy.MERGE_BY_NAME,
        "3": MergeStrategy.ONE_GIANT_PLAYLIST,
    }

    dedupe_within = prompt_yes_no(
        "Remove duplicate tracks within each playlist?", default=True
    )
    dedupe_globally = prompt_yes_no(
        "Remove duplicate tracks globally (across all playlists)?", default=False
    )

    giant_name = "All Tracks (Merged)"
    if strategy_map[strategy_key] is MergeStrategy.ONE_GIANT_PLAYLIST:
        raw_name = input(
            f"Name for the giant playlist [{giant_name}]: "
        ).strip()
        if raw_name:
            giant_name = raw_name

    return MergeOptions(
        strategy=strategy_map[strategy_key],
        dedupe_within_playlist=dedupe_within,
        dedupe_globally=dedupe_globally,
        giant_playlist_name=giant_name,
    )


def main() -> int:
    """Run the full migrate-and-merge workflow. Returns a process exit code."""
    try:
        config = Config.load()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    logger = setup_logging(config.log_dir, level=config.log_level)
    logger.info("Starting Spotify Playlist Merger run.")

    auth_manager = AuthManager(config)
    backup_manager = BackupManager(config.backup_dir)

    print("=== Spotify Playlist Migrator & Merger ===\n")
    print("Step 1: Import playlists from source account(s).")
    accounts = collect_source_accounts(auth_manager, backup_manager)

    print("\nStep 2: Configure merge options.")
    merge_options = build_merge_options()

    print("\nStep 3: Merging playlists locally...")
    merger = PlaylistMerger(merge_options)
    merged_playlists = merger.merge(accounts)
    print(f"Prepared {len(merged_playlists)} playlist(s) for upload.")

    print("\nStep 4: Authenticate the destination account.")
    destination_client = auth_manager.authenticate("destination")

    print("\nStep 5: Uploading playlists to the destination account...")
    state_path = config.cache_dir / "upload_state.json"
    uploader = PlaylistUploader(destination_client, state_path, merger.report)
    uploader.upload_all(merged_playlists)

    report_lines = merger.report.as_lines()
    print("\n" + "\n".join(report_lines))
    logger.info("Run complete.\n%s", "\n".join(report_lines))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
