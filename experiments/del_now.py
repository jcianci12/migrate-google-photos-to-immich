"""Poll for login, then auto-run deletion."""

import time
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    page = b.contexts[0].pages[0]
    print("Waiting for login... (sign in to Google Photos in the Chrome window)")

    for i in range(180):
        try:
            url = page.url
            if (
                "photos.google.com" in url
                and "/about/" not in url
                and "accounts" not in url
            ):
                count = page.evaluate(
                    "document.querySelectorAll(\"a[href*='/photo/AF']\").length"
                )
                if count > 0:
                    print(f"DETECTED! {count} photos visible. Starting deletion...")
                    break
        except Exception:
            pass
        if i % 15 == 0:
            print(f"  {i * 2}s - still waiting...")
        time.sleep(2)
    else:
        print("Timeout waiting for login.")
        b.close()
        exit(0)

    # DELETE
    total = 0
    while True:
        for _ in range(4):
            page.keyboard.press("Control+Minus")
            time.sleep(0.2)
        try:
            page.wait_for_selector("div[role='gridcell']", timeout=3000)
        except Exception:
            pass
        time.sleep(2)

        checkboxes = page.query_selector_all(".ckGgle")
        if not checkboxes:
            checkboxes = page.query_selector_all("div[role='checkbox']")
        clicked = 0
        if checkboxes:
            for cb in checkboxes:
                try:
                    cb.click()
                    clicked += 1
                    time.sleep(0.05)
                except Exception:
                    pass
        if clicked == 0:
            print("No more photos!")
            break
        print(f"{clicked} selected...", end=" ")
        time.sleep(2)
        for sel in [
            "div[data-delete-origin] button",
            "button[aria-label='Delete']",
            "button:has-text('Delete')",
        ]:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    btn.click()
                    break
            except Exception:
                continue
        time.sleep(2)
        for sel in [
            "button:has-text('Move to trash')",
            "button:has-text('Move to bin')",
        ]:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    btn.click()
                    break
            except Exception:
                continue
        total += clicked
        print(f"deleted! (total: {total})")
        time.sleep(4)
        page.reload()
        time.sleep(3)
    b.close()
    print(f"DONE! ~{total} deleted.")
