#!/usr/bin/env python3
"""
Google Photos → Immich Migration Pipeline
==========================================
Orchestrates the full workflow:
  1. Download photos from Google Photos (batched)
  2. Upload to Immich server
  3. Verify upload integrity
  4. Delete from Google Photos (optional, browser automation)
  5. Comprehensive logging and state tracking

Usage:
  python pipeline.py              # Full pipeline (download + upload)
  python pipeline.py --download-only   # Only download
  python pipeline.py --upload-only     # Only upload already-downloaded files
  python pipeline.py --delete          # Delete from Google Photos after confirmation
  python pipeline.py --batch-size 100  # Override batch size
"""

import os
import sys
import json
import time
import logging
import argparse
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from download_cdp import CDPPhotosDownloader
from immich_upload import ImmichUploader
from config import (
    IMMICH_SERVER_URL,
    IMMICH_API_KEY,
    BATCH_SIZE,
    DOWNLOAD_DIR,
    STATE_FILE,
    LOG_FILE,
)


class PipelineLogger:
    """Custom logger that writes to both file and console."""

    def __init__(self, log_file=LOG_FILE):
        self.log_file = log_file
        self.logger = logging.getLogger("Pipeline")
        self.logger.setLevel(logging.DEBUG)

        # File handler - detailed
        fh = logging.FileHandler(log_file)
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )

        # Console handler - info only
        ch = logging.StreamHandler()
        ch.setLevel(logging.INFO)
        ch.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(message)s", datefmt="%H:%M:%S"
            )
        )

        self.logger.addHandler(fh)
        self.logger.addHandler(ch)

    def info(self, msg):
        self.logger.info(msg)

    def debug(self, msg):
        self.logger.debug(msg)

    def warn(self, msg):
        self.logger.warning(msg)

    def error(self, msg):
        self.logger.error(msg)

    def success(self, msg):
        self.logger.info(f"[OK] {msg}")

    def step(self, msg):
        self.logger.info(f"[STEP] {msg}")

    def batch(self, msg):
        self.logger.info(f"[BATCH] {msg}")


class PipelineState:
    """Manages pipeline state for resume capability."""

    def __init__(self, state_file=STATE_FILE):
        self.state_file = state_file
        self.data = self._load()

    def _load(self):
        if os.path.exists(self.state_file):
            with open(self.state_file, "r") as f:
                return json.load(f)
        return {
            "stage": "init",
            "total_items": 0,
            "downloaded_count": 0,
            "uploaded_count": 0,
            "failed_downloads": 0,
            "failed_uploads": 0,
            "deleted_count": 0,
            "current_batch_index": 0,
            "completed_batches": [],
            "errors": [],
            "started_at": None,
            "last_updated": None,
        }

    def save(self):
        self.data["last_updated"] = datetime.now().isoformat()
        with open(self.state_file, "w") as f:
            json.dump(self.data, f, indent=2)

    def update(self, **kwargs):
        self.data.update(kwargs)
        self.save()

    def add_error(self, error_msg):
        self.data.setdefault("errors", []).append(
            {"time": datetime.now().isoformat(), "message": str(error_msg)}
        )
        self.save()

    def add_completed_batch(self, batch_info):
        self.data.setdefault("completed_batches", []).append(batch_info)
        self.save()

    def get(self, key, default=None):
        return self.data.get(key, default)


class Pipeline:
    """Main pipeline orchestrator for Google Photos → Immich migration."""

    def __init__(
        self,
        batch_size=None,
        download_only=False,
        upload_only=False,
        do_delete=False,
        max_threads=None,
    ):
        self.batch_size = batch_size or BATCH_SIZE
        self.download_only = download_only
        self.upload_only = upload_only
        self.do_delete = do_delete
        self.max_threads = max_threads or max(1, os.cpu_count() // 2)

        self.log = PipelineLogger()
        self.state = PipelineState()

        # Initialize components
        self.downloader = None
        self.uploader = None

    def init_components(self):
        """Initialize downloader and uploader components."""
        self.log.step("Initializing components...")

        if not self.upload_only:
            self.downloader = CDPPhotosDownloader(
                base_path=DOWNLOAD_DIR,
            )
            self.log.info(f"CDP downloader initialized (output: {DOWNLOAD_DIR})")

        if not self.download_only:
            self.uploader = ImmichUploader(
                server_url=IMMICH_SERVER_URL,
                api_key=IMMICH_API_KEY,
                tracker_file="uploaded_to_immich.json",
            )
            self.log.info(f"Immich uploader initialized (server: {IMMICH_SERVER_URL})")

    # ─── STAGE 1: LOGIN ──────────────────────────────────────────────

    def login_to_google(self):
        """Open browser and authenticate with Google Photos."""
        self.log.step("STAGE 1: Logging into Google Photos...")
        self.log.info("A browser window will open. Log in if needed.")
        self.downloader.login()
        self.state.update(
            stage="logged_in",
            started_at=datetime.now().isoformat(),
        )
        self.log.success("Logged in and ready to download.")

    # ─── STAGE 2: DOWNLOAD + UPLOAD BATCHES ──────────────────────────

    def run_batches(self):
        """Streaming batch loop: download N photos → upload to Immich → verify.
        Repeats until no more photos are returned from the downloader."""
        self.log.step("STAGE 2: Downloading and uploading in batches...")
        self.log.info(f"Batch size: {self.batch_size} photos per batch")

        batch_num = self.state.get("current_batch_index", 0)
        downloaded_total = self.state.get("downloaded_count", 0)
        uploaded_total = self.state.get("uploaded_count", 0)
        failed_downloads = self.state.get("failed_downloads", 0)
        failed_uploads = self.state.get("failed_uploads", 0)

        if self.upload_only:
            self._upload_existing_files()
            return

        # Streaming batch loop — keep going until no more photos come back
        consecutive_empty = 0
        max_empty_retries = 3  # Try a few more times before giving up

        while True:
            batch_num += 1

            self.log.batch(
                f"--- Batch {batch_num}: downloading up to {self.batch_size} photos ---"
            )

            # Step A: Download batch
            self.log.step(f"  Step A: Downloading up to {self.batch_size} photos...")
            scroll = batch_num == 1  # Only scroll on first batch
            downloaded_paths = self.downloader.download_batch(
                count=self.batch_size,
                scroll_first=scroll,
            )

            download_success = len(downloaded_paths)
            downloaded_total += download_success
            self.state.update(
                stage="downloading",
                downloaded_count=downloaded_total,
                current_batch_index=batch_num,
            )

            if download_success == 0:
                consecutive_empty += 1
                self.log.info("  No photos downloaded in this batch.")
                if consecutive_empty >= max_empty_retries:
                    self.log.info(
                        "  No more photos to download after multiple retries."
                    )
                    break
                self.log.info(
                    f"  Retrying... ({consecutive_empty}/{max_empty_retries})"
                )
                # Try scrolling to load more
                self.downloader.scroll_for_more(scrolls=8)
                continue
            else:
                consecutive_empty = 0
                self.log.info(f"  Downloaded: {download_success} files")

            if self.download_only:
                self.state.add_completed_batch(
                    {
                        "batch": batch_num,
                        "downloaded": download_success,
                    }
                )
                continue

            # Step B: Upload to Immich
            self.log.step(f"  Step B: Uploading {download_success} files to Immich...")
            upload_results = self.uploader.upload_files(
                downloaded_paths, show_progress=True
            )

            upload_success = upload_results["uploaded"]
            upload_dupes = upload_results["duplicates"]
            upload_fail = upload_results["failed"]
            uploaded_total += upload_success + upload_dupes
            failed_uploads += upload_fail

            self.log.info(
                f"  Uploaded: {upload_success} new, {upload_dupes} duplicates, "
                f"{upload_fail} failed"
            )
            self.state.update(
                stage="uploading",
                uploaded_count=uploaded_total,
                failed_uploads=failed_uploads,
            )

            # Step C: Verify uploads
            verified = 0
            if upload_success + upload_dupes > 0:
                self.log.step("  Step C: Verifying uploads...")
                for filepath in downloaded_paths:
                    if self.uploader.verify_upload(filepath):
                        verified += 1
                self.log.info(
                    f"  Verified: {verified}/{download_success} files confirmed on Immich"
                )

            self.state.add_completed_batch(
                {
                    "batch": batch_num,
                    "size": download_success,
                    "downloaded": download_success,
                    "uploaded_new": upload_success,
                    "uploaded_dupes": upload_dupes,
                    "failed_upload": upload_fail,
                    "verified": verified,
                }
            )

            # Delete processed photos from Google Photos
            self.downloader.delete_processed_batch(self.downloader._processed_hrefs)
            self.downloader._processed_hrefs.clear()

        # Final summary
        self.log.success("=" * 55)
        self.log.success("BATCH PROCESSING COMPLETE")
        self.log.success(f"  Total downloaded: {downloaded_total}")
        self.log.success(f"  Total uploaded:   {uploaded_total}")
        self.log.success(f"  Failed uploads:   {failed_uploads}")
        self.log.success("=" * 55)

        self.state.update(
            stage="batches_complete",
            downloaded_count=downloaded_total,
            uploaded_count=uploaded_total,
        )

    def _upload_existing_files(self):
        """Upload mode: scan for already-downloaded files and upload them."""
        self.log.step("Upload-only mode: scanning downloaded files...")

        all_files = []
        base = Path(DOWNLOAD_DIR)
        if not base.exists():
            self.log.error(f"Download directory '{DOWNLOAD_DIR}' not found!")
            return

        for file_path in base.rglob("*"):
            if file_path.is_file() and file_path.suffix.lower() not in (
                ".json",
                ".pickle",
            ):
                all_files.append(str(file_path))

        self.log.info(f"Found {len(all_files)} downloaded files to upload.")

        if all_files:
            results = self.uploader.upload_files(all_files, show_progress=True)
            self.state.update(
                stage="upload_complete",
                uploaded_count=results["uploaded"] + results["duplicates"],
                failed_uploads=results["failed"],
            )
            self.log.success(
                f"Upload complete: {results['uploaded']} new, "
                f"{results['duplicates']} duplicates, {results['failed']} failed"
            )

    # ─── STAGE 3: DELETE FROM GOOGLE PHOTOS ───────────────────────────

    def delete_from_google(self):
        """Delete photos from Google Photos using Playwright browser automation."""
        self.log.step("STAGE 3: Deleting from Google Photos...")
        self.log.warn("This will open a browser window. You may need to log in.")
        self.log.warn("ALL photos in your Google Photos library will be deleted!")
        self.log.warn("Make sure all uploads to Immich are confirmed first.")

        confirm = input("\n⚠️  Type 'YES DELETE' to confirm deletion: ")
        if confirm.strip().upper() != "YES DELETE":
            self.log.info("Deletion cancelled by user.")
            return

        from delete_from_google import GooglePhotosDeleter

        deleter = GooglePhotosDeleter(headless=False)
        try:
            deleter.login()
            self.log.info("Starting photo deletion...")
            total_deleted = deleter.delete_all_photos()
            self.state.update(stage="deletion_complete", deleted_count=total_deleted)
            self.log.success(f"Deletion complete! ~{total_deleted} photos deleted.")
        except KeyboardInterrupt:
            self.log.info("Deletion interrupted by user.")
        except Exception as e:
            self.log.error(f"Deletion error: {str(e)}")
            self.state.add_error(str(e))
        finally:
            deleter.close()

    # ─── MAIN RUN ─────────────────────────────────────────────────────

    def run(self):
        """Execute the full pipeline."""
        self.log.info("=" * 55)
        self.log.info("Google Photos -> Immich Migration Pipeline")
        self.log.info(f"  Batch size: {self.batch_size}")
        self.log.info(f"  Download dir: {DOWNLOAD_DIR}")
        self.log.info(f"  Immich server: {IMMICH_SERVER_URL}")
        self.log.info(f"  Log file: {LOG_FILE}")
        if self.download_only:
            self.log.info("  Mode: DOWNLOAD ONLY")
        elif self.upload_only:
            self.log.info("  Mode: UPLOAD ONLY")
        else:
            self.log.info("  Mode: FULL PIPELINE")
        if self.do_delete:
            self.log.info("  Delete after upload: YES")
        self.log.info("=" * 55)

        try:
            self.init_components()

            if not self.upload_only:
                self.login_to_google()

            self.run_batches()

            if self.do_delete:
                self.delete_from_google()

            self.state.update(stage="complete")
            self.log.success("Pipeline completed successfully!")
            self.log.info(f"Full log saved to: {LOG_FILE}")

        except KeyboardInterrupt:
            self.log.warn("\nPipeline interrupted by user. Progress saved.")
            self.log.info(f"Resume later with the same command. State: {STATE_FILE}")
            sys.exit(0)
        except Exception as e:
            self.log.error(f"Pipeline error: {str(e)}")
            self.state.add_error(str(e))
            self.state.update(stage="error")
            self.log.info(f"State saved to {STATE_FILE}. Fix the issue and resume.")
            raise


def main():
    parser = argparse.ArgumentParser(
        description="Google Photos → Immich Migration Pipeline"
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=None,
        help=f"Number of items per batch (default: {BATCH_SIZE})",
    )
    parser.add_argument(
        "--download-only",
        action="store_true",
        help="Only download from Google Photos (skip Immich upload)",
    )
    parser.add_argument(
        "--upload-only",
        action="store_true",
        help="Only upload already-downloaded files to Immich",
    )
    parser.add_argument(
        "--delete",
        action="store_true",
        help="Delete photos from Google Photos after upload (requires browser)",
    )
    parser.add_argument(
        "--threads", type=int, default=None, help="Number of download threads"
    )
    parser.add_argument(
        "--state-file",
        type=str,
        default=None,
        help=f"Path to state file (default: {STATE_FILE})",
    )

    args = parser.parse_args()

    # Override state file if specified
    if args.state_file:
        import config

        config.STATE_FILE = args.state_file

    pipeline = Pipeline(
        batch_size=args.batch_size,
        download_only=args.download_only,
        upload_only=args.upload_only,
        do_delete=args.delete,
        max_threads=args.threads,
    )
    pipeline.run()


if __name__ == "__main__":
    main()
