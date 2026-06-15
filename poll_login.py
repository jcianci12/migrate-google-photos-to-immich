"""Poll CDP Chrome until user signs in. Run this after launching Chrome."""

import time
from playwright.sync_api import sync_playwright

print("Polling every 10s for login... Chrome window should be on your screen.")
print("Click 'Visit Google Photos' -> sign in -> see your photo grid.")
print()

for i in range(120):  # Up to 20 min
    time.sleep(10)
    try:
        with sync_playwright() as p:
            b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
            page = b.contexts[0].pages[0]
            url = page.url

            if (
                "photos.google.com" in url
                and "/about/" not in url
                and "accounts" not in url
            ):
                count = page.evaluate("""
                    document.querySelectorAll("div[role='gridcell']").length
                """)
                if count > 0:
                    print(f"[{i * 10}s] DONE! {count} photos visible. Login complete!")
                    b.close()
                    break
                else:
                    print(f"[{i * 10}s] On Photos app, grid loading...")
            elif "accounts" in url:
                print(f"[{i * 10}s] Sign-in page -- enter your Google credentials")
            elif "/about/" in url:
                if i % 3 == 0:
                    print(
                        f"[{i * 10}s] About page -- click 'Visit Google Photos' (blue button, top right)"
                    )
            else:
                print(f"[{i * 10}s] URL: {url[:80]}")
            b.close()
    except Exception as e:
        print(f"[{i * 10}s] Error: {e}")
else:
    print("Timeout -- did you sign in?")
