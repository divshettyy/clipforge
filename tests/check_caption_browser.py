"""Exercise both Studio outcomes in Chromium with local synthetic media metadata."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.subtitles import caption_review  # noqa: E402


def main():
    clip = {"slug": "sample", "start": 0, "end": 2, "title": "Practice"}
    job = {"id": "demo-igl-ep8", "status": "ready", "title": "Practice"}
    with TemporaryDirectory() as tmp, sync_playwright() as p:
        transcript = Path(tmp) / "transcript.json"
        transcript.write_text(json.dumps({"segments": [{"words": [
            {"s": 0, "e": 1, "w": "Ready."}, {"s": 1.99, "e": 2, "w": "Go."}
        ]}]}))
        browser = p.chromium.launch(executable_path=sys.argv[1] if len(sys.argv) > 1 else None)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def fixture(route):
            path = urlsplit(route.request.url).path
            if path == "/":
                return route.fulfill(path=ROOT / "static/index.html", content_type="text/html; charset=utf-8")
            if path.endswith("/caption-review"):
                return route.fulfill(json=caption_review(tmp, clip))
            if path.endswith("/demo-igl-ep8"):
                return route.fulfill(json={"job": job, "clips": [clip]})
            return route.fulfill(json=[] if path == "/api/jobs" else {})

        page.route("**/*", fixture)
        page.goto("http://localhost/")
        page.locator("summary").filter(has_text="Studio").first.click(timeout=5000)
        button = page.get_by_role("button", name="Check SRT readability")
        button.click(timeout=5000)
        expect(page.get_by_text("1 of 2 cues need review")).to_be_visible()
        expect(page.get_by_text("#2 · 00:00:01,990", exact=False)).to_be_visible()
        transcript.write_text('{"segments":[]}')
        button.click()
        expect(page.get_by_text("No words in this clip.", exact=False)).to_be_visible()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
