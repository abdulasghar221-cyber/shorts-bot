"""Download one episode from a campaign's shared Frame.io page, using the page's own Download button.

The share link comes from the CAMPAIGN_FOOTAGE_URL secret and is never printed.
usage: python scripts/frameio_fetch.py "WF_Max Malicki" out_dir
"""
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def fetch(name: str, out_dir: str) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context(accept_downloads=True, viewport={"width": 1600, "height": 900}).new_page()
        page.goto(os.environ["CAMPAIGN_FOOTAGE_URL"], wait_until="domcontentloaded", timeout=90_000)
        try:
            title = page.get_by_text(name).first
            title.wait_for(timeout=60_000)
            print("Page opened, episode found")
            box = title.bounding_box()
            # the tick box sits at the top left of the episode's card
            page.mouse.click(box["x"] + 3, box["y"] - 157)
            page.get_by_text("1 Asset selected").wait_for(timeout=15_000)
            with page.expect_download(timeout=120_000) as d:
                page.get_by_text("Download", exact=True).last.click()
            dl = d.value
            print("Download started:", dl.suggested_filename)
            path = out / dl.suggested_filename
            t = time.time()
            dl.save_as(path)
            print(f"Saved {path.stat().st_size / 1e9:.2f} GB in {time.time() - t:.0f}s")
            return path
        except Exception:
            page.screenshot(path=str(out / "failed.png"))
            print("Page text:", page.inner_text("body")[:400].replace("\n", " "))
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    fetch(sys.argv[1], sys.argv[2])
