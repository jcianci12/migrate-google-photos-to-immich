# -*- coding: utf-8 -*-
"""
Quick test: download visible photos, delete, refresh, repeat.
No scrolling, no sections - just what's on screen right now.
"""

import json, sys, time, hashlib, base64
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(r"C:\Users\jcian\OneDrive\Desktop\IT\foxdriver").parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from foxdriver import Firefox

PHOTOS_DIR = Path("photos")
DRY_RUN = True  # Set False to actually delete

last_ts = time.time()


def log(msg):
    global last_ts
    now = time.time()
    d = int((now - last_ts) * 1000)
    last_ts = now
    print(f"  [+{d:>5}ms] {msg}")


# ── Connect ─────────────────────────────────────────────────
ff = Firefox(timeout=10)
dl = time.time() + 10
while time.time() < dl:
    try:
        if ff.health().get("status") == "ok":
            break
    except:
        pass
        time.sleep(0.5)
else:
    log("Not connected")
    sys.exit(1)
log("Connected")

# ── Already signed in, already on Recently Added ────────────


def save_photo(data_url):
    if not data_url or "," not in data_url:
        return None
    header, b64 = data_url.split(",", 1)
    data = base64.b64decode(b64)
    ext = ".jpg"
    if "image/png" in header:
        ext = ".png"
    elif "image/gif" in header:
        ext = ".gif"
    elif "image/webp" in header:
        ext = ".webp"
    now = datetime.now()
    subdir = PHOTOS_DIR / str(now.year) / f"{now.month:02d}"
    subdir.mkdir(parents=True, exist_ok=True)
    fname = f"{now.strftime('%Y%m%d_%H%M%S')}_{len(data)}{ext}"
    path = subdir / fname
    path.write_bytes(data)
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while c := f.read(65536):
            h.update(c)
    return str(path), h.hexdigest()


def get_visible_checkbox_count():
    return ff.execute("""
    (function(){
        var cbs = document.querySelectorAll('.ckGgle[role="checkbox"]');
        var n = 0;
        for(var i=0;i<cbs.length;i++){
            var r = cbs[i].getBoundingClientRect();
            if(r.width > 0 && r.height > 0 && r.top > 0 && r.top < window.innerHeight) n++;
        }
        return n;
    })()
    """)


def select_all_visible():
    return ff.execute("""
    (function(){
        var cbs = document.querySelectorAll('.ckGgle[role="checkbox"]');
        var n = 0;
        for(var i=0;i<cbs.length;i++){
            var r = cbs[i].getBoundingClientRect();
            if(r.width > 0 && r.height > 0 && r.top > 0 && r.top < window.innerHeight){
                cbs[i].click(); n++;
            }
        }
        return n;
    })()
    """)


def get_cdn_urls():
    raw = ff.execute("""
    (function(){
        var all = document.querySelectorAll('*'), urls = [], seen = {};
        for(var i=0;i<all.length;i++){
            var bg = window.getComputedStyle(all[i]).backgroundImage;
            if(!bg || bg === 'none') continue;
            var m = bg.match(/url\\(["']?([^"')]+)["']?\\)/);
            if(!m) continue;
            var url = m[1];
            if(!url.includes('fife.usercontent') && !url.includes('usercontent.google.com')) continue;
            if(seen[url]) continue; seen[url] = true;
            urls.push(url.replace(/=w\\d+-h\\d+(-[a-z]+)?/g,'=w0-h0').replace(/=s\\d+(-[a-z]+)?/g,'=s0'));
        }
        return JSON.stringify(urls);
    })()
    """)
    return json.loads(raw)


def delete_selected():
    """Click trash button, confirm move to trash."""
    # Click delete/trash button
    r1 = ff.execute("""
    (function(){
        // Look for trash icon in selection toolbar
        var btns = document.querySelectorAll('[aria-label*="Delete" i], [aria-label*="trash" i], [aria-label*="bin" i], [aria-label*="Move to trash" i]');
        for(var i=0;i<btns.length;i++){
            if(btns[i].getBoundingClientRect().width > 0){ btns[i].click(); return 'clicked trash'; }
        }
        // Fallback: find any button with trash/bin icon
        var all = document.querySelectorAll('div[role="button"], button, [jsaction]');
        for(var j=0;j<all.length;j++){
            var label = (all[j].getAttribute('aria-label')||'').toLowerCase();
            if(label.includes('delete') || label.includes('trash') || label.includes('bin')){
                if(all[j].getBoundingClientRect().width > 0){ all[j].click(); return 'clicked: '+label; }
            }
        }
        return 'not found';
    })()
    """)
    log(f"Delete button: {r1}")
    time.sleep(0.8)

    # Confirm "Move to trash"
    r2 = ff.execute("""
    (function(){
        // Look for confirmation button
        var btns = document.querySelectorAll('div[role="button"], button, span');
        for(var i=0;i<btns.length;i++){
            var t = (btns[i].textContent||'').toLowerCase().trim();
            if((t.includes('move to trash') || t.includes('move to bin') || t === 'delete') && 
               btns[i].getBoundingClientRect().width > 0){
                btns[i].click(); return 'confirmed: '+t;
            }
        }
        return 'confirm not found';
    })()
    """)
    log(f"Confirm: {r2}")
    return "clicked" in str(r1)


# ── Main Loop ───────────────────────────────────────────────
total_downloaded = 0
round_num = 0

while True:
    round_num += 1
    print(f"\n{'=' * 50}")
    print(f"  ROUND {round_num}")
    print(f"{'=' * 50}")

    visible = get_visible_checkbox_count()
    log(f"Visible checkboxes: {visible}")

    if visible == 0:
        log("No photos visible - refreshing page")
        ff.navigate(
            "https://photos.google.com/search/Cg5SZWNlbnRseSBhZGRlZCIIEgYKBHICCgAo+vKW2+gz",
            wait_until="load",
        )
        time.sleep(3)
        continue

    # Select all visible
    selected = select_all_visible()
    time.sleep(0.3)
    sel_text = ff.execute(
        "(function(){var t=document.body?document.body.innerText:'';var m=t.match(/(\\d+)\\s*selected/i);return m?m[0]:'none'})()"
    )
    log(f"Selected: {sel_text}")

    if selected == 0:
        log("Nothing selected - refreshing")
        ff.navigate(
            "https://photos.google.com/search/Cg5SZWNlbnRseSBhZGRlZCIIEgYKBHICCgAo+vKW2+gz",
            wait_until="load",
        )
        time.sleep(3)
        continue

    # Get CDN URLs and download
    urls = get_cdn_urls()
    log(f"CDN URLs: {len(urls)}")

    downloaded = 0
    hashes = set()
    for i, url in enumerate(urls):
        try:
            r = ff.fetch_as_base64(url)
            if r and "dataUrl" in r and r.get("size", 0) > 5000:  # >5KB = real photo
                result = save_photo(r["dataUrl"])
                if result:
                    path, h = result
                    if h not in hashes:
                        hashes.add(h)
                        downloaded += 1
                        total_downloaded += 1
                        if downloaded <= 3 or downloaded % 10 == 0:
                            kb = r["size"] / 1024
                            log(f"  [{downloaded}] {kb:.0f}KB {path}")
        except Exception as e:
            if i < 3:
                log(f"  DL error: {e}")

    log(f"Downloaded: {downloaded} new photos (total: {total_downloaded})")

    # Delete (or dry run)
    if DRY_RUN:
        log(f"DRY RUN - would delete {selected} photos")
        log("Stopping dry run after 1 round. Set DRY_RUN=False to continue.")
        break
    else:
        ok = delete_selected()
        if ok:
            log(f"Deleted {selected} photos")
        time.sleep(2)

    # Check if still have photos (page might auto-refresh after delete)
    remaining = get_visible_checkbox_count()
    if remaining == 0:
        log("Page cleared - refreshing for next batch")
        ff.navigate(
            "https://photos.google.com/search/Cg5SZWNlbnRseSBhZGRlZCIIEgYKBHICCgAo+vKW2+gz",
            wait_until="load",
        )
        time.sleep(3)

    # Safety: stop after 5 rounds in dry run
    if round_num >= 5 and DRY_RUN:
        log("Max dry run rounds reached")
        break

log(f"Done: {total_downloaded} photos in {round_num} rounds")
