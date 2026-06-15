"""Google Photos Delete Module - Automates deletion via Playwright browser automation.

Since the Google Photos API does not support deleting photos, we use Playwright
to automate the web UI, replicating the logic from mrishab/google-photos-delete-tool.
"""

import os
import time
import json
from pathlib import Path

# Playwright will be imported at runtime after install check


class GooglePhotosDeleter:
    """Automates deletion of photos from photos.google.com using Playwright."""

    def __init__(self, profile_dir="browser_profile", headless=False):
        self.profile_dir = Path(profile_dir)
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.headless = headless
        self.browser = None
        self.context = None
        self.page = None

    def _ensure_playwright(self):
        """Ensure Playwright and browsers are installed."""
        try:
            from playwright.sync_api import sync_playwright

            return sync_playwright
        except ImportError:
            print(
                "Playwright not installed. Install with: pip install playwright && playwright install chromium"
            )
            raise

    def login(self, save_state=True):
        """Open browser and let user log into Google Photos.
        Saves browser state for future runs so login is not needed again."""
        sync_playwright = self._ensure_playwright()

        state_file = self.profile_dir / "state.json"

        self.playwright = sync_playwright().start()

        if state_file.exists() and save_state:
            print("Loading saved browser session (no login needed)...")
            self.context = self.playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir / "chromium_data"),
                headless=self.headless,
                viewport={"width": 1280, "height": 900},
            )
        else:
            print("Launching browser for login...")
            print("Please log into your Google account in the browser window.")
            print(
                "Navigate to https://photos.google.com and ensure you can see your photos."
            )
            print("Then return here and press Enter to continue...")

            self.context = self.playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir / "chromium_data"),
                headless=False,  # Must be visible for login
                viewport={"width": 1280, "height": 900},
            )

            self.page = (
                self.context.pages[0] if self.context.pages else self.context.new_page()
            )
            self.page.goto("https://photos.google.com", wait_until="domcontentloaded")

            input("\nPress Enter when you are logged in and can see your photos...")

        self.page = (
            self.context.pages[0] if self.context.pages else self.context.new_page()
        )

    def _wait_for_photos(self, timeout=30000):
        """Wait for photo thumbnails to load on the page."""
        try:
            # Wait for the photo grid to appear
            self.page.wait_for_selector("div[role='gridcell']", timeout=timeout)
            time.sleep(2)  # Extra time for rendering
            return True
        except Exception:
            # Try alternative selectors
            try:
                self.page.wait_for_selector(".ckGgle", timeout=5000)
                time.sleep(1)
                return True
            except Exception:
                return False

    def delete_visible_photos(self, max_cycles=10):
        """Delete all currently visible photos on the Google Photos page.
        Replicates the logic from mrishab/google-photos-delete-tool."""

        if not self.page:
            raise RuntimeError("Not logged in. Call login() first.")

        # Ensure we're on Google Photos
        if "photos.google.com" not in self.page.url:
            self.page.goto("https://photos.google.com", wait_until="domcontentloaded")
            time.sleep(3)
            self._wait_for_photos()

        total_deleted = 0

        for cycle in range(max_cycles):
            # Zoom out to see more photos per batch
            self.page.keyboard.press("Control+Minus")
            time.sleep(0.5)

        for cycle in range(max_cycles):
            try:
                # Wait for photos to be visible
                if not self._wait_for_photos(timeout=10000):
                    print("  No more photos visible on page.")
                    break

                # Find and click all checkboxes
                checkboxes = self.page.query_selector_all(".ckGgle")

                if not checkboxes or len(checkboxes) == 0:
                    # Try alternative checkbox selector
                    checkboxes = self.page.query_selector_all("div[role='checkbox']")

                if not checkboxes or len(checkboxes) == 0:
                    # Try clicking on thumbnails directly
                    thumbnails = self.page.query_selector_all("div[role='gridcell']")
                    if not thumbnails or len(thumbnails) == 0:
                        print("  No more photos found to delete.")
                        break

                    # Click each thumbnail to select
                    count = 0
                    for thumb in thumbnails:
                        try:
                            thumb.click(position={"x": 10, "y": 10})
                            count += 1
                            time.sleep(0.1)
                        except Exception:
                            pass
                    print(f"  Selected {count} photos")
                else:
                    count = 0
                    for cb in checkboxes:
                        try:
                            cb.click()
                            count += 1
                            time.sleep(0.1)
                        except Exception:
                            pass
                    print(f"  Checked {count} checkboxes")

                if count == 0:
                    print("  No photos could be selected.")
                    break

                # Find and click delete button
                time.sleep(2)

                # Try multiple delete button selectors
                delete_clicked = False
                delete_selectors = [
                    "div[data-delete-origin] button",
                    "button[aria-label='Delete']",
                    "button:has-text('Delete')",
                    "[aria-label='Delete']",
                    "button:has(span:has-text('Delete'))",
                ]

                for selector in delete_selectors:
                    try:
                        delete_btn = self.page.query_selector(selector)
                        if delete_btn:
                            delete_btn.click()
                            delete_clicked = True
                            print(f"  Clicked delete button via: {selector}")
                            break
                    except Exception:
                        continue

                if not delete_clicked:
                    # Try pressing Delete key
                    print("  Trying keyboard Delete key...")
                    self.page.keyboard.press("Delete")
                    time.sleep(1)
                    self.page.keyboard.press("Shift+Delete")
                    time.sleep(1)

                # Find and click confirmation button
                time.sleep(2)
                confirm_selectors = [
                    "div[aria-modal='true'] button:nth-of-type(2)",
                    "button:has-text('Move to trash')",
                    "button:has-text('Move to bin')",
                    "button:has-text('Delete')",
                    "[aria-label='Move to trash']",
                ]

                confirm_clicked = False
                for selector in confirm_selectors:
                    try:
                        confirm_btn = self.page.query_selector(selector)
                        if confirm_btn and confirm_btn.is_visible():
                            confirm_btn.click()
                            confirm_clicked = True
                            print(f"  Confirmed deletion via: {selector}")
                            break
                    except Exception:
                        continue

                if not confirm_clicked:
                    print("  Could not find confirmation button. Trying Enter key...")
                    self.page.keyboard.press("Enter")

                total_deleted += count
                print(
                    f"  Cycle {cycle + 1}: Deleted ~{count} photos (total: {total_deleted})"
                )

                # Wait for deletion to process and page to update
                time.sleep(5)

            except Exception as e:
                print(f"  Error in delete cycle {cycle + 1}: {str(e)}")
                time.sleep(3)
                continue

        print(f"\nDeletion complete! Total photos deleted: ~{total_deleted}")
        return total_deleted

    def delete_all_photos(self, max_total=None):
        """Keep deleting batches until no more photos remain or max_total reached."""
        if not self.page:
            raise RuntimeError("Not logged in. Call login() first.")

        # Navigate to Google Photos main view
        self.page.goto("https://photos.google.com", wait_until="domcontentloaded")
        time.sleep(3)

        total = 0
        while True:
            if max_total and total >= max_total:
                print(f"Reached max delete count of {max_total}. Stopping.")
                break

            deleted = self.delete_visible_photos(max_cycles=5)
            total += deleted

            if deleted == 0:
                print("No more photos to delete.")
                break

            # Refresh page to load next batch
            time.sleep(3)
            self.page.reload()
            time.sleep(3)

        return total

    def close(self):
        """Close the browser and clean up."""
        if self.context:
            self.context.close()
        if hasattr(self, "playwright"):
            self.playwright.stop()
        print("Browser closed.")


def main():
    """Standalone delete - opens browser for interactive deletion."""
    print("=" * 60)
    print("Google Photos Delete Tool (Playwright)")
    print("=" * 60)
    print()
    print("This will open a browser window to photos.google.com")
    print("Log in if needed, then this tool will automate deletion.")
    print()

    deleter = GooglePhotosDeleter(headless=False)

    try:
        deleter.login()
        print("\nStarting deletion process...")
        deleter.delete_all_photos()
    except KeyboardInterrupt:
        print("\nInterrupted by user.")
    finally:
        deleter.close()


if __name__ == "__main__":
    main()
