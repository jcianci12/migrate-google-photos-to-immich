# -*- coding: utf-8 -*-
"""
Google Photos -> Immich Pipeline (JS injection edition)
Select all visible -> JS uploads directly to Immich -> delete -> repeat.
No Python downloads, no disk I/O. Everything happens in the browser.
"""

import json, sys, time, os
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\jcian\OneDrive\Desktop\IT\foxdriver").parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore

from foxdriver import Firefox  # type: ignore
from dotenv import load_dotenv

load_dotenv()

IMMICH_URL = (os.getenv("IMMICH_SERVER_URL", "") or "").rstrip("/")
IMMICH_KEY = os.getenv("IMMICH_API_KEY", "") or ""
BATCH_SIZE = 999  # select all visible

last_ts = time.time()


def log(msg):
    global last_ts
    now = time.time()
    d = int((now - last_ts) * 1000)
    last_ts = now
    print(f"  [+{d:>5}ms] {msg}")


# ── Init ────────────────────────────────────────────────────
log(f"Immich: {'OK' if IMMICH_URL else 'SKIPPED'}")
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
    log("Foxdriver not connected")
    sys.exit(1)
log("Foxdriver OK")


# ── Inject JS upload pipeline (runs in page, posts to Immich) ─
def inject_js_pipeline():
    ff.execute(f"""
    (function() {{
        window.__fox_upload = async function() {{
            var urls = [], seen = {{}};
            var all = document.querySelectorAll('*');
            for (var i = 0; i < all.length; i++) {{
                var bg = window.getComputedStyle(all[i]).backgroundImage;
                if (!bg || bg === 'none') continue;
                var m = bg.match(/url\\(["']?([^"')]+)["']?\\)/);
                if (!m) continue;
                var url = m[1];
                if (!url.includes('fife.usercontent') && !url.includes('usercontent.google.com')) continue;
                if (seen[url]) continue; seen[url] = true;
                urls.push(url.replace(/=w\\d+-h\\d+(-[a-z]+)?/g, '=w0-h0').replace(/=s\\d+(-[a-z]+)?/g, '=s0'));
            }}
            var apiUrl = {json.dumps(IMMICH_URL + "/api/assets")};
            var apiKey = {json.dumps(IMMICH_KEY)};
            var results = {{uploaded:0, dupes:0, failed:0, total:urls.length}};
            for (var j = 0; j < urls.length; j++) {{
                try {{
                    var resp = await fetch(urls[j], {{credentials:'include'}});
                    if (!resp.ok) {{ results.failed++; continue; }}
                    var blob = await resp.blob();
                    if (blob.size < 5000) {{ results.failed++; continue; }}
                    var form = new FormData();
                    form.append('assetData', blob, 'photo_' + j + '.jpg');
                    form.append('deviceAssetId', 'fox_' + j + '_' + Date.now());
                    form.append('deviceId', 'foxdriver-pipeline');
                    var ir = await fetch(apiUrl, {{
                        method:'POST', headers:{{'x-api-key':apiKey, 'Accept':'application/json'}}, body:form
                    }});
                    if (ir.status === 201) results.uploaded++;
                    else if (ir.status === 200) results.dupes++;
                    else results.failed++;
                }} catch(e) {{ results.failed++; }}
            }}
            window.__fox_result = JSON.stringify(results);
        }};
        return 'injected';
    }})()
    """)


# ── Navigate ────────────────────────────────────────────────
log("Navigate...")
try:
    ff.navigate("https://photos.google.com/", wait_until="load")
except:
    pass
time.sleep(2)
for i in range(150):
    try:
        s = ff.state()
        url = (s.get("url", "") or "")[:120]
    except:
        time.sleep(2)
        continue
    if i % 30 == 0:
        log(f"URL: {url}")
    if "photos.google.com" in url and "/about/" not in url:
        try:
            if (
                ff.execute("document.querySelectorAll('a[href*=\"/photo/AF\"]').length")
                > 0
            ):
                log("Signed in!")
                break
        except:
            pass
    if "/photos/about/" in url and i % 5 == 0:
        try:
            ff.execute(
                """(function(){var a=document.querySelectorAll('a,button');for(var i=0;i<a.length;i++){var t=(a[i].textContent||'').toLowerCase();if(/visit google photos|sign in/.test(t)){a[i].click();return}}})()"""
            )
        except:
            pass
    time.sleep(2)
else:
    log("Sign-in timeout")
    sys.exit(1)

# ── Recently Added ──────────────────────────────────────────
log("Opening Recently Added...")
for label in ["Recently added", "Photos"]:
    r = ff.execute(f"""(function(){{
        var a=document.querySelectorAll('a,div,span');
        for(var i=0;i<a.length;i++)if((a[i].textContent||'').trim()==={json.dumps(label)}){{a[i].click();return'ok'}}
        return'no'}})()""")
    if r == "ok":
        log(f"Clicked '{label}'")
        break
time.sleep(8)  # let page render photos

# Inject the JS upload function (with retry)
for attempt in range(5):
    try:
        inject_js_pipeline()
        log("JS pipeline injected")
        break
    except Exception as e:
        log(f"Injection retry {attempt + 1}: {e}")
        time.sleep(2)


# ── Helpers ─────────────────────────────────────────────────
def select_visible(limit=BATCH_SIZE):
    return ff.execute(f"""
    (function(){{
        var cbs = document.querySelectorAll('.ckGgle[role="checkbox"]');
        var n = 0;
        for(var i=0;i<cbs.length && n<{limit};i++){{
            var r = cbs[i].getBoundingClientRect();
            if(r.width > 0 && r.height > 0 && r.top > 0 && r.top < window.innerHeight){{
                cbs[i].click(); n++;
            }}
        }}
        return n;
    }})()
    """)


def js_upload_and_wait(timeout=120):
    """Fire the JS upload, poll for results. Returns dict or None."""
    ff.execute("window.__fox_result = 'running'; window.__fox_upload();")
    dl = time.time() + timeout
    while time.time() < dl:
        time.sleep(2)
        try:
            r = ff.execute("window.__fox_result || 'running'")
            if r not in ("running", "null"):
                return json.loads(r)
        except:
            pass
    return None


def delete_selected():
    """Click Move to trash, then confirm, verify via snackbar."""
    ff.execute(
        """(function(){var el=document.querySelector('[aria-label="Move to trash"]');if(el&&el.getBoundingClientRect().width>0){el.click();return'ok'}return'no'})()"""
    )
    for _ in range(15):
        time.sleep(0.3)
        if ff.execute(
            "(function(){return(document.body?document.body.innerText:'').includes('moved to trash')})()"
        ):
            return True
        ff.execute(
            """(function(){var b=document.querySelectorAll('button');for(var i=0;i<b.length;i++){if((b[i].textContent||'').trim()==='Move to trash'&&b[i].getBoundingClientRect().width>0){b[i].click();return'ok'}}return'no'})()"""
        )
    return ff.execute(
        "(function(){return(document.body?document.body.innerText:'').includes('moved to trash')})()"
    )


# ── Main Loop ───────────────────────────────────────────────
total_up = 0
total_del = 0
round_num = 0
empty = 0

print(f"\n{'=' * 40}  PIPELINE LIVE (JS upload) | Batch: ALL  {'=' * 40}")

while True:
    round_num += 1
    print(f"\n--- Round {round_num} ---")

    # 1. Select all visible
    clicked = select_visible(BATCH_SIZE)
    time.sleep(0.5)
    sel = ff.execute(
        "(function(){var t=document.body?document.body.innerText:'';var m=t.match(/(\\d+)\\s*selected/i);return m?parseInt(m[1]):0})()"
    )
    log(f"Select: {clicked} clicked, {sel} confirmed")

    if sel == 0:
        empty += 1
        if empty >= 5:
            log(f"Empty {empty}x — refreshing page")
            ff.navigate("https://photos.google.com/", wait_until="load")
            time.sleep(3)
            for label in ["Recently added", "Photos"]:
                r = ff.execute(f"""(function(){{
                    var a=document.querySelectorAll('a,div,span');
                    for(var i=0;i<a.length;i++)if((a[i].textContent||'').trim()==={json.dumps(label)}){{a[i].click();return'ok'}}
                    return'no'}})()""")
                if r == "ok":
                    break
            time.sleep(3)
            inject_js_pipeline()
            empty = 0
        else:
            log(f"Empty ({empty}) — retrying")
            time.sleep(1)
        continue
    empty = 0

    # 2. Upload via JS (in-page, directly to Immich)
    log(f"Uploading {sel} photos via JS...")
    result = js_upload_and_wait(timeout=120)
    if result:
        total_up += result.get("uploaded", 0)
        log(
            f"Upload: {result['uploaded']} new + {result['dupes']} dupes + {result['failed']} failed (total: {total_up})"
        )
    else:
        log("Upload timeout")

    # 3. Delete
    if delete_selected():
        total_del += sel
        log(f"Deleted: {sel} (total: {total_del})")
        time.sleep(1)
    else:
        log("Delete FAILED")
        break

    log(f"Summary: {total_up} up | {total_del} del")
