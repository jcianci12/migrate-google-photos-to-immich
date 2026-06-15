# -*- coding: utf-8 -*-
"""
Quick Date-Chunk Explorer - Google Photos via foxdriver
=======================================================
Tests whether we can find and interact with date headers on Google Photos.
Every step has a hard timeout. Bails out cleanly on any failure.
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\jcian\OneDrive\Desktop\IT\foxdriver").parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from foxdriver import Firefox

DEADLINE = time.time() + 180  # 3 min hard deadline for the whole experiment


def bail(reason):
    print(f"\n>>> BAILING OUT: {reason}")
    sys.exit(1)


def step(label):
    print(f"\n{'=' * 50}")
    print(f"  {label}")
    print(f"{'=' * 50}")


# ────────────────────────────────────────────────
step("Connect to foxdriver")
ff = Firefox(timeout=10)
print(f"  Ping: {ff.ping()}")
print(f"  Health: {ff.health()}")

# ────────────────────────────────────────────────
step("Open Google Photos in a new tab")

# Close any existing photos tabs
for t in ff.list_tabs():
    u = (t.get("url") or "").lower()
    if "photo" in u and "facebook" not in u:
        try:
            ff.close_tab(t["id"])
            print(f"  Closed: {t.get('url', '')[:60]}")
        except Exception:
            pass

ff.new_tab("https://photos.google.com")
time.sleep(3)

# ────────────────────────────────────────────────
step("Wait for Google Photos (polling URL, 2 min max)")

landed = False
for i in range(60):
    if time.time() > DEADLINE:
        bail("Hard deadline exceeded")

    try:
        s = ff.state()
        url = (s.get("url") or "")[:120]
    except Exception as e:
        print(f"  [{i:3d}] state() failed: {e}")
        time.sleep(2)
        continue

    if i == 0 or i % 10 == 0:
        print(f"  [{i:3d}] {url}")

    # SUCCESS: on photos.google.com with actual photos
    if "photos.google.com" in url and "/about/" not in url:
        count = ff.execute("document.querySelectorAll('a[href*=\"/photo/AF\"]').length")
        if count > 0:
            print(f"\n  >>> SIGNED IN! {count} photos visible <<<")
            landed = True
            break

    time.sleep(2)

if not landed:
    bail("Never reached Google Photos grid. Sign in first!")

# ────────────────────────────────────────────────
step("Discover date headers on the page")

js_find_dates = r"""
(function() {
    var results = [];
    // Google Photos groups photos under date labels like "Jun 3", "Yesterday", etc.
    // These are usually <div> or <span> elements near the top of each date section.

    // Strategy 1: Look for elements whose text matches date patterns
    var datePatterns = [
        /^[A-Z][a-z]{2}\s\d{1,2}(,\s\d{4})?$/,  // "Jun 3" or "Jun 3, 2026"
        /^[A-Z][a-z]{2}\s\d{1,2}\s[-–]\s[A-Z][a-z]{2}\s\d{1,2}/,  // "Jun 3 - Jun 5"
        /^Yesterday$/i,
        /^Today$/i,
        /^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)$/i,
        /^(Last week|Last month|Earlier this)/i,
    ];

    var all = document.querySelectorAll('div, span, a, h1, h2, h3, h4, time');

    for (var i = 0; i < all.length; i++) {
        var el = all[i];
        var text = (el.textContent || '').trim();
        if (text.length < 3 || text.length > 40) continue;
        if (el.children.length > 2) continue;  // too nested

        for (var p = 0; p < datePatterns.length; p++) {
            if (datePatterns[p].test(text)) {
                var rect = el.getBoundingClientRect();
                if (rect.height < 5 || rect.width < 30) continue;

                results.push({
                    text: text,
                    tag: el.tagName.toLowerCase(),
                    class: (el.className || '').substring(0, 80),
                    role: el.getAttribute('role') || '',
                    href: el.href || '',
                    top: Math.round(rect.top),
                    left: Math.round(rect.left),
                    width: Math.round(rect.width),
                    height: Math.round(rect.height),
                });
                break;
            }
        }
        if (results.length >= 30) break;
    }

    return JSON.stringify({
        headers: results,
        total_photo_links: document.querySelectorAll('a[href*="/photo/AF"]').length,
        page_url: window.location.href,
    });
})()
"""

result_str = ff.execute(js_find_dates)
try:
    data = json.loads(result_str)
    headers = data.get("headers", [])
except Exception:
    print(f"  Raw result: {str(result_str)[:500]}")
    bail("Failed to parse date discovery result")

print(f"  Total photos on page: {data.get('total_photo_links', 0)}")
print(f"  Date headers found: {len(headers)}")

for h in headers[:15]:
    print(
        f"    '{h['text']}'  [{h['tag']}.{h['class'][:30]}]  pos=({h['top']},{h['left']})"
    )

if not headers:
    print("\n  No date headers found with text patterns.")
    print("  Let's dump the aria snapshot to see what's on the page...")
    snapshot = ff.aria_snapshot(max_depth=12)
    print(f"\n  ARIA SNAPSHOT (first 3000 chars):")
    print(snapshot[:3000])
    bail("No date headers found. DOM may have changed.")

# ────────────────────────────────────────────────
step("Test Approach A: Hover first date header to reveal checkbox")

first = headers[0]
print(f"  Target: '{first['text']}'")

# Find it by text and hover
hover_result = ff.execute(f"""
(function() {{
    var target = {json.dumps(first["text"])};
    var all = document.querySelectorAll('div, span');
    for (var i = 0; i < all.length; i++) {{
        if ((all[i].textContent || '').trim() === target && all[i].children.length <= 2) {{
            all[i].scrollIntoView({{block: 'center'}});
            // Use foxdriver's hover via mouse events
            ['mouseenter','mouseover','pointerenter','pointerover'].forEach(function(evt) {{
                all[i].dispatchEvent(new MouseEvent(evt, {{bubbles: true, cancelable: true}}));
            }});
            if (all[i].parentElement) {{
                all[i].parentElement.dispatchEvent(new MouseEvent('mouseenter', {{bubbles: true}}));
            }}
            return JSON.stringify({{
                found: true,
                tag: all[i].tagName,
                class: (all[i].className||'').substring(0,40),
                rect: {{
                    top: all[i].getBoundingClientRect().top,
                    left: all[i].getBoundingClientRect().left,
                }}
            }});
        }}
    }}
    return JSON.stringify({{found: false, error: 'element not found by text'}});
}})()
""")
print(f"  Hover JS result: {hover_result}")

time.sleep(0.5)

# Now look for the revealed checkbox
checkbox_result = ff.execute(r"""
(function() {
    var checkboxes = document.querySelectorAll(
        'div[role="checkbox"], input[type="checkbox"], div[aria-checked]'
    );
    var visible = [];
    for (var i = 0; i < checkboxes.length; i++) {
        var cb = checkboxes[i];
        var rect = cb.getBoundingClientRect();
        if (rect.width > 0 && rect.height > 0 && rect.top > 0 && rect.top < window.innerHeight) {
            visible.push({
                index: i,
                role: cb.getAttribute('role'),
                checked: cb.getAttribute('aria-checked'),
                class: (cb.className || '').substring(0, 40),
                top: Math.round(rect.top),
                left: Math.round(rect.left),
            });
        }
    }
    return JSON.stringify({visible_checkboxes: visible, total: checkboxes.length});
})()
""")

try:
    cb_data = json.loads(checkbox_result)
    print(f"  Visible checkboxes: {len(cb_data.get('visible_checkboxes', []))}")
    for cb in cb_data.get("visible_checkboxes", [])[:5]:
        print(
            f"    [{cb['index']}] {cb.get('role', '?')} checked={cb.get('checked', '?')} pos=({cb['top']},{cb['left']})"
        )
except Exception:
    print(f"  Checkbox result (raw): {checkbox_result[:300]}")

# ────────────────────────────────────────────────
step("Test Approach B: Click first date header to enter Day View")

# Try clicking the date header text
click_result = ff.execute(f"""
(function() {{
    var target = {json.dumps(first["text"])};
    var all = document.querySelectorAll('div, span, a');
    for (var i = 0; i < all.length; i++) {{
        var t = (all[i].textContent || '').trim();
        if (t === target && all[i].children.length <= 2) {{
            all[i].scrollIntoView({{block: 'center'}});
            all[i].click();
            return JSON.stringify({{clicked: true, tag: all[i].tagName, href: all[i].href || 'n/a'}});
        }}
    }}
    return JSON.stringify({{clicked: false, error: 'not found'}});
}})()
""")
print(f"  Click result: {click_result}")

time.sleep(2)

# Check URL change
s = ff.state()
print(f"  URL after click: {(s.get('url') or '')[:120]}")

# Count photos in day view
day_count = ff.execute("document.querySelectorAll('a[href*=\"/photo/AF\"]').length")
print(f"  Photos in view: {day_count}")

# ────────────────────────────────────────────────
step("Extract sample photo CDN URLs")

# If we have photos visible, try to get their CDN URLs
if day_count > 0 or data.get("total_photo_links", 0) > 0:
    cdn_js = r"""
    (function() {
        var urls = [];
        var imgs = document.querySelectorAll('img[src]');
        for (var i = 0; i < imgs.length; i++) {
            var src = imgs[i].src;
            if (src.includes('usercontent') || src.includes('ggpht') || src.includes('googleusercontent')) {
                urls.push({
                    url: src.substring(0, 120),
                    w: imgs[i].naturalWidth,
                    h: imgs[i].naturalHeight,
                });
            }
        }
        return JSON.stringify({cdn_count: urls.length, samples: urls.slice(0, 5)});
    })()
    """
    cdn_result = ff.execute(cdn_js)
    try:
        cdn = json.loads(cdn_result)
        print(f"  CDN image URLs found: {cdn.get('cdn_count', 0)}")
        for u in cdn.get("samples", [])[:3]:
            print(f"    {u.get('url', '')} ({u.get('w')}x{u.get('h')})")
    except Exception:
        print(f"  Raw: {cdn_result[:300]}")

# ────────────────────────────────────────────────
step("Test fetch_as_base64 (download a thumbnail in-memory)")

# Pick the first CDN URL and download it
cdn_js2 = r"""
(function() {
    var imgs = document.querySelectorAll('img[src]');
    for (var i = 0; i < imgs.length; i++) {
        var src = imgs[i].src;
        if (src.includes('usercontent') || src.includes('ggpht') || src.includes('googleusercontent')) {
            return src;
        }
    }
    return null;
})()
"""
test_url = ff.execute(cdn_js2)
if test_url:
    print(f"  Fetching: {test_url[:100]}...")
    try:
        result = ff.fetch_as_base64(test_url)
        if result and "dataUrl" in result:
            size = result.get("size", 0)
            print(f"  SUCCESS! Downloaded {size} bytes ({size / 1024:.1f} KB)")
        elif result and "error" in result:
            print(f"  fetch_as_base64 error: {result['error']}")
        else:
            print(f"  Unexpected result: {str(result)[:200]}")
    except Exception as e:
        print(f"  fetch_as_base64 failed: {e}")
else:
    print("  No CDN URL found to test download")

# ────────────────────────────────────────────────
print("\n" + "=" * 50)
print("  EXPERIMENT COMPLETE")
print("=" * 50)
print(f"  Date headers discovered: {len(headers)}")
print(f"  Approach A (hover): attempted on '{first['text']}'")
print(f"  Approach B (day view): day_count={day_count}")
print(f"  fetch_as_base64: tested")
print("\n  Firefox window stays open for manual inspection.")
