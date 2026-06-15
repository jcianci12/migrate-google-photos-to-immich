# -*- coding: utf-8 -*-
"""
Quick sign-in and date-chunk test for Google Photos via foxdriver.
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\jcian\OneDrive\Desktop\IT\foxdriver").parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from foxdriver import Firefox

ff = Firefox(timeout=15)
DEADLINE = time.time() + 300  # 5 min hard deadline

print("Connected. Tabs:")
for t in ff.list_tabs():
    print(f"  [{t['id']}] {t.get('title', '')[:60]}")

# ────────────────────────────────────────────────
# Step 1: Navigate to Google Photos on the active tab
print("\n=== Step 1: Navigate to Google Photos ===")
print("  Calling navigate('https://photos.google.com') ...")
try:
    ff.navigate("https://photos.google.com", wait_until="load")
except Exception as e:
    print(f"  navigate error (may be ok): {e}")

time.sleep(2)
s = ff.state()
print(f"  URL: {(s.get('url') or '')[:120]}")
print(f"  Title: {s.get('title', '')[:60]}")

# ────────────────────────────────────────────────
# Step 2: Poll URL until we see photos grid or sign-in prompt
print("\n=== Step 2: Wait for Google Photos or Sign-In ===")
print("  (If sign-in page appears, sign in manually in Firefox)")

last_url = ""
for i in range(90):
    if time.time() > DEADLINE:
        print("  HARD DEADLINE exceeded")
        break

    try:
        s = ff.state()
        url = (s.get("url") or "")[:120]
    except Exception as e:
        print(f"  [{i:3d}] state error: {e}")
        time.sleep(2)
        continue

    if url != last_url:
        print(f"  [{i:3d}] {url}")
        last_url = url

    # SUCCESS: photos grid
    if "photos.google.com" in url and "/about/" not in url:
        count = ff.execute("document.querySelectorAll('a[href*=\"/photo/AF\"]').length")
        if count > 0:
            print(f"\n  >>> DONE! Signed in. {count} photos visible. <<<")
            break

    # Sign-in page detected
    if "accounts.google.com" in url:
        if i % 15 == 0:
            print("  >>> PLEASE SIGN IN TO GOOGLE IN FIREFOX <<<")

    # About page - try clicking "Go to Google Photos" button
    if "/photos/about/" in url and i % 10 == 0:
        print("  >>> Auto-clicking 'Go to Google Photos' button...")
        ff.execute("""
        (function(){
            var all = document.querySelectorAll('a, button, div[role="button"]');
            for(var i=0;i<all.length;i++){
                var t = (all[i].textContent||'').toLowerCase();
                if(t.includes('go to google photos') || t.includes('sign in') || t.includes('get started')){
                    all[i].click();
                    return 'clicked: ' + t.substring(0,30);
                }
            }
            return 'button not found';
        })()
        """)

    time.sleep(2)
else:
    print("\n  Timed out. Final URL:", url)
    print("  To proceed: sign into Google in Firefox manually, then re-run.")
    sys.exit(1)

# ────────────────────────────────────────────────
# Step 3: Discover date headers
print("\n=== Step 3: Discover Date Headers ===")

js = r"""
(function() {
    var results = [];
    var patterns = [
        /^[A-Z][a-z]{2}\s\d{1,2}(,\s\d{4})?$/,
        /^Yesterday$/i, /^Today$/i,
        /^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)(day)?$/i,
        /^(Last week|Last month)/i,
    ];
    var all = document.querySelectorAll('div, span, a, time, h1, h2, h3');
    for (var i = 0; i < all.length; i++) {
        var el = all[i];
        var text = (el.textContent || '').trim();
        if (text.length < 3 || text.length > 40 || el.children.length > 2) continue;
        for (var p = 0; p < patterns.length; p++) {
            if (patterns[p].test(text)) {
                var r = el.getBoundingClientRect();
                if (r.height < 5 || r.width < 30) continue;
                results.push({
                    text: text,
                    tag: el.tagName.toLowerCase(),
                    cls: (el.className||'').substring(0,60),
                    role: el.getAttribute('role')||'',
                    href: el.href||'',
                    top: Math.round(r.top),
                    left: Math.round(r.left),
                });
                break;
            }
        }
        if (results.length >= 30) break;
    }
    return JSON.stringify({
        headers: results,
        photo_count: document.querySelectorAll('a[href*="/photo/AF"]').length
    });
})()
"""

raw = ff.execute(js)
data = json.loads(raw)
headers = data.get("headers", [])
print(f"  Photos visible: {data.get('photo_count', 0)}")
print(f"  Date headers found: {len(headers)}")
for h in headers[:10]:
    print(f"    '{h['text']}' [{h['tag']}] pos=({h['top']},{h['left']})")

if not headers:
    print("\n  No date headers via text patterns. Dumping aria snapshot...")
    snap = ff.aria_snapshot(max_depth=12)
    print(snap[:3000])
    sys.exit(0)

# ────────────────────────────────────────────────
# Step 4: Try hover on first date header
print("\n=== Step 4: Hover First Date Header ===")

first = headers[0]
print(f"  Target: '{first['text']}'")

# Use foxdriver's actual hover() method!
try:
    # Find the element by text and create a unique selector
    # foxdriver hover() needs a CSS selector
    # We'll use JS to add a temporary ID, then hover it
    ff.execute(f"""
    (function() {{
        var t = {json.dumps(first["text"])};
        var all = document.querySelectorAll('div, span');
        for(var i=0;i<all.length;i++) {{
            if((all[i].textContent||'').trim()===t && all[i].children.length<=2) {{
                all[i].id = '__foxdriver_date_target__';
                return 'tagged';
            }}
        }}
        return 'not found';
    }})()
    """)

    result = ff.hover("#__foxdriver_date_target__")
    print(f"  hover() result: {result}")
except Exception as e:
    print(f"  hover() failed: {e}")
    # Fallback: dispatch hover events via JS
    ff.execute("""
    (function(){
        var el = document.getElementById('__foxdriver_date_target__');
        if(!el) return 'no element';
        ['mouseenter','mouseover','pointerenter','pointerover'].forEach(function(e){
            el.dispatchEvent(new MouseEvent(e, {bubbles:true,cancelable:true}));
        });
        if(el.parentElement) {
            el.parentElement.dispatchEvent(new MouseEvent('mouseenter',{bubbles:true}));
            el.parentElement.dispatchEvent(new MouseEvent('mouseover',{bubbles:true}));
        }
        return 'events dispatched';
    })()
    """)

time.sleep(0.5)

# Check for revealed checkbox
cb_result = ff.execute(r"""
(function(){
    var cbs = document.querySelectorAll('div[role="checkbox"], input[type="checkbox"]');
    var visible = [];
    for(var i=0;i<cbs.length;i++){
        var r = cbs[i].getBoundingClientRect();
        if(r.width > 0 && r.height > 0 && r.top > 0 && r.top < window.innerHeight){
            visible.push({
                idx: i,
                role: cbs[i].getAttribute('role')||'input',
                checked: cbs[i].getAttribute('aria-checked')||cbs[i].checked,
                cls: (cbs[i].className||'').substring(0,40),
                top: Math.round(r.top),
                left: Math.round(r.left),
            });
        }
    }
    return JSON.stringify({total: cbs.length, visible: visible.slice(0,10)});
})()
""")
cb_data = json.loads(cb_result)
print(f"  Total checkboxes on page: {cb_data.get('total', 0)}")
print(f"  Visible checkboxes: {len(cb_data.get('visible', []))}")
for cb in cb_data.get("visible", [])[:5]:
    print(
        f"    [{cb['idx']}] {cb.get('role', '?')} checked={cb.get('checked', '?')} pos=({cb['top']},{cb['left']})"
    )

# If we found a visible checkbox near the date header, click it
date_top = first.get("top", 0) if isinstance(first, dict) else 0
for cb in cb_data.get("visible", []):
    if abs(cb.get("top", 0) - date_top) < 80:
        print(f"\n  >>> Found checkbox near date header! Clicking index {cb['idx']}...")
        # Click it via JS (more reliable than CSS selector)
        ff.execute(f"""
        (function(){{
            var cbs = document.querySelectorAll('div[role="checkbox"], input[type="checkbox"]');
            var target = cbs[{cb["idx"]}];
            if(target) {{
                target.click();
                return 'clicked checkbox ' + {cb["idx"]};
            }}
            return 'not found';
        }})()
        """)
        time.sleep(0.5)

        # Check selection count
        sel = ff.execute("""
        (function(){
            var bar = document.querySelector('div[aria-label*="selected"], div[aria-label*="Selected"]');
            if(bar){
                var m = (bar.textContent||'').match(/(\\d+)\\s*selected/i);
                return m ? parseInt(m[1]) : 0;
            }
            var cbs = document.querySelectorAll('div[role="checkbox"][aria-checked="true"]');
            return cbs.length;
        })()
        """)
        print(f"  >>> Photos selected: {sel}")
        break

# ────────────────────────────────────────────────
# Step 5: Test in-memory download via fetch_as_base64
print("\n=== Step 5: Test fetch_as_base64 ===")

test_url = ff.execute(r"""
(function(){
    var imgs = document.querySelectorAll('img[src]');
    for(var i=0;i<imgs.length;i++){
        var s = imgs[i].src;
        if(s.includes('usercontent')||s.includes('ggpht')||s.includes('googleusercontent')){
            // Get largest version
            return s.replace(/=w\d+-h\d+/,'=w0-h0').replace(/=s\d+/,'=s0');
        }
    }
    return null;
})()
""")

if test_url:
    print(f"  URL: {test_url[:120]}...")
    try:
        result = ff.fetch_as_base64(test_url)
        if result and "dataUrl" in result:
            size = result.get("size", 0)
            print(
                f"  SUCCESS! {size} bytes ({size / 1024:.1f} KB), type: {result.get('type', '?')}"
            )
        elif result and "error" in result:
            print(f"  Error: {result['error']}")
        else:
            print(f"  Unexpected: {str(result)[:200]}")
    except Exception as e:
        print(f"  Failed: {e}")
else:
    print("  No CDN image URL found on page")

# ────────────────────────────────────────────────
print("\n=== DONE ===")
print("Firefox window stays open for manual inspection.")
print(f"Date headers found: {len(headers)}")
if headers:
    print(f"First header: '{headers[0]['text']}'")
