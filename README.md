# Google Photos → Immich Migrator

**Download your Google Photos library and upload it all to your Immich server — automatically.**

## What It Does

- **Downloads** your photos and videos from Google Photos at full resolution
- **Uploads** them to your Immich server via the Immich API
- **Skips duplicates** automatically using SHA1 checksums (no double-uploading)
- **Organizes** photos into `year/month/` folders with friendly filenames
- **Deletes** photos from Google Photos after a successful upload (optional — you choose)
- **Resumes** interrupted runs — state is saved, so you can stop and restart anytime
- **Runs in batches** — downloads N photos, uploads them, verifies them, then repeats

## Prerequisites

- **Python 3.8 or newer**
- **Google Chrome** installed (it launches your real Chrome — no headless trickery)
- **An Immich server** running somewhere you can reach
- Playwright will install its own Chromium browser driver (but you still need real Chrome)

## Setup (Step by Step)

### 1. Clone the repo

```bash
git clone <repo-url>
cd "google photos downloader"
```

### 2. Create a virtual environment

```bash
python -m venv venv
```

### 3. Activate the virtual environment

**Windows (PowerShell):**
```powershell
.\venv\Scripts\Activate.ps1
```

**Windows (Command Prompt):**
```cmd
venv\Scripts\activate.bat
```

**macOS / Linux:**
```bash
source venv/bin/activate
```

### 4. Install dependencies

```bash
pip install -r requirements.txt
```

### 5. Install Playwright's Chromium browser

```bash
playwright install chromium
```

### 6. Create your `.env` file

**Windows:**
```cmd
copy .env.example .env
```

**macOS / Linux:**
```bash
cp .env.example .env
```

### 7. Edit `.env` with your settings

Open `.env` in any text editor. You need to change at least these two:

```
IMMICH_SERVER_URL=https://your-immich-server.com
IMMICH_API_KEY=your_api_key_here
```

The other settings have sensible defaults:

| Setting       | Default              | What it does                           |
|---------------|----------------------|----------------------------------------|
| `BATCH_SIZE`  | `50`                 | Photos per batch (download then upload) |
| `DOWNLOAD_DIR`| `photos`             | Where downloaded photos are saved       |
| `STATE_FILE`  | `pipeline_state.json`| Tracks progress for resuming            |
| `LOG_FILE`    | `pipeline.log`       | Detailed log file                       |

## How to Get an Immich API Key

1. Open your Immich server in a web browser
2. Click your profile picture (top right) → **Account Settings**
3. Click **API Keys** in the sidebar
4. Click **Create New**
5. Give it a name (e.g. "Google Photos Migrator") and copy the key
6. Paste that key into your `.env` file as `IMMICH_API_KEY`

## Usage

All commands are run from the project folder with your virtual environment activated.

### Full pipeline (download + upload)

```bash
python pipeline.py
```

### Download only (skip Immich)

```bash
python pipeline.py --download-only
```

### Upload only (upload already-downloaded files)

```bash
python pipeline.py --upload-only
```

### Delete from Google Photos (after everything is safely uploaded)

```bash
python pipeline.py --delete
```

> You'll be asked to type `YES DELETE` to confirm. This cannot be undone.

### Custom batch size

```bash
python pipeline.py --batch-size 100
```

### Combine options

```bash
# Full download + upload with larger batches
python pipeline.py --batch-size 50

# Download only with custom batch size
python pipeline.py --download-only --batch-size 25

# Custom state file path
python pipeline.py --state-file my_custom_state.json
```

### Full list of options

```
--batch-size N     Number of photos per batch (default: from .env or 50)
--download-only    Only download from Google Photos, skip Immich
--upload-only      Only upload already-downloaded files to Immich
--delete           Delete photos from Google Photos (requires confirmation)
--threads N        Number of download threads (default: half your CPU cores)
--state-file PATH  Path to state file (default: pipeline_state.json)
```

## How It Works

The pipeline runs in three stages:

### Stage 1 — Login
Chrome opens with remote debugging enabled. You log into Google Photos in that Chrome window. Once you can see your photo grid, the script detects it automatically and moves on. Your browser profile is saved so you won't need to log in again on future runs.

### Stage 2 — Batched Download + Upload + Verify
The script scrolls through your Google Photos library, clicks photos to open them in the lightbox, extracts the full-resolution image URLs directly from the page (via Chrome DevTools Protocol), downloads them, and organizes them into `year/month/` folders with EXIF-based or file-date-based names. After each batch is downloaded, those files are uploaded to Immich. Uploads are verified by checking the Immich API to confirm every file arrived safely. Duplicates are automatically skipped using SHA1 checksum tracking.

### Stage 3 — Delete (optional)
If you use `--delete`, Playwright opens a browser to photos.google.com, selects all visible photos, and moves them to trash. It repeats until no photos remain. This stage requires you to type `YES DELETE` as confirmation — there's no way to do this accidentally.

### Resume
If the pipeline is interrupted (Ctrl+C, crash, power outage, etc.), the `pipeline_state.json` file saves exactly where you were. Just run the same command again and it picks up right where it left off.

## FAQ / Troubleshooting

### The first run opens Chrome and waits. What do I do?

Log into your Google account in the Chrome window that appears. Navigate to your Google Photos page. Once your photo grid is visible, the script detects it and continues automatically. This happens once — your login is saved for future runs.

### Chrome doesn't open or says the port is in use

Check if port 9222 is already in use:

```powershell
# Windows PowerShell
netstat -ano | findstr :9222
```

```bash
# macOS / Linux
lsof -i :9222
```

If something is using it, close all Chrome windows and try again. You can also kill Chrome with:

**Windows:**
```cmd
taskkill /F /IM chrome.exe
```

### How do I start fresh?

Delete these files to reset all progress:

- `pipeline_state.json` — resets the pipeline stage
- `downloaded.json` — forgets which files have been downloaded
- `uploaded_to_immich.json` — forgets which files have been uploaded

Then run the pipeline again. It will start from scratch.

### The download seems stuck or slow

Downloading full-resolution photos one by one through the browser is inherently slow — each photo takes a few seconds. For a library of thousands of photos, expect this to run for a while. The good news: it's fully resumable, so you can let it run overnight and pick up where it stopped.

### Can I run this on a headless server?

The CDP downloader launches a real Chrome window and requires you to see it for the initial login. After login, the window is minimized to the taskbar. Running entirely headless isn't supported because Google Photos requires a real browser session for authentication.

### My Immich uploads keep failing

Check that:
- Your Immich server is reachable from the machine running the script
- The API key has upload permissions
- The server has enough disk space
- The URL in your `.env` doesn't have a trailing slash (the script handles this, but it's good practice)

### I ran `--delete` but photos are still in Google Photos "Trash"

That's expected. Google Photos moves deleted items to Trash for 60 days before permanently deleting them. You can empty your Trash manually at [photos.google.com/trash](https://photos.google.com/trash) if you want to free up space immediately.

## License

GNU General Public License v3.0 — see the LICENSE file for details.
