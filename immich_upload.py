"""Immich Upload Module - Uploads media files to an Immich server via API."""

import os
import json
import hashlib
import requests
from datetime import datetime
from pathlib import Path
from tqdm import tqdm


class ImmichUploader:
    """Handles uploading files to an Immich server."""

    def __init__(self, server_url, api_key, tracker_file="uploaded_to_immich.json"):
        self.server_url = server_url.rstrip("/")
        self.api_key = api_key
        self.tracker_file = tracker_file
        self.api_url = f"{self.server_url}/api"

        # Load upload tracker
        self.uploaded_checksums = self._load_tracker()

    def _load_tracker(self):
        """Load set of already-uploaded file checksums."""
        if os.path.exists(self.tracker_file):
            with open(self.tracker_file, "r") as f:
                return set(json.load(f))
        return set()

    def _save_tracker(self):
        """Save uploaded checksums to tracker file."""
        with open(self.tracker_file, "w") as f:
            json.dump(list(self.uploaded_checksums), f)

    def _sha1_checksum(self, file_path):
        """Calculate SHA1 checksum of a file."""
        sha1 = hashlib.sha1()
        with open(file_path, "rb") as f:
            while True:
                chunk = f.read(8192)
                if not chunk:
                    break
                sha1.update(chunk)
        return sha1.hexdigest()

    def _get_file_created_at(self, file_path):
        """Get file creation time as ISO 8601 string."""
        try:
            stat = os.stat(file_path)
            # Use modification time as proxy for creation (more reliable cross-platform)
            timestamp = stat.st_mtime
            return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        except Exception:
            return datetime.now().strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def _get_mime_type(self, file_path):
        """Get MIME type based on file extension."""
        ext = Path(file_path).suffix.lower()
        mime_map = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".gif": "image/gif",
            ".bmp": "image/bmp",
            ".webp": "image/webp",
            ".tiff": "image/tiff",
            ".tif": "image/tiff",
            ".heic": "image/heic",
            ".heif": "image/heif",
            ".mp4": "video/mp4",
            ".avi": "video/avi",
            ".mov": "video/quicktime",
            ".mkv": "video/x-matroska",
            ".m4v": "video/mp4",
            ".wmv": "video/x-ms-wmv",
            ".3gp": "video/3gpp",
            ".dng": "image/x-adobe-dng",
            ".raw": "image/x-raw",
        }
        return mime_map.get(ext, "application/octet-stream")

    def upload_file(self, file_path, skip_duplicates=True):
        """Upload a single file to Immich. Returns (success, asset_id_or_None, is_duplicate)."""
        file_path = str(file_path)

        # Check tracker for already-uploaded
        checksum = self._sha1_checksum(file_path)
        if skip_duplicates and checksum in self.uploaded_checksums:
            return True, None, True  # Already tracked as uploaded

        filename = os.path.basename(file_path)
        mime_type = self._get_mime_type(file_path)
        file_created_at = self._get_file_created_at(file_path)

        try:
            with open(file_path, "rb") as f:
                files = {
                    "assetData": (filename, f, mime_type),
                }
                data = {
                    "deviceAssetId": f"google-photos-{checksum[:16]}",
                    "deviceId": "google-photos-downloader",
                    "fileCreatedAt": file_created_at,
                    "fileModifiedAt": file_created_at,
                    "isFavorite": "false",
                    "isVisible": "true",
                }
                headers = {
                    "x-api-key": self.api_key,
                    "x-immich-checksum": checksum,
                    "Accept": "application/json",
                }

                response = requests.post(
                    f"{self.api_url}/assets",
                    headers=headers,
                    files=files,
                    data=data,
                    timeout=300,  # 5 min timeout for large files
                )

            if response.status_code in (200, 201):
                is_duplicate = response.status_code == 200
                asset_id = None
                try:
                    asset_data = response.json()
                    asset_id = asset_data.get("id")
                except Exception:
                    pass

                # Track the upload
                self.uploaded_checksums.add(checksum)
                self._save_tracker()

                return True, asset_id, is_duplicate
            else:
                print(
                    f"  Immich upload failed for {filename}: HTTP {response.status_code} - {response.text[:200]}"
                )
                return False, None, False

        except Exception as e:
            print(f"  Immich upload error for {filename}: {str(e)}")
            return False, None, False

    def upload_files(self, file_paths, skip_duplicates=True, show_progress=True):
        """Upload multiple files to Immich. Returns summary dict."""
        results = {
            "total": len(file_paths),
            "uploaded": 0,
            "duplicates": 0,
            "failed": 0,
            "details": [],
        }

        iterator = (
            tqdm(file_paths, desc="  Uploading to Immich", unit="files")
            if show_progress
            else file_paths
        )

        for file_path in iterator:
            success, asset_id, is_duplicate = self.upload_file(
                file_path, skip_duplicates
            )

            detail = {
                "file": str(file_path),
                "success": success,
                "asset_id": asset_id,
                "is_duplicate": is_duplicate,
            }
            results["details"].append(detail)

            if not success:
                results["failed"] += 1
            elif is_duplicate:
                results["duplicates"] += 1
            else:
                results["uploaded"] += 1

        return results

    def bulk_check_duplicates(self, file_paths):
        """Check which files already exist in Immich by SHA1 checksum."""
        checksums = []
        checksum_map = {}

        for fp in file_paths:
            cs = self._sha1_checksum(fp)
            checksums.append(cs)
            checksum_map[cs] = fp

        # Also check local tracker first
        local_duplicates = []
        to_check_remote = []

        for cs in checksums:
            if cs in self.uploaded_checksums:
                local_duplicates.append(checksum_map[cs])
            else:
                to_check_remote.append({"id": cs[:32], "checksum": cs})

        # Check remote for remaining
        remote_duplicates = []
        if to_check_remote:
            try:
                headers = {
                    "x-api-key": self.api_key,
                    "Content-Type": "application/json",
                }
                payload = {"assets": to_check_remote}
                response = requests.post(
                    f"{self.api_url}/assets/bulk-upload-check",
                    headers=headers,
                    json=payload,
                    timeout=30,
                )
                if response.status_code == 200:
                    data = response.json()
                    existing = data.get("results", [])
                    for ex in existing:
                        cs = ex.get("checksum", "")
                        action = ex.get("action", "")
                        if action == "duplicate" and cs in checksum_map:
                            remote_duplicates.append(checksum_map[cs])
                            self.uploaded_checksums.add(cs)
                    self._save_tracker()
            except Exception as e:
                print(f"  Bulk check warning: {str(e)}")

        return list(set(local_duplicates + remote_duplicates))

    def verify_upload(self, file_path):
        """Verify a file was successfully uploaded to Immich."""
        checksum = self._sha1_checksum(file_path)
        if checksum in self.uploaded_checksums:
            return True

        # Try remote check as fallback
        try:
            headers = {
                "x-api-key": self.api_key,
                "Content-Type": "application/json",
            }
            payload = {"assets": [{"id": checksum[:32], "checksum": checksum}]}
            response = requests.post(
                f"{self.api_url}/assets/bulk-upload-check",
                headers=headers,
                json=payload,
                timeout=30,
            )
            if response.status_code == 200:
                data = response.json()
                results = data.get("results", [])
                for r in results:
                    if r.get("action") == "duplicate":
                        self.uploaded_checksums.add(checksum)
                        self._save_tracker()
                        return True
        except Exception:
            pass

        return False
