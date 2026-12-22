"""Campaign footage shared on a Frame.io page (episodes too big for Drive).

The campaign's share page has a Download button and no fixed file links, so GitHub opens the page in
a headless browser and presses that button. The share link is for campaign members, so it lives in a
GitHub secret (named in config as `link_env`) and is never printed.
"""
import os
import time
from pathlib import Path


def fetch(link_env: str, name: str, out_dir) -> Path:
    """Download the shared file whose title contains `name` (once per run)."""
    from playwright.sync_api import sync_playwright

    link = os.environ.get(link_env, "").strip()
    if not link:
        raise RuntimeError(f"secret {link_env} is missing")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for p in out.glob(f"*{name}*"):
        if p.stat().st_size > 1000 and p.suffix != ".part":
            return p
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")  # already on GitHub's machines, nothing to install
        try:
            page = browser.new_context(accept_downloads=True, viewport={"width": 1600, "height": 900}).new_page()
            page.goto(link, wait_until="domcontentloaded", timeout=90_000)
            title = page.get_by_text(name).first
            title.wait_for(timeout=60_000)
            box = title.bounding_box()
            page.mouse.click(box["x"] + 60, box["y"] - 90)  # the thumbnail opens the file
            page.get_by_text("Leave your comment").first.wait_for(timeout=30_000)
            with page.expect_download(timeout=90_000) as d:
                page.get_by_role("button", name="Download").first.click()
                page.wait_for_timeout(3000)
                menu = page.get_by_role("menuitem")
                if menu.count():  # some files are offered in several qualities
                    names = menu.all_inner_texts()
                    print("Qualities offered:", [n.strip().replace("\n", " ") for n in names])
                    menu.nth(next((i for i, n in enumerate(names) if "1080" in n), 0)).click()
            got = d.value.suggested_filename
            if name not in got:
                raise RuntimeError(f"asked for {name}, the page offered {got}")
            t, part = time.time(), out / (got + ".part")
            d.value.save_as(part)
            path = part.rename(out / got)
            print(f"Downloaded {got}, {path.stat().st_size / 1e9:.2f} GB in {time.time() - t:.0f}s")
            return path
        finally:
            browser.close()
