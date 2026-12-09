"""Mobile LAN download repro: what the phone actually sees and can tap.

Run against the running server on the LAN address with a touch-enabled
Android-sized context. Emits a JSON report plus screenshots.
"""
import json
import os
import socket
import time

from playwright.sync_api import sync_playwright


def _lan_ip() -> str:
    """Current Wi-Fi address — LAN IPs change after a router/reconnect."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


BASE = os.environ.get(
    "MOVIELOAD_BASE_URL", f"http://{_lan_ip()}:8000/?v=mobile-check"
)
OUT = os.path.join(os.environ.get("TEMP", "."), "opencode")
os.makedirs(OUT, exist_ok=True)

JOB = {
    "id": "dev-mobile-repro",
    "title": "The East Palace S01 (Complete) | KDRAMA",
    "genre": "KDRAMA",
    "is_series": True,
    "destination": "downloads",
    "status": "prepared",
    "archive": "The East Palace.zip",
    "archive_url": "/api/device/zip?tickets=t1,t2&name=The+East+Palace",
    "episodes": [
        {
            "id": "dev-mobile-repro-0",
            "episode_num": 1,
            "label": "Episode 1",
            "status": "prepared",
            "filename": "The East Palace - S01E01.mkv",
            "href": "https://example.invalid/ep1",
            "stream_url": "/api/device/stream/ticket1",
            "bytes": 0,
            "total_bytes": 100_000_000,
        },
        {
            "id": "dev-mobile-repro-1",
            "episode_num": 2,
            "label": "Episode 2",
            "status": "prepared",
            "filename": "The East Palace - S01E02.mkv",
            "href": "https://example.invalid/ep2",
            "stream_url": "/api/device/stream/ticket2",
            "bytes": 0,
            "total_bytes": 91_000_000,
        },
    ],
    "createdAt": int(time.time() * 1000),
}

PROBE = """() => {
  const q = (s) => document.querySelector(s);
  const box = (el) => { if (!el) return null; const r = el.getBoundingClientRect(); return {x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)}; };
  const text = (el) => (el ? (el.textContent || '').replace(/\\s+/g,' ').trim().slice(0,220) : null);
  const saveButtons = [...document.querySelectorAll('button')].filter(b => /save this file|save all|save next/i.test(b.textContent || ''));
  return {
    vw: document.documentElement.clientWidth,
    scrollY: Math.round(window.scrollY),
    header: box(q('#root > div > header')),
    headerText: text(q('#root > div > header')),
    saveButtons: saveButtons.map(b => ({ text: text(b), box: box(b), visible: (() => { const r=b.getBoundingClientRect(); return r.top >= 0 && r.bottom <= window.innerHeight; })() })),
    h1: [...document.querySelectorAll('h1')].map(h => text(h)),
    bodyText: text(q('main')) ? text(q('main')).slice(0, 500) : null,
    jobsRaw: (() => { try { return JSON.parse(localStorage.getItem('movieload.device.jobs.v1') || '[]').map(j => ({status:j.status, dest:j.destination, eps:j.episodes.map(e=>e.status), archive:j.archive||null, archive_url:j.archive_url||null})); } catch(e) { return String(e); } })(),
  };
}
"""


def main():
    report = {}
    errors = []
    downloads_seen = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            viewport={"width": 390, "height": 844},
            device_scale_factor=2,
            is_mobile=True,
            has_touch=True,
            user_agent=(
                "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
            ),
            accept_downloads=True,
        )
        page = ctx.new_page()
        page.set_default_timeout(90000)
        page.set_default_navigation_timeout(150000)
        page.on("console", lambda m: errors.append(f"{m.type}: {m.text[:180]}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {str(e)[:180]}"))
        page.on("download", lambda d: downloads_seen.append(d.suggested_filename))

        page.route("**/api/device/stream/**", lambda route: route.fulfill(
            status=200,
            headers={
                "Content-Disposition": 'attachment; filename="The East Palace - S01E01.mkv"',
                "Content-Type": "video/x-matroska",
            },
            body=b"\x1a\x45\xdf\xa3" + b"X" * 4096,
        ))
        page.route("**/api/device/zip**", lambda route: route.fulfill(
            status=200,
            headers={
                "Content-Disposition": 'attachment; filename="The East Palace.zip"',
                "Content-Type": "application/zip",
            },
            body=b"PK\x05\x06" + b"\x00" * 18,
        ))

        page.goto(BASE, wait_until="domcontentloaded")
        page.wait_for_timeout(4000)
        page.evaluate("""job => localStorage.setItem('movieload.device.jobs.v1', JSON.stringify([job]))""", JOB)
        page.reload(wait_until="commit")
        page.wait_for_timeout(5000)

        # Downloads tab
        page.locator("button").filter(has_text="Downloads").last.click()
        page.wait_for_timeout(2500)
        report["downloads"] = page.evaluate(PROBE)
        page.screenshot(path=os.path.join(OUT, "mobile-downloads-before.png"), full_page=False)

        # Try the one visible save action
        try:
            save = page.locator("button").filter(has_text="Save all").first
            report["save_button_count"] = save.count()
            if save.count() > 0:
                report["save_html"] = save.evaluate("el => el.outerHTML.slice(0, 260)")
                save.click()
                page.wait_for_timeout(3000)
                status = page.evaluate(
                    "() => JSON.parse(localStorage.getItem('movieload.device.jobs.v1'))[0].status"
                )
                report["download_event"] = (
                    {"suggested_filename": downloads_seen[-1]} if downloads_seen
                    else f"no download event; url={page.url}; status={status}"
                )
            else:
                report["download_event"] = "no save button found"
        except Exception as exc:
            report["download_event"] = f"ERROR: {str(exc)[:220]}"
        page.wait_for_timeout(1200)
        report["after_save"] = page.evaluate(PROBE)

        # Explore: header height + sticky search
        page.locator("button").filter(has_text="Explore").last.click()
        page.wait_for_timeout(3000)
        before = page.evaluate("""() => {
          const el = document.querySelector('#catalog-search-input');
          if (!el) return null;
          const r = el.getBoundingClientRect();
          let p = el, chain = [];
          for (let i=0;i<5 && p;i++,p=p.parentElement) chain.push({tag:p.tagName, cls:(p.className||'').toString().slice(0,90), pos:getComputedStyle(p).position, top:getComputedStyle(p).top});
          return {top:Math.round(r.top), chain};
        }""")
        page.evaluate("() => window.scrollTo(0, 900)")
        page.wait_for_timeout(1200)
        after = page.evaluate("""() => {
          const el = document.querySelector('#catalog-search-input');
          if (!el) return null;
          const r = el.getBoundingClientRect();
          return {top:Math.round(r.top), scrollY:Math.round(window.scrollY)};
        }""")
        report["search_sticky"] = {"before": before, "after": after}
        report["header"] = page.evaluate("""() => {
          const h = document.querySelector('#root > div > header');
          if (!h) return null;
          const r = h.getBoundingClientRect();
          return {height:Math.round(r.height), text:(h.textContent||'').replace(/\\s+/g,' ').trim().slice(0,80)};
        }""")
        page.screenshot(path=os.path.join(OUT, "mobile-explore-before.png"), full_page=False)

        report["console_errors"] = errors[:12]
        browser.close()
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
