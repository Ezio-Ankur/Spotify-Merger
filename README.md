# Spotify Playlist Migrator & Merger

Migrate and merge Spotify playlists from **multiple source accounts** into a
single **destination account**, using the official Spotify Web API via
[Spotipy](https://spotipy.readthedocs.io/).

Features:

- OAuth login per account, with **separate token caches** so you don't have
  to re-authenticate every run.
- Downloads every playlist (name, description, public/collaborative status,
  full track list) from each source account and **backs it up as JSON**.
- Configurable merge strategies:
  - Preserve all playlists separately
  - Merge playlists that share an identical name
  - Create one giant playlist containing every unique track
  - Remove duplicate tracks within a playlist and/or globally
- Import **playlists, "Liked Songs", or both** from each source account —
  Liked Songs from multiple accounts can be merged into a single playlist
  in the destination account (see "Importing Liked Songs" below).
- Recreates playlists in the destination account, preserving name,
  description, and visibility.
- Adds tracks in batches of 100 (the Spotify API limit), with **automatic
  retry + exponential backoff** on failures/rate limits.
- **Resumable uploads** — if interrupted, re-running the app continues
  exactly where it left off instead of duplicating playlists/tracks.
- Skips local files and unavailable tracks gracefully, and reports them.
- Progress bars (via `tqdm`) for downloading, backing up, and uploading.
- Detailed logs written to `logs/app.log`.
- A final summary report with accounts/playlists/tracks processed,
  duplicates removed, skipped playlists, and unavailable tracks.

---

## 1. Create a Spotify Developer Application

1. Go to the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard)
   and log in with any Spotify account.
2. Click **Create app**.
3. Fill in:
   - **App name** / **App description**: anything you like (e.g.
     "Playlist Merger").
   - **Redirect URI**: `http://127.0.0.1:8888/callback`
     (must match `SPOTIFY_REDIRECT_URI` in your `.env` file exactly,
     including trailing slashes).
   - Check the box for the **Web API**.
4. Click **Save**.
5. On the app's page, click **Settings** to find your **Client ID** and
   **Client Secret** (click "View client secret").
6. Every Spotify account you want to use with this tool (source *and*
   destination) must log in through the **same** app's OAuth flow — you do
   not need to create a separate app per account.

> Note: Newly created Spotify apps in "Development Mode" can only be used
> by accounts explicitly added under **Settings → User Management** on the
> Dashboard. Add the email address of every source/destination account you
> plan to use (up to 25 for apps in Development Mode).

---

## 2. Install

Requires **Python 3.12+**.

```bash
git clone <this-repo-or-copy-the-folder>
cd spotify_merger
python3 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

---

## 3. Configure

Copy the example environment file and fill in your credentials:

```bash
cp .env.example .env
```

Edit `.env`:

```env
SPOTIFY_CLIENT_ID=your_client_id_here
SPOTIFY_CLIENT_SECRET=your_client_secret_here
SPOTIFY_REDIRECT_URI=http://127.0.0.1:8888/callback
```

`.env` is never committed and secrets are never hardcoded anywhere in the
source — everything is loaded via `python-dotenv` in `config.py`.

---

## 4. Run

```bash
python main.py
```

You will be walked through:

1. **How many source accounts?** — enter a number (e.g. `2`).
2. **Authenticate each source account** — a browser window opens for each
   account's Spotify login/consent screen. After granting access, each
   account's playlists are downloaded (progress bar shown) and backed up
   to `backups/source_1.json`, `backups/source_2.json`, etc.
3. **Choose merge options** — pick a strategy (preserve separately / merge
   by name / one giant playlist) and whether to remove duplicates within
   playlists and/or globally.
4. **Authenticate the destination account** — the account playlists will
   be written to.
5. **Upload** — playlists are created in the destination account and
   tracks are added in batches of 100, with a progress bar and automatic
   retries.
6. A **summary report** is printed and logged to `logs/app.log`.

### Example terminal output

```
=== Spotify Playlist Migrator & Merger ===

Step 1: Import playlists from source account(s).
How many source Spotify accounts do you want to import from? 2

--- Authenticating source account 1/2 (source_1) ---
[source_1] Downloading playlists: 100%|████████████| 18/18 [00:07<00:00,  2.4playlist/s]
[source_1] Backing up (18 playlists, 1423 tracks): 100%|████| 1/1 [00:00<00:00]

--- Authenticating source account 2/2 (source_2) ---
[source_2] Downloading playlists: 100%|████████████| 9/9 [00:03<00:00,  2.6playlist/s]
[source_2] Backing up (9 playlists, 612 tracks): 100%|████| 1/1 [00:00<00:00]

Step 2: Configure merge options.
How should playlists be combined?
  [1] Preserve all playlists separately
  [2] Merge playlists that share an identical name
  [3] Create one giant playlist with every unique track
Choose one of ['1', '2', '3']: 2
Remove duplicate tracks within each playlist? [Y/n]: y
Remove duplicate tracks globally (across all playlists)? [y/N]: n

Step 3: Merging playlists locally...
Prepared 23 playlist(s) for upload.

Step 4: Authenticate the destination account.
--- Authenticating source account (destination) ---

Step 5: Uploading playlists to the destination account...
Uploading playlists: 100%|████████████| 23/23 [00:41<00:00,  1.8s/playlist]

===== Spotify Merge Summary Report =====
Accounts processed:        2
Playlists downloaded:      27
Tracks downloaded:         2035
Duplicate tracks removed:  84
Playlists skipped:         0
Unavailable tracks:        6
Local tracks skipped:      3
Playlists created (dest):  23
Tracks uploaded:           1942
Tracks failed to upload:   0
=========================================
```

### Resuming an interrupted upload

If the process is killed or crashes mid-upload, simply run `python main.py`
again and go through the same source accounts and merge options. Upload
progress is tracked per playlist in `cache/upload_state.json`; playlists
already fully uploaded are skipped, and partially-uploaded playlists
continue adding tracks from where they stopped, instead of duplicating
tracks or playlists already created.

### Importing "Liked Songs" instead of (or in addition to) playlists

"Liked Songs" isn't actually a playlist in Spotify's data model — it's a
separate saved-tracks library with no playlist ID, description, or
public/private setting. This app treats it as a virtual, read-only
playlist named `"Liked Songs"` so it flows through the same
download/merge/upload pipeline as real playlists.

At the **"What do you want to import?"** prompt, choose:

- **Liked Songs only** — skips real playlists entirely; each source
  account contributes just its Liked Songs.
- **Both** — imports every real playlist *and* Liked Songs from each
  account.

Because every account's Liked Songs is named identically (`"Liked
Songs"`), choosing the **"Merge playlists that share an identical name"**
strategy at the next prompt will combine Liked Songs from every source
account into a single destination playlist — which is the right choice if
your goal is "take everyone's Liked Songs and merge them into one
playlist." Duplicate tracks across accounts are removed automatically if
you enable "remove duplicates globally."

If you instead choose "preserve all playlists separately," each account's
Liked Songs is kept as its own destination playlist, automatically
disambiguated as `"Liked Songs (source_1)"`, `"Liked Songs (source_2)"`,
etc.

---

## 5. Project Structure

```
spotify_merger/
│
├── main.py          # CLI entry point / workflow orchestration
├── auth.py          # SpotifyOAuth wrapper with per-account token caches
├── downloader.py     # Fetches playlists & tracks from a source account
├── uploader.py       # Recreates playlists in the destination account, resumable
├── merger.py          # Merge strategies + dedup logic
├── backup.py          # Save/load per-account JSON backups
├── models.py           # Track / Playlist / AccountData / MergeReport dataclasses
├── config.py            # .env-based configuration loading
├── utils.py               # Logging, retry/backoff, batching, filename sanitizing
├── requirements.txt
├── README.md
├── .env.example
├── backups/       # JSON backups of each source account's playlists
├── logs/           # app.log
└── cache/           # Per-account OAuth token caches + upload resume state
```

---

## 6. Spotify's February 2026 API Changes

Spotify rolled out a breaking Web API migration for "Development Mode" apps
(mandatory since March 9, 2026). Two parts of it are directly relevant here:

- **The app owner's account must have an active Spotify Premium
  subscription**, or Development Mode apps stop working entirely
  (independent of which accounts you're migrating playlists *between* —
  those can be free or Premium; only the account that created the app on
  the Developer Dashboard needs Premium).
- `POST /users/{user_id}/playlists` (creating a playlist for a specific
  user) was removed in favor of `POST /me/playlists` (creating a playlist
  for whichever account the access token belongs to). This app already
  uses the correct, current endpoint (`current_user_playlist_create` in
  Spotipy) — no action needed on your part, but if you ever see a `403
  Forbidden` on playlist creation with otherwise-correct scopes, this
  migration is almost always the cause. See [Spotify's migration
  guide](https://developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide)
  for the full list of changes.

---

## 7. Notes & Limitations

- **Local files** (tracks uploaded manually to Spotify, not in the
  catalog) cannot be re-added via the Web API and are skipped; they are
  counted in the final report.
- **Unavailable tracks** (removed from the catalog, region-restricted,
  etc.) are skipped but counted in the final report.
- Spotify rate-limits the API; the retry/backoff logic automatically
  respects `Retry-After` headers on HTTP 429 responses.
- Token caches (`cache/.cache-<label>`) contain sensitive refresh tokens —
  treat the `cache/` directory like a secret and don't commit it.
- Tested to comfortably handle libraries with **thousands of tracks and
  hundreds of playlists**; downloading/uploading are both paginated and
  batched appropriately for the Spotify API's limits.

---

## 7. Extending

- Add new merge strategies by extending `MergeStrategy` in `merger.py` and
  adding a branch in `PlaylistMerger.merge()`.
- Swap the CLI in `main.py` for a different interface (e.g. a GUI or web
  app) — all core logic (`auth`, `downloader`, `backup`, `merger`,
  `uploader`) is UI-agnostic and fully type-hinted for easy reuse.
