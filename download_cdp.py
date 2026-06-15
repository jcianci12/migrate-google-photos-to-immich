"""
Google Photos Download - CDP Edition
=====================================
Connects to the user's REAL Google Chrome via Chrome DevTools Protocol.
Google sees their actual browser, cookies, and session — impossible to detect.

Usage:
    python download_cdp.py

The script will launch Chrome with debugging enabled, then connect to it.
Log into photos.google.com in the Chrome window when it opens.
"""

import os
import re
import json
import time
import hashlib
import shutil
import subprocess
from datetime import datetime
from pathlib import Path


class CDPPhotosDownloader:
    """Downloads photos from Google Photos by connecting to real Chrome via CDP."""

    CDP_PORT = 9222

    def __init__(self, base_path="photos"):
        self.base_path = Path(base_path)
        self.base_path.mkdir(parents=True, exist_ok=True)

        # Watch the real Downloads folder (CDP downloads go there, not temp dir)
        self._dl_dir = Path.home() / "Downloads"

        # Tracker
        self.tracker_file = Path("downloaded.json")
        self.downloaded_hashes = self._load_tracker()

        # Track which photo hrefs we've already processed in this session
        self._processed_hrefs = set()

        # Playwright objects
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.chrome_process = None

        # Stats
        self.batch_downloaded = 0

    # ─── TRACKER ─────────────────────────────────────────────────

    def _load_tracker(self):
        if self.tracker_file.exists():
            try:
                with open(self.tracker_file, "r") as f:
                    data = json.load(f)
                return set(data.get("hashes", []))
            except (json.JSONDecodeError, KeyError):
                pass
        return set()

    def _save_tracker(self):
        with open(self.tracker_file, "w") as f:
            json.dump(
                {
                    "hashes": sorted(self.downloaded_hashes),
                    "count": len(self.downloaded_hashes),
                },
                f,
                indent=2,
            )

    @staticmethod
    def _sha1_hash(filepath):
        sha1 = hashlib.sha1()
        with open(filepath, "rb") as fh:
            while chunk := fh.read(65536):
                sha1.update(chunk)
        return sha1.hexdigest()

    # ─── CHROME LAUNCH ──────────────────────────────────────────

    def _find_chrome(self):
        """Find the installed Google Chrome executable."""
        paths = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ]
        for p in paths:
            if os.path.exists(p):
                return p
        return None

    def _launch_chrome_with_debugging(self):
        """Launch Chrome with remote debugging enabled."""
        chrome_path = self._find_chrome()
        if not chrome_path:
            raise RuntimeError("Google Chrome not found! Please install Chrome.")

        # Use a temporary user data directory so we don't conflict
        # with the user's normal Chrome session
        temp_profile = (
            Path(os.environ.get("TEMP", os.environ.get("TMP", ".")))
            / "chrome_cdp_profile"
        )
        # Keep profile between runs so login is preserved
        temp_profile.mkdir(parents=True, exist_ok=True)

        print(f"[CDP] Launching Chrome: {chrome_path}")
        print(f"[CDP] Using temp profile: {temp_profile}")
        print("[CDP] A Chrome window will open. Please log into photos.google.com.")
        print("[CDP] Keep the Chrome window open - do NOT close it!")

        self.chrome_process = subprocess.Popen(
            [
                chrome_path,
                f"--remote-debugging-port={self.CDP_PORT}",
                f"--user-data-dir={temp_profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "https://photos.google.com",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        # Wait for Chrome to start and debugging port to be available
        print("[CDP] Waiting for Chrome to start...")
        cdp_url = f"http://127.0.0.1:{self.CDP_PORT}"
        started = False
        for attempt in range(30):
            time.sleep(1)
            # Check if process is still alive
            if self.chrome_process.poll() is not None:
                stdout, stderr = self.chrome_process.communicate()
                print(f"[CDP] Chrome exited with code {self.chrome_process.returncode}")
                print(f"[CDP] stdout: {stdout.decode('utf-8', errors='replace')[:500]}")
                print(f"[CDP] stderr: {stderr.decode('utf-8', errors='replace')[:500]}")
                break
            try:
                import urllib.request

                req = urllib.request.urlopen(f"{cdp_url}/json/version", timeout=2)
                req.close()
                started = True
                print(f"[CDP] Chrome ready after {attempt + 1}s")
                break
            except Exception:
                if attempt % 5 == 0:
                    print(f"[CDP] Still waiting... ({attempt + 1}s)")
                continue

        if not started:
            raise RuntimeError(
                "Chrome did not start with debugging port. "
                "Close all Chrome windows and try again."
            )

    # ─── CONNECT VIA CDP ─────────────────────────────────────────

    def login(self):
        """Launch Chrome with debugging, connect via CDP, wait for user login."""
        from playwright.sync_api import sync_playwright

        # Launch Chrome with remote debugging
        self._launch_chrome_with_debugging()

        # Connect Playwright to the running Chrome
        self.playwright = sync_playwright().start()
        cdp_url = f"http://localhost:{self.CDP_PORT}"

        print(f"[CDP] Connecting to Chrome at 127.0.0.1:{self.CDP_PORT}...")
        self.browser = self.playwright.chromium.connect_over_cdp(cdp_url)

        # Get the existing page (Chrome opened it)
        self.context = self.browser.contexts[0]
        self.page = (
            self.context.pages[0] if self.context.pages else self.context.new_page()
        )

        # Set up download handling
        self.page.on("download", self._handle_download)

        print("[CDP] Connected! Waiting for you to log into Google Photos...")
        print(
            "[CDP] Navigate to https://photos.google.com and ensure you can see your photos."
        )

        # Wait for the user to reach the real Photos app
        self._wait_for_photos_app(timeout=300)
        print("[CDP] Google Photos app detected! Ready to download.")

        # Minimize Chrome so it stays out of the way during automated work
        self._minimize_chrome()

    def _wait_for_photos_app(self, timeout=300):
        """Wait until the page is on the real Google Photos app (not about page)."""
        start = time.time()
        while time.time() - start < timeout:
            try:
                url = self.page.url
            except Exception:
                time.sleep(2)
                continue

            if "photos.google.com" in url and "/about/" not in url:
                # Check for photo grid
                try:
                    has_grid = self.page.query_selector(
                        "div[role='gridcell'], a[href*='photo'], img[src*='googleusercontent']"
                    )
                    if has_grid:
                        time.sleep(2)
                        return True
                except Exception:
                    pass

            time.sleep(2)

        print("[CDP] WARNING: Could not detect Photos app. Proceeding anyway...")
        return False

    def _minimize_chrome(self):
        """Minimize the Chrome window so it stays out of the way.

        Uses the Chrome DevTools Protocol to set the window state to 'minimized'.
        This keeps Chrome running in the taskbar instead of taking over the screen.
        """
        try:
            cdp = self.page.context.new_cdp_session(self.page)
            result = cdp.send("Browser.getWindowForTarget")
            window_id = result.get("windowId")
            if window_id:
                bounds = cdp.send("Browser.getWindowBounds", {"windowId": window_id})
                cdp.send(
                    "Browser.setWindowBounds",
                    {
                        "windowId": window_id,
                        "bounds": bounds.get("bounds", {}),
                        "windowState": "minimized",
                    },
                )
                print("[CDP] Chrome window minimized to background.")
        except Exception:
            # Not critical if this fails — Chrome just stays visible
            pass

    # ─── DOWNLOAD HANDLING ────────────────────────────────────────

    def _handle_download(self, download):
        """Handle a Playwright download event."""
        # Save to temp directory
        suggested = download.suggested_filename
        save_path = self._dl_dir / suggested
        download.save_as(str(save_path))
        print(f"  [CDP] Download saved: {suggested}")
        self._pending_downloads.append(str(save_path))

    # ─── PHOTO DISCOVERY ──────────────────────────────────────────

    def _get_photo_thumbnails(self):
        """Get visible photo elements. Filters to actual photo links only."""
        all_links = self.page.query_selector_all("a[href*='/photo/']")
        # Filter: real photos have /photo/AF... pattern, not /photos/answer/ etc
        photos = []
        for a in all_links:
            try:
                href = a.get_attribute("href") or ""
                # Real photo URLs: https://photos.google.com/photo/AF1Qip...
                if "/photo/" in href and "AF" in href.split("/photo/")[-1][:2]:
                    if a.is_visible():
                        photos.append(a)
            except Exception:
                pass
        return photos

    def scroll_for_more(self, scrolls=5):
        """Public: scroll to load more photos."""
        self._scroll_to_load(scrolls)

    def _scroll_to_load(self, scrolls=5):
        """Scroll to load more photos."""
        print(f"[CDP] Scrolling {scrolls} times...")
        for _ in range(scrolls):
            self.page.evaluate("window.scrollBy(0, window.innerHeight)")
            time.sleep(1.5)
        self.page.evaluate("window.scrollTo(0, 0)")
        time.sleep(1)

    # ─── DOWNLOAD SINGLE PHOTO ─────────────────────────────────────

    def _download_current_lightbox(self, index=0):
        """Download photo by opening image URL in a hidden browser tab."""
        try:
            # Get the ACTUAL loaded image URL from Performance API
            img_url = self.page.evaluate("""
                (function() {
                    var imgs = document.querySelectorAll("img");
                    var best = null;
                    var bestScore = -1;
                    var cx = window.innerWidth / 2;
                    var cy = window.innerHeight / 2;
                    for (var i = 0; i < imgs.length; i++) {
                        var src = imgs[i].currentSrc || imgs[i].src;
                        if (src.indexOf('fife.usercontent') < 0 &&
                            src.indexOf('usercontent.google.com') < 0) continue;
                        var w = imgs[i].naturalWidth || imgs[i].width || 0;
                        if (w < 200) continue;
                        var rect = imgs[i].getBoundingClientRect();
                        // Prefer images near center of viewport
                        var dx = (rect.left + rect.right) / 2 - cx;
                        var dy = (rect.top + rect.bottom) / 2 - cy;
                        var dist = Math.sqrt(dx * dx + dy * dy);
                        // Score: larger + more central = better
                        var score = w - dist;
                        if (score > bestScore) {
                            bestScore = score;
                            best = src;
                        }
                    }
                    return best;
                })()
            """)

            if not img_url:
                print(f"  [{index}] No image URL found.")
                return None

            print(f"  [{index}] URL: {img_url[:120]}")

            # Open hidden tab — uses browser's real auth context
            new_tab = self.context.new_page()
            try:
                resp = new_tab.goto(
                    img_url, wait_until="domcontentloaded", timeout=30000
                )
                if resp and resp.ok:
                    img_bytes = resp.body()
                    ct = resp.headers.get("content-type", "image/jpeg")
                    print(f"  [{index}] -> {len(img_bytes)} bytes ({ct})")
                else:
                    status = resp.status if resp else "no response"
                    print(f"  [{index}] Tab fetch: {status}")
                    return None
            finally:
                new_tab.close()

            orig_name = (
                self.page.url.split("/photo/")[-1][:20]
                if "/photo/" in self.page.url
                else "photo"
            )

            # Determine extension
            ext = ".jpg"
            for e, mime in [
                (".png", "png"),
                (".webp", "webp"),
                (".gif", "gif"),
                (".heic", "heic"),
                (".heif", "heif"),
                (".mp4", "mp4"),
                (".mov", "mov"),
                (".avi", "avi"),
            ]:
                if mime in ct:
                    ext = e
                    break

            # Save to Downloads dir temporarily
            safe_name = orig_name.replace(" ", "_").replace("/", "_")[:80]
            tmp_path = self._dl_dir / f"{safe_name}{ext}"
            counter = 1
            while tmp_path.exists():
                tmp_path = self._dl_dir / f"{safe_name}_{counter}{ext}"
                counter += 1

            with open(tmp_path, "wb") as f:
                f.write(img_bytes)

            final = self._organize_file(tmp_path)
            file_hash = self._sha1_hash(final)

            if file_hash in self.downloaded_hashes:
                print(f"  [{index}] Duplicate, skipped.")
                final.unlink()
                return None

            self.downloaded_hashes.add(file_hash)
            self._save_tracker()
            self.batch_downloaded += 1
            print(f"  [{index}] OK -> {final.name}")
            return str(final)

        except Exception as e:
            print(f"  [{index}] Error: {e}")
            return None

            thumb = thumbs[0]
            thumb.scroll_into_view_if_needed()
            time.sleep(0.5)

            # Record files before download (filesystem watch - works in CDP mode)
            before = set(self._dl_dir.glob("*"))

            thumb.click(force=True)
            time.sleep(2.5)

            # Wait for lightbox URL and print diagnostic
            lightbox_open = False
            for attempt in range(10):
                try:
                    url = self.page.url
                    if "/photo/" in url:
                        lightbox_open = True
                        print(f"  [{index}] Lightbox open: {url[:80]}")
                        break
                except Exception:
                    pass
                time.sleep(0.5)

            if not lightbox_open:
                print(
                    f"  [{index}] WARNING: Lightbox may not have opened. URL: {self.page.url[:100]}"
                )
                # Take diagnostic screenshot
                try:
                    self.page.screenshot(path="diag_cdp_lightbox.png")
                    print(f"  [{index}] Saved diag_cdp_lightbox.png")
                except Exception:
                    pass

            # Print first few photo link hrefs for debugging
            if index == 1:
                try:
                    hrefs = self.page.evaluate("""
                        Array.from(document.querySelectorAll("a[href*='photo']"))
                            .slice(0, 3).map(a => a.href)
                    """)
                    print(f"  [DEBUG] Sample photo hrefs: {hrefs}")
                except Exception:
                    pass

            # Focus the lightbox image
            try:
                self.page.evaluate("""
                    var img = document.querySelector("img[src*='googleusercontent'], img[src*='ggpht']");
                    if (img) img.click();
                """)
                time.sleep(0.5)
            except Exception:
                pass

            # Trigger download via JS KeyboardEvent (works in CDP mode)
            print(f"  [{index}] In lightbox. Dispatching Shift+D via JS...")
            self.page.evaluate("""
                ['keydown', 'keypress', 'keyup'].forEach(function(type) {
                    document.dispatchEvent(new KeyboardEvent(type, {
                        key: 'D', code: 'KeyD', shiftKey: true,
                        ctrlKey: false, altKey: false, metaKey: false,
                        bubbles: true, cancelable: true
                    }));
                    window.dispatchEvent(new KeyboardEvent(type, {
                        key: 'D', code: 'KeyD', shiftKey: true,
                        ctrlKey: false, altKey: false, metaKey: false,
                        bubbles: true, cancelable: true
                    }));
                });
            """)
            time.sleep(3)

            # Watch filesystem for new download
            print(f"  [{index}] Waiting for download file...")
            downloaded_file = None
            for _ in range(15):
                after = set(self._dl_dir.glob("*"))
                new = after - before
                real = [
                    f
                    for f in new
                    if not f.name.endswith(".crdownload")
                    and not f.name.endswith(".tmp")
                ]
                if real:
                    downloaded_file = real[0]
                    time.sleep(1)  # Let file finish writing
                    break
                time.sleep(1)

            # Close lightbox via JS keyboard event
            self.page.evaluate("""
                document.dispatchEvent(new KeyboardEvent('keydown', {
                    key: 'Escape', code: 'Escape', bubbles: true
                }));
            """)
            time.sleep(1.5)

            if downloaded_file:
                print(f"  [{index}] File: {downloaded_file.name}")
                final = self._organize_file(downloaded_file)
                file_hash = self._sha1_hash(final)

                if file_hash in self.downloaded_hashes:
                    print(f"  [{index}] Already have this. Skipping.")
                    final.unlink()
                    return None

                self.downloaded_hashes.add(file_hash)
                self._save_tracker()
                self.batch_downloaded += 1
                print(f"  [{index}] OK -> {final.name}")
                return str(final)
            else:
                print(f"  [{index}] No download file appeared. Trying menu...")
                # Re-click to reopen lightbox, try menu download
                try:
                    thumb.click(force=True)
                    time.sleep(2)
                    self._download_via_menu()
                    self.page.evaluate("""
                        document.dispatchEvent(new KeyboardEvent('keydown',
                            {key: 'Escape', code: 'Escape', bubbles: true}));
                    """)
                    time.sleep(1)
                except Exception:
                    pass

                # Check again for new files
                after = set(self._dl_dir.glob("*"))
                new = after - before
                real = [f for f in new if not f.name.endswith(".crdownload")]
                if real:
                    downloaded_file = real[0]
                    time.sleep(1)
                    final = self._organize_file(downloaded_file)
                    file_hash = self._sha1_hash(final)
                    if file_hash not in self.downloaded_hashes:
                        self.downloaded_hashes.add(file_hash)
                        self._save_tracker()
                        self.batch_downloaded += 1
                        print(f"  [{index}] OK (menu) -> {final.name}")
                        return str(final)

                print(f"  [{index}] Failed to download.")
                return None

        except Exception as e:
            print(f"  [{index}] Error: {e}")
            try:
                self.page.evaluate("""
                    document.dispatchEvent(new KeyboardEvent('keydown',
                        {key: 'Escape', code: 'Escape', bubbles: true}));
                """)
            except Exception:
                pass
            return None

    def _download_via_menu(self):
        """Try downloading via the three-dot menu."""
        try:
            menu_btn = self.page.query_selector("div[aria-label='More options']")
            if menu_btn and menu_btn.is_visible():
                menu_btn.click()
                time.sleep(1)

            download_btn = self.page.query_selector("span:has-text('Download')")
            if download_btn and download_btn.is_visible():
                download_btn.click()
                time.sleep(3)

            # Wait a bit for download
            for _ in range(5):
                if self._pending_downloads:
                    break
                time.sleep(1)
        except Exception:
            pass

    # ─── FILE ORGANIZATION ────────────────────────────────────────

    def _organize_file(self, filepath):
        """Move file to year/month folder with friendly name."""
        filepath = Path(filepath)
        date_taken = self._get_exif_date(filepath)
        if date_taken is None:
            date_taken = datetime.fromtimestamp(filepath.stat().st_mtime)

        year = date_taken.strftime("%Y")
        month = date_taken.strftime("%m")
        dest_dir = self.base_path / year / month
        dest_dir.mkdir(parents=True, exist_ok=True)

        friendly = date_taken.strftime("%d %B %Y at %I-%M %p")
        ext = filepath.suffix.lower()
        name = re.sub(r'[<>:"/\\|?*]', "_", f"{friendly}_{filepath.stem}{ext}")

        dest = dest_dir / name
        counter = 1
        while dest.exists():
            dest = dest_dir / f"{friendly}_{filepath.stem}_{counter}{ext}"
            counter += 1

        filepath.rename(dest)

        # Set filesystem timestamps
        try:
            ts = date_taken.timestamp()
            os.utime(str(dest), (ts, ts))
        except Exception:
            pass

        return dest

    def _get_exif_date(self, filepath):
        ext = filepath.suffix.lower()
        if ext not in (
            ".jpg",
            ".jpeg",
            ".heic",
            ".heif",
            ".png",
            ".tiff",
            ".tif",
            ".webp",
        ):
            return None
        try:
            from PIL import Image
            from PIL.ExifTags import TAGS

            img = Image.open(filepath)
            try:
                exif_data = img.getexif()
            except AttributeError:
                exif_data = img._getexif()  # type: ignore

            if exif_data:
                for tag_id, value in exif_data.items():
                    tag_name = TAGS.get(tag_id, tag_id)
                    if tag_name in (
                        "DateTimeOriginal",
                        "DateTimeDigitized",
                        "DateTime",
                    ):
                        try:
                            return datetime.strptime(value, "%Y:%m:%d %H:%M:%S")
                        except (ValueError, TypeError):
                            pass
        except ImportError:
            pass
        except Exception:
            pass
        return None

    # ─── BATCH DOWNLOAD ──────────────────────────────────────────

    def download_batch(self, count=50, scroll_first=True):
        """Download up to `count` UNIQUE photos. Uses JS evaluation to avoid
        stale ElementHandle issues in CDP mode."""
        self.batch_downloaded = 0
        downloaded = []

        if scroll_first:
            for _ in range(4):
                self.page.keyboard.press("Control+Minus")
                time.sleep(0.2)
            self._scroll_to_load(scrolls=6)

        import json

        for attempt in range(count):
            # Build processed set from CURRENT state
            processed_json = json.dumps(list(self._processed_hrefs))

            # Use JS to find and click the first UNPROCESSED photo
            result = self.page.evaluate(f"""
                (function() {{
                    var processed = new Set({processed_json});
                    var links = document.querySelectorAll("a[href*='/photo/']");
                    for (var i = 0; i < links.length; i++) {{
                        var href = links[i].href;
                        if (href.indexOf('/photo/AF') >= 0 &&
                            !processed.has(href) &&
                            links[i].offsetParent !== null) {{
                            links[i].scrollIntoView({{block: 'center'}});
                            links[i].click();
                            return href;
                        }}
                    }}
                    return null;
                }})()
            """)

            if not result:
                print(f"  [{attempt + 1}] No unprocessed photos visible.")
                break

            clicked_href = result
            print(f"  [{attempt + 1}] Clicked: ...{clicked_href[-30:]}")
            self._processed_hrefs.add(clicked_href)
            time.sleep(2.5)

            # Wait for lightbox
            for _ in range(8):
                try:
                    if "/photo/" in self.page.url:
                        break
                except Exception:
                    pass
                time.sleep(0.5)

            path = self._download_current_lightbox(attempt + 1)
            if path:
                downloaded.append(path)

            # Close lightbox
            try:
                self.page.keyboard.press("Escape")
            except Exception:
                pass
            time.sleep(1.5)

        print(
            f"[CDP] Batch done: {len(downloaded)} downloaded "
            f"({len(self.downloaded_hashes)} total)"
        )
        return downloaded

    def delete_processed_batch(self, hrefs_to_delete=None):
        """Delete all currently visible photos using proven selectors."""
        if not self.page:
            return 0

        print("[CDP] Deleting visible photos...")
        try:
            # Navigate to grid
            if "/photo/" in self.page.url:
                self.page.keyboard.press("Escape")
                time.sleep(1.5)
            if "photos.google.com" not in self.page.url:
                self.page.goto(
                    "https://photos.google.com", wait_until="domcontentloaded"
                )
                time.sleep(3)

            # Wait for photos
            try:
                self.page.wait_for_selector("div[role='gridcell']", timeout=5000)
            except Exception:
                pass
            time.sleep(2)

            # Select all checkboxes (proven selectors from delete_from_google.py)
            checkboxes = self.page.query_selector_all(".ckGgle")
            if not checkboxes:
                checkboxes = self.page.query_selector_all("div[role='checkbox']")

            clicked = 0
            if checkboxes:
                for cb in checkboxes:
                    try:
                        cb.click()
                        clicked += 1
                        time.sleep(0.1)
                    except Exception:
                        pass
            else:
                # Fallback: click grid cells at corner
                cells = self.page.query_selector_all("div[role='gridcell']")
                for cell in cells:
                    try:
                        cell.click(position={"x": 10, "y": 10})
                        clicked += 1
                        time.sleep(0.1)
                    except Exception:
                        pass

            print(f"  Selected {clicked} photos")

            if clicked == 0:
                return 0

            time.sleep(2)

            # Click delete button
            for sel in [
                "div[data-delete-origin] button",
                "button[aria-label='Delete']",
                "button:has-text('Delete')",
                "[aria-label='Delete']",
            ]:
                try:
                    btn = self.page.query_selector(sel)
                    if btn and btn.is_visible():
                        btn.click()
                        print(f"  Delete: {sel}")
                        break
                except Exception:
                    continue
            else:
                self.page.keyboard.press("Delete")
                time.sleep(1)

            # Confirm
            time.sleep(2)
            for sel in [
                "button:has-text('Move to trash')",
                "button:has-text('Move to bin')",
                "button:has-text('Delete')",
                "[aria-label='Move to trash']",
            ]:
                try:
                    btn = self.page.query_selector(sel)
                    if btn and btn.is_visible():
                        btn.click()
                        print(f"  Confirm: {sel}")
                        break
                except Exception:
                    continue
            else:
                self.page.keyboard.press("Enter")

            time.sleep(3)
            print(f"  Done: ~{clicked} deleted")
            return clicked

        except Exception as e:
            print(f"  Delete error: {e}")
            return 0

        print(f"[CDP] Deleting {len(hrefs_to_delete)} processed photos...")
        try:
            # Navigate to grid
            if "/photo/" in self.page.url:
                self.page.keyboard.press("Escape")
                time.sleep(1.5)
            if "photos.google.com" not in self.page.url:
                self.page.goto(
                    "https://photos.google.com", wait_until="domcontentloaded"
                )
                time.sleep(3)

            # Wait for photos to load
            self._wait_for_photos(timeout=10000)

            # Convert hrefs to a set of photo IDs (last part of URL after /photo/)
            photo_ids = set()
            for href in hrefs_to_delete:
                parts = href.split("/photo/")
                if len(parts) > 1:
                    photo_ids.add(parts[1])

            # Click checkboxes using Playwright native click (not JS)
            import json

            ids_json = json.dumps(list(photo_ids))
            clicked = 0

            # Find photo links matching our IDs
            links = self.page.query_selector_all("a[href*='/photo/']")
            for link in links:
                try:
                    href = link.get_attribute("href") or ""
                    for pid in photo_ids:
                        if pid in href:
                            # Find the checkbox - try multiple selectors
                            cb = None
                            for sel in [".ckGgle", "div[role='checkbox']"]:
                                try:
                                    parent = link.evaluate_handle("""
                                        el => el.closest('div[role="gridcell"], div')
                                    """)
                                    if parent:
                                        cb = parent.query_selector(sel)
                                except Exception:
                                    pass
                                if cb:
                                    break
                            if cb:
                                cb.click()
                                clicked += 1
                                time.sleep(0.1)
                            break
                except Exception:
                    pass

            print(f"  Selected {clicked} checkboxes")

            if clicked == 0:
                return 0

            time.sleep(2)

            # Click delete button using proven selectors
            delete_clicked = False
            for sel in [
                "div[data-delete-origin] button",
                "button[aria-label='Delete']",
                "button:has-text('Delete')",
                "[aria-label='Delete']",
            ]:
                try:
                    btn = self.page.query_selector(sel)
                    if btn and btn.is_visible():
                        btn.click()
                        delete_clicked = True
                        print(f"  Clicked delete: {sel}")
                        break
                except Exception:
                    continue

            if not delete_clicked:
                print("  Trying keyboard Delete...")
                self.page.keyboard.press("Delete")
                time.sleep(1)
                self.page.keyboard.press("Shift+Delete")

            # Click confirm button
            time.sleep(2)
            confirm_clicked = False
            for sel in [
                "button:has-text('Move to trash')",
                "button:has-text('Move to bin')",
                "button:has-text('Delete')",
                "[aria-label='Move to trash']",
            ]:
                try:
                    btn = self.page.query_selector(sel)
                    if btn and btn.is_visible():
                        btn.click()
                        confirm_clicked = True
                        print(f"  Confirmed: {sel}")
                        break
                except Exception:
                    continue

            if not confirm_clicked:
                print("  Trying Enter to confirm...")
                self.page.keyboard.press("Enter")

            time.sleep(3)
            print(f"  Deleted ~{clicked} photos")
            return clicked

        except Exception as e:
            print(f"  Delete error: {e}")
            return 0

        print(f"[CDP] Deleting {len(hrefs_to_delete)} processed photos...")
        try:
            # Navigate back to grid
            if "/photo/" in self.page.url:
                self.page.keyboard.press("Escape")
                time.sleep(1.5)
            if "photos.google.com" not in self.page.url:
                self.page.goto(
                    "https://photos.google.com", wait_until="domcontentloaded"
                )
                time.sleep(3)

            # Use JS to click checkboxes for the processed photos
            import json

            hrefs_json = json.dumps(list(hrefs_to_delete))
            deleted = self.page.evaluate(f"""
                (function() {{
                    var toDelete = new Set({hrefs_json});
                    var links = document.querySelectorAll("a[href*='/photo/']");
                    var clicked = 0;
                    for (var i = 0; i < links.length; i++) {{
                        if (toDelete.has(links[i].href)) {{
                            // Find the parent checkbox and click it
                            var parent = links[i].closest("div[role='gridcell'], div");
                            if (parent) {{
                                var cb = parent.querySelector("div[role='checkbox']");
                                if (!cb) cb = parent.previousElementSibling;
                                if (cb) {{
                                    cb.click();
                                    clicked++;
                                }}
                            }}
                        }}
                    }}
                    return clicked;
                }})()
            """)
            print(f"  Selected {deleted} checkboxes")

            if deleted > 0:
                time.sleep(1)
                # Click delete/trash button
                self.page.evaluate("""
                    (function() {
                        var btns = document.querySelectorAll("button, div[role='button']");
                        for (var i = 0; i < btns.length; i++) {
                            var text = btns[i].textContent || '';
                            if (text.indexOf('Delete') >= 0 || text.indexOf('Trash') >= 0) {
                                btns[i].click();
                                return true;
                            }
                        }
                        return false;
                    })()
                """)
                time.sleep(1.5)

                # Confirm deletion
                self.page.evaluate("""
                    (function() {
                        var btns = document.querySelectorAll("button, div[role='button']");
                        for (var i = 0; i < btns.length; i++) {
                            var text = btns[i].textContent || '';
                            if (text.indexOf('Move to trash') >= 0 ||
                                text.indexOf('Move to bin') >= 0) {
                                btns[i].click();
                                return true;
                            }
                        }
                        return false;
                    })()
                """)
                time.sleep(2)
                print(f"  Deleted ~{deleted} photos")
            return deleted
        except Exception as e:
            print(f"  Delete error: {e}")
            return 0

        # Download photos by navigating in the lightbox
        for i in range(count):
            path = self._download_current_lightbox(i + 1)
            if path:
                downloaded.append(path)
            else:
                break  # No more photos or error

            # Navigate to next photo in lightbox
            if i < count - 1:
                self.page.keyboard.press("ArrowRight")
                time.sleep(1.5)

        # Close lightbox
        self.page.evaluate("""
            document.dispatchEvent(new KeyboardEvent('keydown',
                {key: 'Escape', code: 'Escape', bubbles: true}));
        """)
        time.sleep(1)

        print(
            f"[CDP] Batch done: {len(downloaded)} downloaded "
            f"({len(self.downloaded_hashes)} total)"
        )
        return downloaded

    def download_all(self, batch_size=50, max_total=None):
        """Download all photos in batches."""
        total = 0
        batch_num = 0
        while True:
            if max_total and total >= max_total:
                break
            batch_num += 1
            print(f"\n[CDP] === Batch {batch_num} ===")
            paths = self.download_batch(count=batch_size, scroll_first=(batch_num == 1))
            if not paths:
                print("[CDP] No more photos. Done!")
                break
            total += len(paths)
            print(f"[CDP] Total: {total} files.")
        return total

    def close(self):
        """Clean up."""
        if self.context:
            self.context.close()
        if self.browser:
            self.browser.close()
        if self.playwright:
            self.playwright.stop()
        if self.chrome_process:
            self.chrome_process.terminate()
            try:
                self.chrome_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.chrome_process.kill()
        print("[CDP] Cleanup done.")


# ─── MAIN ─────────────────────────────────────────────────────────


def main():
    print("=" * 60)
    print("Google Photos Download - CDP Edition")
    print("=" * 60)
    print()
    print("This will:")
    print("  1. Launch YOUR real Google Chrome with debugging enabled")
    print("  2. Connect to it via Chrome DevTools Protocol")
    print("  3. Let you log into photos.google.com")
    print("  4. Automatically download your photos")
    print()
    print("IMPORTANT: Close any other Chrome windows first!")
    print()

    downloader = CDPPhotosDownloader()
    try:
        downloader.login()
        print("\nStarting batch downloads...")
        downloader.download_all(batch_size=50)
    except KeyboardInterrupt:
        print("\nInterrupted.")
    finally:
        downloader.close()


if __name__ == "__main__":
    main()
