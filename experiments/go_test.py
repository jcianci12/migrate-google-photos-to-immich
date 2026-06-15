# -*- coding: utf-8 -*-
"""
Google Photos Date-Chunk Test
=============================
Fast timeout on everything. Verifies foxdriver is connected first.
"""

import json, sys, time, os
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\jcian\OneDrive\Desktop\IT\foxdriver").parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from foxdriver import Firefox

# ── 10-SECOND CONNECTIVITY CHECK ──────────────────────────
print("Checking foxdriver connection...", end=" ", flush=True)
deadline = time.time() + 10
ff = Firefox(timeout=5)
while time.time() < deadline:
    try:
        h = ff.health()
        if h.get("status") == "ok":
            print("CONNECTED!")
            break
        if h.get("status") == "no_extension":
            print("\n  Bridge is up but Firefox extension not connected.")
            print("  In Firefox: about:debugging -> This Firefox -> Reload foxdriver")
            sys.exit(1)
    except Exception:
        pass
    time.sleep(0.5)
else:
    print("\n  Bridge not reachable. Start it with:")
    print("  set PYTHONPATH=C:\\Users\\jcian\\OneDrive\\Desktop\\IT")
    print("  python -m foxdriver.bridge")
    sys.exit(1)


# ── QUICK TEST ────────────────────────────────────────────
def step(msg, timeout=30):
    print(f"\n--- {msg} ---")
    return time.time() + timeout


def check_deadline(dl, msg="timeout"):
    if time.time() > dl:
        print(f"  TIMEOUT: {msg}")
        return True
    return False


dl = step("Navigate to Google Photos", 300)
try:
    ff.navigate("https://photos.google.com", wait_until="load")
except Exception as e:
    print(f"  navigate warning: {e}")
time.sleep(2)

print("  Polling for photos grid (sign in if prompted)...")
for i in range(150):
    if check_deadline(dl, "navigation"):
        sys.exit(1)
    try:
        s = ff.state()
        url = (s.get("url") or "")[:120]
    except:
        time.sleep(2)
        continue

    if i % 10 == 0:
        print(f"  [{i:2d}] {url}")

    # Signed in?
    if "photos.google.com" in url and "/about/" not in url:
        c = ff.execute("document.querySelectorAll('a[href*=\"/photo/AF\"]').length")
        if c > 0:
            print(f"\n  SIGNED IN! {c} photos visible.")
            break

    # Auto-click sign-in if on about page
    if "/photos/about/" in url and i % 5 == 0:
        ff.execute("""
        (function(){var a=document.querySelectorAll('a,button');
        for(var i=0;i<a.length;i++){
         var t=(a[i].textContent||'').toLowerCase();
         if(/visit google photos|go to google photos|sign in|get started/.test(t)){a[i].click();return t}
        }return 0})()""")

    time.sleep(2)
else:
    print("  Timed out. Sign into Google in Firefox and re-run.")
    sys.exit(1)

# ── DISCOVER DATE HEADERS ─────────────────────────────────
dl = step("Discover date headers", 30)

raw = ff.execute(r"""
(function(){
 var r=[],p=[/^[A-Z][a-z]{2}\s\d{1,2}/,/^Yesterday$/i,/^Today$/i,
  /^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)(day)?$/i,/^Last (week|month)/i];
 var a=document.querySelectorAll('div,span,a,time');
 for(var i=0;i<a.length;i++){
  var e=a[i],t=(e.textContent||'').trim();
  if(t.length<3||t.length>40||e.children.length>2)continue;
  for(var j=0;j<p.length;j++){
   if(p[j].test(t)){
    var rr=e.getBoundingClientRect();
    if(rr.height<5||rr.width<30)continue;
    r.push({text:t,tag:e.tagName,top:Math.round(rr.top),left:Math.round(rr.left)});
    break}}
  if(r.length>=30)break}
 return JSON.stringify({headers:r,photos:document.querySelectorAll('a[href*="/photo/AF"]').length})})()
""")

data = json.loads(raw)
headers = data.get("headers", [])
print(f"  Photos: {data.get('photos', 0)}  |  Date headers: {len(headers)}")
for h in headers[:8]:
    print(f"    '{h['text']}' [{h['tag']}] at ({h['top']},{h['left']})")

if not headers:
    print("  No date headers found. Dumping aria snapshot...")
    print(ff.aria_snapshot(max_depth=10)[:2000])
    sys.exit(0)

# ── HOVER FIRST DATE HEADER ───────────────────────────────
dl = step("Hover first date header", 30)
first = headers[0]
print(f"  Target: '{first['text']}'")

# Tag element by text
ff.execute(f"""
(function(){{
 var t={json.dumps(first["text"])},a=document.querySelectorAll('div,span');
 for(var i=0;i<a.length;i++)
  if((a[i].textContent||'').trim()===t){{a[i].id='__fdt__';return 1}}
 return 0}})()
""")

# Use foxdriver hover
try:
    ff.hover("#__fdt__")
    print("  hover() OK")
except Exception as e:
    print(f"  hover() failed: {e}")
    # JS fallback
    ff.execute("""
    (function(){var e=document.getElementById('__fdt__');if(!e)return;
    ['mouseenter','mouseover'].forEach(function(n){
     e.dispatchEvent(new MouseEvent(n,{bubbles:true,cancelable:true}))});
    if(e.parentElement)e.parentElement.dispatchEvent(new MouseEvent('mouseenter',{bubbles:true}))})()
    """)
    print("  JS hover fallback dispatched")

time.sleep(0.5)

# Look for revealed checkbox
cbs = ff.execute(r"""
(function(){var v=[],c=document.querySelectorAll('div[role="checkbox"],input[type="checkbox"]');
for(var i=0;i<c.length;i++){var r=c[i].getBoundingClientRect();
 if(r.width>0&&r.height>0&&r.top>0&&r.top<window.innerHeight)
  v.push({i:i,top:Math.round(r.top),left:Math.round(r.left),
   checked:c[i].getAttribute('aria-checked')||c[i].checked,
   cls:(c[i].className||'').substring(0,30)})}
return JSON.stringify({total:c.length,visible:v})})()
""")
cb_data = json.loads(cbs)
print(
    f"  Checkboxes: {cb_data.get('total', 0)} total, {len(cb_data.get('visible', []))} visible"
)
for cb in cb_data.get("visible", [])[:5]:
    near = " <-- NEAR HEADER" if abs(cb.get("top", 9999) - first["top"]) < 80 else ""
    print(f"    [{cb['i']}] top={cb['top']} checked={cb.get('checked', '?')}{near}")

# Click the nearest checkbox
best = None
for cb in cb_data.get("visible", []):
    if abs(cb.get("top", 9999) - first["top"]) < 80:
        best = cb
        break

if best:
    print(f"\n  Clicking checkbox [{best['i']}]...")
    ff.execute(
        f'document.querySelectorAll(\'div[role="checkbox"],input[type="checkbox"]\')[{best["i"]}].click()'
    )
    time.sleep(0.5)
    sel = ff.execute("""
    (function(){var b=document.querySelector('div[aria-label*=\"selected\"]');
     if(b){var m=(b.textContent||'').match(/(\\d+)\\s*selected/i);return m?parseInt(m[1]):0}
     return document.querySelectorAll('div[role=\"checkbox\"][aria-checked=\"true\"]').length})()
    """)
    print(f"  >>> {sel} PHOTOS SELECTED <<<")
else:
    print("  No checkbox near date header found")

# ── TEST DOWNLOAD ─────────────────────────────────────────
dl = step("Test fetch_as_base64 download", 30)

img_url = ff.execute(r"""
(function(){var i=document.querySelectorAll('img[src]');
 for(var j=0;j<i.length;j++){var s=i[j].src;
  if(s.includes('usercontent')||s.includes('ggpht'))return s.replace(/=w\d+-h\d+/,'=w0-h0')}
 return null})()
""")

if img_url:
    print(f"  URL: {img_url[:100]}...")
    try:
        r = ff.fetch_as_base64(img_url)
        if r and "dataUrl" in r:
            print(
                f"  DOWNLOADED: {r.get('size', 0)} bytes ({r.get('size', 0) / 1024:.1f} KB)"
            )
        elif r and "error" in r:
            print(f"  Error: {r['error']}")
        else:
            print(f"  Result: {str(r)[:150]}")
    except Exception as e:
        print(f"  Failed: {e}")
else:
    print("  No CDN image URL found")

print("\n=== DONE ===")
print(
    f"Dates: {len(headers)}, hover: OK, download: {'tested' if img_url else 'skipped'}"
)
