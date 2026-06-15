# -*- coding: utf-8 -*-
"""
Experiment: Date-Chunked Google Photos Download + Delete via Foxdriver
======================================================================

GOAL: Instead of selecting individual photos one-by-one, interact with
Google Photos date headers to batch-select all photos from a given date,
download them, then delete them — all via foxdriver (Firefox automation).

HOW GOOGLE PHOTOS ORGANIZES BY DATE:
- In the main grid (photos.google.com), photos are grouped under date headers
  like "Jun 3", "Yesterday", "Monday", "Last week", etc.
- Hovering a date header reveals a checkbox to select ALL photos from that date
- Clicking the date header text opens a dedicated "day view" for that date
- In day view, all photos from that date are shown in a larger grid

STRATEGY (two approaches to test):
  A) Main grid approach: Hover date header → click select-all checkbox → download → delete → next
  B) Day view approach: Click date header text → enters day view → Ctrl+A select all → download → delete → back

FOXDRIVER MISSING FEATURES (for the team):
  See: C:\\Users\\jcian\\OneDrive\\Desktop\\IT\\foxdriver\\FEATURE_REQUEST_download_handling.md
  See: C:\\Users\\jcian\\OneDrive\\Desktop\\IT\\foxdriver\\FEATURE_REQUEST_hover_action.md
  See: C:\\Users\\jcian\\OneDrive\\Desktop\\IT\\foxdriver\\FEATURE_REQUEST_file_download.md

USAGE:
  1. Start foxdriver bridge:  python -m foxdriver.bridge
  2. Launch Firefox with extension installed
  3. Run: python experiment_date_chunks.py
  4. Log into photos.google.com in the Firefox window when prompted
"""

import json
import sys
import time
from pathlib import Path

# Force UTF-8 output on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# Add foxdriver parent directory to path (sys.path needs parent, not package dir)
sys.path.insert(0, str(Path(r"C:\Users\jcian\OneDrive\Desktop\IT\foxdriver").parent))

from foxdriver import Firefox


class DateChunkExperiment:
    """Experiment with date-chunked photo selection on Google Photos."""

    def __init__(self):
        self.ff = Firefox(timeout=60.0)
        self.results = {
            "date_headers_found": [],
            "approach_a_success": False,
            "approach_b_success": False,
            "urls_extracted": 0,
            "errors": [],
        }

    # ─── STEP 1: Connect & Navigate ──────────────────────────────

    def navigate_to_photos(self):
        """Navigate to Google Photos and wait for user to log in.

        Opens a new tab. Polls URL until we reach the actual photos grid.
        Handles the redirect chain: photos.google.com -> accounts.google.com
        -> photos.google.com (signed in).
        """
        print("\n" + "=" * 60)
        print("STEP 1: Navigating to Google Photos")
        print("=" * 60)

        # Close any existing Google Photos / about tabs to start fresh
        tabs = self.ff.list_tabs()
        for t in tabs:
            url_lower = (t.get("url", "") or "").lower()
            if "photo" in url_lower and "facebook" not in url_lower:
                try:
                    self.ff.close_tab(t["id"])
                    print(f"  Closed old tab: {t.get('url', '')[:60]}")
                except Exception:
                    pass

        # Open a new tab directly to photos.google.com
        print("  Opening new tab: https://photos.google.com ...")
        self.ff.new_tab("https://photos.google.com")
        self.ff.wait(2000)

        # Poll until we either hit the photos grid or see sign-in
        print("\n  Polling for Google Photos (waiting for you to sign in if needed)...")
        print("  CHECK THE FIREFOX WINDOW - log into Google if prompted!")
        print()

        last_url = ""
        for attempt in range(90):  # Up to 3 minutes
            try:
                state = self.ff.state()
                url = (state.get("url", "") or "")[:150]
                title = state.get("title", "") or ""

                if url != last_url:
                    print(f"  [{attempt + 1:3d}] {title[:60]}")
                    print(f"         {url}")
                    last_url = url

                # SUCCESS: on actual Google Photos app with photos visible
                if "photos.google.com" in url and "/about/" not in url:
                    count = self.ff.execute(
                        "(function(){"
                        "var links = document.querySelectorAll('a[href*=\"/photo/AF\"]');"
                        "return links.length;"
                        "})()"
                    )
                    if count and count > 0:
                        print(f"\n  *** SIGNED IN! {count} photos visible. ***")
                        return

                # On sign-in page - wait for user
                if "accounts.google.com" in url:
                    if "signin" in url.lower() or "servicelogin" in url.lower():
                        if attempt % 15 == 0:
                            print("  >>> Please sign in to Google in Firefox <<<")

                # On about page - try clicking "Go to Google Photos"
                if "/photos/about/" in url:
                    if attempt % 15 == 0:
                        print("  >>> On about page - clicking 'Go to Google Photos'...")
                    self.ff.execute(
                        "(function(){"
                        "var btns = document.querySelectorAll('a, button');"
                        "for(var i=0;i<btns.length;i++){"
                        "var t=(btns[i].textContent||'').toLowerCase();"
                        "if(t.includes('go to google photos')||t.includes('sign in')){"
                        "btns[i].click();return 'clicked';"
                        "}"
                        "}"
                        "return 'not found';"
                        "})()"
                    )

                self.ff.wait(2000)

            except Exception as e:
                print(f"  [{attempt + 1:3d}] Poll error: {e}")
                self.ff.wait(2000)

        # Timeout
        raise RuntimeError(
            "Timed out waiting for Google Photos. "
            "Please sign into Google in Firefox and try again."
        )

    # ─── STEP 2: Discover Date Headers ───────────────────────────

    def discover_date_headers(self):
        """Use JavaScript to find all date header elements in the photo grid."""
        print("\n" + "=" * 60)
        print("STEP 2: Discovering Date Headers")
        print("=" * 60)

        # Google Photos date headers can take several forms.
        # We try multiple selector strategies via JavaScript.
        js = r"""
        (function() {
            const results = {
                headers: [],
                strategy: null,
                total_photos: 0
            };

            // Strategy 1: Look for elements with role='heading' near the grid
            const headings = document.querySelectorAll('[role="heading"]');
            results.headings_with_role = headings.length;

            // Strategy 2: Look for date separator divs (common class patterns)
            // Google Photos typically uses a div with text like "Jun 3, 2026"
            const datePattern = /^[A-Z][a-z]{2}\s\d{1,2}/;  // "Jun 3" pattern
            const allDivs = document.querySelectorAll('div');
            for (const div of allDivs) {
                const text = (div.textContent || '').trim();
                if (text.length < 40 && datePattern.test(text) &&
                    div.children.length <= 2 &&
                    div.offsetHeight > 0) {
                    results.headers.push({
                        text: text,
                        tag: div.tagName,
                        classes: div.className,
                        role: div.getAttribute('role'),
                        visible: true,
                        rect: {
                            top: div.getBoundingClientRect().top,
                            left: div.getBoundingClientRect().left,
                            width: div.getBoundingClientRect().width,
                            height: div.getBoundingClientRect().height,
                        }
                    });
                    if (results.headers.length >= 20) break;  // Limit
                }
            }

            // Strategy 3: Check for day-view links
            const dayLinks = document.querySelectorAll('a[href*="day"]');
            results.day_links_found = dayLinks.length;

            // Strategy 4: Count photos currently visible
            const photoLinks = document.querySelectorAll('a[href*="/photo/AF"]');
            results.total_photos = photoLinks.length;

            // Strategy 5: Look for elements with specific Google Photos classes
            // Common class patterns in Google Photos grid
            const possibleHeaders = [];
            const classPatterns = ['date', 'header', 'divider', 'section', 'group'];
            for (const div of allDivs) {
                const cls = (div.className || '').toLowerCase();
                if (classPatterns.some(p => cls.includes(p))) {
                    const txt = (div.textContent || '').trim().substring(0, 30);
                    possibleHeaders.push({ classes: cls.substring(0, 60), text: txt });
                    if (possibleHeaders.length >= 10) break;
                }
            }
            results.possible_header_classes = possibleHeaders;

            return JSON.stringify(results, null, 2);
        })()
        """

        result_str = self.ff.execute(js)
        try:
            data = json.loads(result_str) if isinstance(result_str, str) else result_str
        except (json.JSONDecodeError, TypeError):
            data = {"raw": str(result_str)[:500]}

        print(f"  Headings with role: {data.get('headings_with_role', 0)}")
        print(f"  Date headers found: {len(data.get('headers', []))}")
        print(f"  Day view links found: {data.get('day_links_found', 0)}")
        print(f"  Visible photos: {data.get('total_photos', 0)}")

        if data.get("headers"):
            print("\n  Date headers detected:")
            for h in data["headers"]:
                print(f"    - '{h['text']}' (classes: {h.get('classes', '')[:40]})")

        if data.get("possible_header_classes"):
            print("\n  Elements with date/header/divider classes:")
            for h in data["possible_header_classes"]:
                print(f"    - '{h['text']}' [{h['classes']}]")

        self.results["date_headers_found"] = data.get("headers", [])

        # Also do an aria snapshot for manual inspection
        print("\n  --- Aria Snapshot (first 2000 chars, for manual inspection) ---")
        snapshot = self.ff.aria_snapshot(max_depth=12)
        print(snapshot[:2000])
        print("  --- End Snapshot ---")

        return data

    # ─── STEP 3: Approach A - Hover + Select-All Checkbox ───────

    def approach_a_hover_select(self, header_index=0):
        """Approach A: Hover over a date header to reveal select-all checkbox, then click it.

        NOTE: This requires foxdriver to support hover/mouseover events.
        Currently foxdriver does NOT have a hover action, so we use
        JavaScript to simulate hover + click.
        """
        print("\n" + "=" * 60)
        print(f"STEP 3A: Approach A - Hover + Select-All (header #{header_index})")
        print("=" * 60)

        headers = self.results["date_headers_found"]
        if not headers or header_index >= len(headers):
            print(f"  ⚠ No date header at index {header_index}")
            return False

        target = headers[header_index]
        print(f"  Target date: '{target['text']}'")

        # Try to hover the date header and click the revealed checkbox
        # We use JS to find the header by its text, hover it, find the checkbox, click it
        js = f"""
        (function() {{
            const targetText = {json.dumps(target["text"])};

            // Find the date header by matching text
            const divs = document.querySelectorAll('div');
            let headerEl = null;
            for (const div of divs) {{
                const text = (div.textContent || '').trim();
                if (text === targetText && div.children.length <= 2 && div.offsetHeight > 0) {{
                    headerEl = div;
                    break;
                }}
            }}

            if (!headerEl) {{
                return JSON.stringify({{ error: 'Date header not found by text match' }});
            }}

            // Scroll it into view
            headerEl.scrollIntoView({{ behavior: 'auto', block: 'center' }});

            // Dispatch mouseenter and mouseover events to reveal the checkbox
            const mouseEnter = new MouseEvent('mouseenter', {{ bubbles: true, cancelable: true }});
            const mouseOver = new MouseEvent('mouseover', {{ bubbles: true, cancelable: true }});
            headerEl.dispatchEvent(mouseEnter);
            headerEl.dispatchEvent(mouseOver);

            // Also dispatch to parent in case the handler is there
            if (headerEl.parentElement) {{
                headerEl.parentElement.dispatchEvent(new MouseEvent('mouseenter', {{ bubbles: true }}));
                headerEl.parentElement.dispatchEvent(new MouseEvent('mouseover', {{ bubbles: true }}));
            }}

            // Wait a moment for the checkbox to appear
            return JSON.stringify({{
                header_found: true,
                header_text: targetText,
                header_rect: {{
                    top: headerEl.getBoundingClientRect().top,
                    left: headerEl.getBoundingClientRect().left,
                }},
                note: 'Hover events dispatched. Checkbox may now be visible.'
            }});
        }})()
        """

        result = self.ff.execute(js)
        print(f"  Hover result: {result}")

        # Wait for checkbox to appear
        time.sleep(0.5)

        # Now try to find and click the select-all checkbox
        # The checkbox typically appears as a div[role='checkbox'] near the header
        js_checkbox = f"""
        (function() {{
            const targetText = {json.dumps(target["text"])};

            // Find the header again
            const divs = document.querySelectorAll('div');
            let headerEl = null;
            for (const div of divs) {{
                const text = (div.textContent || '').trim();
                if (text === targetText && div.offsetHeight > 0) {{
                    headerEl = div;
                    break;
                }}
            }}

            if (!headerEl) {{
                return JSON.stringify({{ error: 'Header disappeared' }});
            }}

            // Look for checkbox near the header
            // Strategy 1: Find nearby div[role='checkbox'] or input[type='checkbox']
            const checkboxes = document.querySelectorAll(
                'div[role="checkbox"], input[type="checkbox"], div[aria-checked]'
            );
            let closestCheckbox = null;
            let closestDistance = Infinity;
            const headerRect = headerEl.getBoundingClientRect();

            for (const cb of checkboxes) {{
                const cbRect = cb.getBoundingClientRect();
                if (cbRect.width === 0 || cbRect.height === 0) continue;
                const dy = Math.abs(cbRect.top - headerRect.top);
                if (dy < 50 && cbRect.left < headerRect.left) {{
                    // Checkbox is to the left of or near the header
                    const distance = dy;
                    if (distance < closestDistance) {{
                        closestDistance = distance;
                        closestCheckbox = cb;
                    }}
                }}
            }}

            if (closestCheckbox) {{
                closestCheckbox.scrollIntoView({{ behavior: 'auto', block: 'center' }});
                closestCheckbox.click();
                return JSON.stringify({{
                    checkbox_clicked: true,
                    checkbox_role: closestCheckbox.getAttribute('role'),
                    checkbox_aria_checked: closestCheckbox.getAttribute('aria-checked'),
                    checkbox_classes: closestCheckbox.className,
                }});
            }}

            // Strategy 2: Try clicking the header itself (sometimes it acts as select-all)
            headerEl.click();
            return JSON.stringify({{
                header_clicked: true,
                note: 'No checkbox found nearby. Clicked header directly.'
            }});
        }})()
        """

        result2 = self.ff.execute(js_checkbox)
        print(f"  Checkbox/click result: {result2}")

        # Check how many photos are now selected
        time.sleep(0.5)
        selected_count = self._count_selected_photos()
        print(f"  Photos selected after click: {selected_count}")

        if selected_count > 0:
            self.results["approach_a_success"] = True

        return selected_count > 0

    # ─── STEP 4: Approach B - Day View ───────────────────────────

    def approach_b_day_view(self, header_index=0):
        """Approach B: Click the date header text to enter day view,
        then select all photos in that view.
        """
        print("\n" + "=" * 60)
        print(f"STEP 3B: Approach B - Day View (header #{header_index})")
        print("=" * 60)

        headers = self.results["date_headers_found"]
        if not headers or header_index >= len(headers):
            print(f"  ⚠ No date header at index {header_index}")
            return False

        target = headers[header_index]
        print(f"  Target date: '{target['text']}'")

        # Click the date header to enter day view
        js = f"""
        (function() {{
            const targetText = {json.dumps(target["text"])};

            // Try to find a clickable date link
            // Google Photos date headers are often <a> links pointing to day view
            const links = document.querySelectorAll('a');
            for (const link of links) {{
                const text = (link.textContent || '').trim();
                if (text === targetText || text.includes(targetText)) {{
                    link.scrollIntoView({{ behavior: 'auto', block: 'center' }});
                    link.click();
                    return JSON.stringify({{
                        clicked: true,
                        element: 'a',
                        href: link.href,
                        text: text
                    }});
                }}
            }}

            // Fallback: find any element with the date text and click it
            const divs = document.querySelectorAll('div, span');
            for (const el of divs) {{
                const text = (el.textContent || '').trim();
                if (text === targetText && el.children.length <= 1 && el.offsetHeight > 0) {{
                    el.scrollIntoView({{ behavior: 'auto', block: 'center' }});
                    el.click();
                    return JSON.stringify({{
                        clicked: true,
                        element: el.tagName,
                        classes: el.className,
                        text: text
                    }});
                }}
            }}

            return JSON.stringify({{ error: 'Date header link not found' }});
        }})()
        """

        result = self.ff.execute(js)
        print(f"  Day view click result: {result}")

        # Wait for day view to load
        time.sleep(2)

        # Check URL - should now contain something like /day/ or /date/
        state = self.ff.state()
        print(f"  Current URL: {state.get('url', 'unknown')[:120]}")

        # Count photos in day view
        photo_count = self._count_visible_photos()
        print(f"  Photos visible in day view: {photo_count}")

        if photo_count > 0:
            # Select all photos (Ctrl+A)
            print("  Attempting Ctrl+A to select all photos...")
            self._select_all_photos()

            time.sleep(0.5)
            selected_count = self._count_selected_photos()
            print(f"  Photos selected: {selected_count}")

            if selected_count > 0:
                self.results["approach_b_success"] = True

        return photo_count > 0

    # ─── STEP 5: Extract Photo URLs ──────────────────────────────

    def extract_photo_urls(self):
        """Extract CDN URLs for all selected/visible photos.

        This extracts the high-res image URLs from the Google Photos CDN
        (fife.usercontent, ggpht, etc.) so they can be downloaded.
        """
        print("\n" + "=" * 60)
        print("STEP 5: Extracting Photo URLs")
        print("=" * 60)

        js = r"""
        (function() {
            const urls = [];

            // Strategy 1: Find all img elements with CDN URLs
            const imgs = document.querySelectorAll('img');
            for (const img of imgs) {
                const src = img.src || '';
                if (
                    src.includes('fife.usercontent') ||
                    src.includes('usercontent.google.com') ||
                    src.includes('ggpht.com') ||
                    src.includes('googleusercontent.com')
                ) {
                    // Try to get largest version by removing size params
                    let cleanUrl = src.replace(/=w\d+-h\d+/, '=w0-h0')
                                      .replace(/=s\d+/, '=s0')
                                      .replace(/=w\d+/, '=w0');
                    urls.push({
                        url: src,
                        clean_url: cleanUrl,
                        natural_width: img.naturalWidth,
                        natural_height: img.naturalHeight,
                    });
                }
            }

            // Strategy 2: For lightbox/opened photos, find the largest img
            const allImgs = document.querySelectorAll('img[src]');
            let largestImg = null;
            let largestArea = 0;
            for (const img of allImgs) {
                if (img.naturalWidth * img.naturalHeight > largestArea) {
                    largestArea = img.naturalWidth * img.naturalHeight;
                    largestImg = img;
                }
            }
            if (largestImg && largestImg.src) {
                urls.push({
                    url: largestImg.src,
                    natural_width: largestImg.naturalWidth,
                    natural_height: largestImg.naturalHeight,
                    note: 'largest_img_on_page'
                });
            }

            // Strategy 3: Get photo links (these open the lightbox)
            const photoLinks = document.querySelectorAll(
                'a[href*="/photo/AF"], a[href*="/photo/"], div[role="gridcell"] a'
            );
            const photoRefs = [];
            for (const link of photoLinks) {
                if (link.href) {
                    photoRefs.push(link.href);
                }
            }

            return JSON.stringify({
                cdn_urls: urls,
                photo_links: photoRefs.slice(0, 20),  // Limit
                total_photo_links: photoRefs.length,
            }, null, 2);
        })()
        """

        result = self.ff.execute(js)
        try:
            data = json.loads(result) if isinstance(result, str) else result
        except (json.JSONDecodeError, TypeError):
            data = {"raw": str(result)[:1000]}

        cdn_urls = data.get("cdn_urls", [])
        photo_links = data.get("photo_links", [])
        print(f"  CDN image URLs found: {len(cdn_urls)}")
        print(f"  Photo links found: {data.get('total_photo_links', 0)}")

        if cdn_urls:
            print("  Sample CDN URLs:")
            for u in cdn_urls[:3]:
                print(f"    {u.get('url', '')[:100]}")
                print(
                    f"    Size: {u.get('natural_width', '?')}x{u.get('natural_height', '?')}"
                )

        self.results["urls_extracted"] = len(cdn_urls)
        return data

    # ─── STEP 6: Download Photos (via Foxdriver + Requests) ─────

    def download_photos_poc(self, save_dir="photos_test"):
        """Proof-of-concept: Export cookies from foxdriver and use them
        to download CDN image URLs with Python requests.

        NOTE: This requires foxdriver's save_cookies() to work properly.
        """
        print("\n" + "=" * 60)
        print("STEP 6: Download Photos (PoC)")
        print("=" * 60)

        # Get cookies from the Google domain
        try:
            cookies = self.ff.save_cookies(domain="google.com")
            print(f"  Got {len(cookies)} cookies for google.com domain")

            # Save cookies for potential use
            cookie_file = Path("foxdriver_cookies.json")
            with open(cookie_file, "w") as f:
                json.dump(cookies, f, indent=2)
            print(f"  Saved cookies to {cookie_file}")

            # Extract URLs first
            url_data = self.extract_photo_urls()
            cdn_urls = url_data.get("cdn_urls", [])

            if cdn_urls:
                print(f"\n  Ready to download {len(cdn_urls)} photos")
                print(
                    "  (Actual download requires requests + cookies - see next steps)"
                )
                print("  Cookie-based download example:")
                print(f"    import requests")
                print(f"    cookies_dict = {{c['name']: c['value'] for c in cookies}}")
                print(f"    resp = requests.get(cdn_url, cookies=cookies_dict)")
        except Exception as e:
            print(f"  ⚠ Cookie extraction failed: {e}")
            print("  This is expected if foxdriver save_cookies needs updating.")

    # ─── STEP 7: Delete Selected Photos ──────────────────────────

    def delete_selected_photos(self, dry_run=True):
        """Delete currently selected photos via the Google Photos UI.

        Steps:
        1. Click the three-dot menu or trash icon
        2. Click "Move to trash"
        3. Confirm if needed
        """
        print("\n" + "=" * 60)
        print(f"STEP 7: Delete Selected Photos {'(DRY RUN)' if dry_run else '(LIVE)'}")
        print("=" * 60)

        selected = self._count_selected_photos()
        print(f"  Photos selected: {selected}")

        if selected == 0:
            print("  ⚠ No photos selected to delete")
            return False

        if dry_run:
            print("  (Dry run - would delete these photos)")
            return False

        # Try to find and click the delete button
        js = r"""
        (function() {
            // Find delete/trash button by various selectors
            const selectors = [
                'div[aria-label*="Delete"]',
                'div[aria-label*="trash"]',
                'div[aria-label*="bin"]',
                'div[aria-label*="Move to"]',
                'button[aria-label*="Delete"]',
                'div[data-tooltip*="Delete"]',
                'div[data-tooltip*="trash"]',
                'span[aria-label*="Delete"]',
            ];

            for (const sel of selectors) {
                const el = document.querySelector(sel);
                if (el && el.offsetHeight > 0) {
                    el.click();
                    return JSON.stringify({
                        clicked: true,
                        selector: sel,
                        text: (el.textContent || '').trim().substring(0, 30),
                    });
                }
            }

            // Fallback: look for any element with "delete" or "trash" in text
            const allElements = document.querySelectorAll(
                'div, button, span, a'
            );
            for (const el of allElements) {
                const text = (el.textContent || '').toLowerCase().trim();
                if (
                    (text === 'delete' || text === 'move to trash' || text === 'trash') &&
                    el.offsetHeight > 0 && el.offsetWidth > 0
                ) {
                    el.click();
                    return JSON.stringify({
                        clicked: true,
                        fallback: true,
                        text: text,
                        tag: el.tagName,
                    });
                }
            }

            return JSON.stringify({ error: 'Delete button not found' });
        })()
        """

        if not dry_run:
            result = self.ff.execute(js)
            print(f"  Delete button click: {result}")

            # Wait for confirmation dialog
            time.sleep(1)

            # Confirm "Move to trash"
            js_confirm = r"""
            (function() {
                // Look for confirmation button
                const confirms = document.querySelectorAll(
                    'div[role="button"], button, span[role="button"]'
                );
                for (const el of confirms) {
                    const text = (el.textContent || '').toLowerCase().trim();
                    if (
                        text.includes('move to trash') ||
                        text.includes('move to bin') ||
                        text.includes('delete')
                    ) {
                        el.click();
                        return JSON.stringify({
                            confirmed: true,
                            text: text,
                        });
                    }
                }
                return JSON.stringify({ error: 'Confirmation button not found' });
            })()
            """

            result2 = self.ff.execute(js_confirm)
            print(f"  Confirm dialog: {result2}")

        return True

    # ─── STEP 8: Navigate Back (from day view) ───────────────────

    def go_back_to_main_grid(self):
        """Navigate back from day view to the main photo grid."""
        print("\n  Going back to main grid...")
        self.ff.execute("window.history.back();")
        time.sleep(1.5)
        state = self.ff.state()
        print(f"  Current URL: {state.get('url', 'unknown')[:120]}")

    # ─── HELPERS ─────────────────────────────────────────────────

    def _count_selected_photos(self):
        """Count how many photos are currently selected (checkboxes checked)."""
        js = r"""
        (function() {
            // Count checked checkboxes or selected gridcells
            const checked = document.querySelectorAll(
                'div[role="checkbox"][aria-checked="true"], ' +
                'input[type="checkbox"]:checked, ' +
                'div[aria-selected="true"]'
            );
            // Also try to detect selection via the selection bar that appears
            const selectionBar = document.querySelector(
                'div[aria-label*="selected"], div[aria-label*="Selected"]'
            );
            let selectionCount = 0;
            if (selectionBar) {
                const match = (selectionBar.textContent || '').match(/(\d+)\s*selected/i);
                if (match) selectionCount = parseInt(match[1]);
            }
            return JSON.stringify({
                checked_checkboxes: checked.length,
                selection_bar_count: selectionCount,
                any_selected: checked.length > 0 || selectionCount > 0,
            });
        })()
        """
        result = self.ff.execute(js)
        try:
            data = json.loads(result) if isinstance(result, str) else result
            return max(
                data.get("checked_checkboxes", 0), data.get("selection_bar_count", 0)
            )
        except (json.JSONDecodeError, TypeError):
            return 0

    def _count_visible_photos(self):
        """Count visible photo elements."""
        js = """
        (function() {
            const links = document.querySelectorAll(
                'a[href*="/photo/AF"], a[href*="/photo/"], div[role="gridcell"] a'
            );
            let visible = 0;
            for (const link of links) {
                const rect = link.getBoundingClientRect();
                if (rect.width > 0 && rect.height > 0) visible++;
            }
            return JSON.stringify({ total: links.length, visible: visible });
        })()
        """
        result = self.ff.execute(js)
        try:
            return json.loads(result).get("visible", 0)
        except (json.JSONDecodeError, TypeError):
            return 0

    def _select_all_photos(self):
        """Press Ctrl+A to select all photos on the page."""
        # Find a focusable element and press Ctrl+A
        js = r"""
        (function() {
            // Focus the document body first
            document.body.focus();

            // Dispatch Ctrl+A
            const event = new KeyboardEvent('keydown', {
                key: 'a',
                code: 'KeyA',
                ctrlKey: true,
                metaKey: true,
                bubbles: true,
            });
            document.dispatchEvent(event);

            // Also try the shortcut via a clickable element
            const grid = document.querySelector(
                'div[role="grid"], div[role="list"], div[role="main"]'
            );
            if (grid) {
                grid.focus();
                grid.dispatchEvent(event);
            }

            return JSON.stringify({ ctrl_a_sent: true });
        })()
        """
        self.ff.execute(js)

    # ─── MAIN EXPERIMENT ─────────────────────────────────────────

    def run(self):
        """Run the full experiment."""
        print("\n" + "=" * 60)
        print("=  DATE-CHUNK GOOGLE PHOTOS EXPERIMENT")
        print("=  Using foxdriver (Firefox automation)")
        print("=" * 60)

        try:
            # Step 1: Navigate & login
            self.navigate_to_photos()

            # Step 2: Discover date headers
            data = self.discover_date_headers()

            if not self.results["date_headers_found"]:
                print("\n⚠ No date headers found. The DOM structure may have changed.")
                print(
                    "  Check the aria snapshot above to identify the correct elements."
                )
                print("  Try running with Approach B (day view links) instead.")
            else:
                # Step 3a: Try hover + select-all approach
                print("\n" + "-" * 40)
                print("Trying APPROACH A: Hover + Select-All Checkbox")
                print("-" * 40)
                success_a = self.approach_a_hover_select(0)

                # Step 3b: Try day view approach
                print("\n" + "-" * 40)
                print("Trying APPROACH B: Day View")
                print("-" * 40)
                success_b = self.approach_b_day_view(0)

                # Step 5: Extract photo URLs
                self.extract_photo_urls()

                # Step 6: Download PoC
                self.download_photos_poc()

                # Step 7: Delete (dry run)
                self.delete_selected_photos(dry_run=True)

                # Step 8: Go back if in day view
                if success_b:
                    self.go_back_to_main_grid()

            # Summary
            print("\n" + "=" * 60)
            print("EXPERIMENT RESULTS")
            print("=" * 60)
            print(f"  Date headers found: {len(self.results['date_headers_found'])}")
            print(f"  Approach A success: {self.results['approach_a_success']}")
            print(f"  Approach B success: {self.results['approach_b_success']}")
            print(f"  CDN URLs extracted: {self.results['urls_extracted']}")
            if self.results["errors"]:
                print(f"  Errors: {len(self.results['errors'])}")
                for e in self.results["errors"]:
                    print(f"    - {e}")

            # Save results
            with open("experiment_results.json", "w") as f:
                json.dump(self.results, f, indent=2, default=str)
            print("\n  Results saved to experiment_results.json")

        except Exception as e:
            print(f"\n❌ Experiment failed: {e}")
            import traceback

            traceback.print_exc()
            raise

        finally:
            print("\n" + "=" * 60)
            print("Experiment complete. Firefox browser remains open for inspection.")
            print("Close it manually when done.")
            print("=" * 60)


# ─── ENTRY POINT ─────────────────────────────────────────────────

if __name__ == "__main__":
    exp = DateChunkExperiment()
    exp.run()
