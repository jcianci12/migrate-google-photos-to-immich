"""
One-time login to Google Photos via CDP Chrome.
Auto-detects when you're signed in and can see your photos.

Usage:
    python login_once.py

Chrome will open. Sign in. The script auto-detects when you're done.
"""

import os
import time
import subprocess
import sys
import shutil
import urllib.request
from pathlib import Path

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = Path(os.environ.get("TEMP", ".")) / "chrome_cdp_profile"
CDP_PORT = 9222

# Kill any existing Chrome
print("[login] Killing any existing Chrome...")
subprocess.run(["taskkill", "/F", "/IM", "chrome.exe"], capture_output=True, timeout=10)
time.sleep(2)

# Clean and recreate profile
if PROFILE.exists():
    shutil.rmtree(str(PROFILE), ignore_errors=True)
    time.sleep(1)
PROFILE.mkdir(parents=True, exist_ok=True)

# Launch Chrome with debug port
print("[login] Launching Chrome...")
print("[login] Chrome will open to photos.google.com")
print("[login] SIGN IN with your Google account in that window")
print("[login] Navigate until you can SEE YOUR PHOTOS in the grid")
print("[login] The script will auto-detect when you're done...")
print()

subprocess.Popen(
    [
        CHROME,
        f"--remote-debugging-port={CDP_PORT}",
        f"--user-data-dir={PROFILE}",
        "--no-first-run",
        "--no-default-browser-check",
        "https://photos.google.com",
    ],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)

# Wait for Chrome to start
print("[login] Waiting for Chrome to start...")
for i in range(30):
    time.sleep(1)
    try:
        r = urllib.request.urlopen(
            f"http://127.0.0.1:{CDP_PORT}/json/version", timeout=2
        )
        r.close()
        print(f"[login] Chrome ready after {i + 1}s")
        break
    except Exception:
        if i % 5 == 0:
            print(f"  ... still waiting ({i + 1}s)")
else:
    print("[login] ERROR: Chrome didn't start!")
    sys.exit(1)

# Now connect via CDP and poll for login
print("[login] Connecting via CDP to auto-detect login...")
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
    ctx = browser.contexts[0]
    page = ctx.pages[0] if ctx.pages else ctx.new_page()

    if "photos.google.com" not in page.url:
        try:
            page.goto("https://photos.google.com", timeout=10000)
        except Exception:
            pass

    print("[login] Waiting for you to sign in...")
    print("[login] Complete Google login in the Chrome window.")
    print()

    logged_in = False
    for attempt in range(300):  # Up to 10 minutes
        try:
            url = page.url
        except Exception:
            time.sleep(2)
            continue

        # Check if on the actual Photos app (not about page, not login page)
        if (
            "photos.google.com" in url
            and "/about/" not in url
            and "accounts.google.com" not in url
        ):
            # Verify photo grid is visible
            try:
                count = page.evaluate("""
                    document.querySelectorAll(
                        "div[role='gridcell'], a[href*='photo']"
                    ).length
                """)
                if count and count > 0:
                    logged_in = True
                    print(f"\n[login] SUCCESS! Photos detected ({count} items)")
                    break
            except Exception:
                pass

        if attempt > 0 and attempt % 30 == 0:
            mins = attempt // 30
            print(
                f"  ... still waiting ({mins} min) - sign in to Google in the Chrome window"
            )

        # Show helpful hint about current page
        if attempt == 10:
            try:
                cur = page.url
                if "about" in cur:
                    print(
                        "  [hint] You're on the about page. Click 'Visit Google Photos' then sign in."
                    )
                elif "accounts" in cur:
                    print(
                        "  [hint] You're on the sign-in page. Enter your email and password."
                    )
            except Exception:
                pass

        time.sleep(2)

    if logged_in:
        browser.close()
        print("[login] Login saved! You can now run the pipeline.")
        print(f"[login] Profile: {PROFILE}")
    else:
        browser.close()
        print("\n[login] TIMEOUT: Login not detected after 10 minutes.")
        print("[login] Try again and make sure to sign in to Google Photos.")
        print("[login] Profile was saved anyway - check if it works.")
