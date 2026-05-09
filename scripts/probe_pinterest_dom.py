"""Probe Pinterest pin builder DOM after image upload to discover real selectors.

Logs every input/textarea/contenteditable on the page with placeholder, aria-label,
data-test-id, and parent context. Run on VPS where Pinterest session is authenticated.
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.pinterest_browser_poster import PinterestBrowserPoster

SESSION_PATH = ROOT / "data" / "pinterest_session.json"
IMAGE_PATH = ROOT / "assets" / "pin_hydrojug-traveler-32-oz-water-bottle-with-handle-flip-straw.png"

PROBE_JS = """
() => {
  const out = [];
  const sel = 'input, textarea, [contenteditable="true"]';
  document.querySelectorAll(sel).forEach((el, i) => {
    const r = el.getBoundingClientRect();
    out.push({
      idx: i,
      tag: el.tagName,
      type: el.type || null,
      placeholder: el.placeholder || el.getAttribute('aria-placeholder') || null,
      aria_label: el.getAttribute('aria-label') || null,
      data_test_id: el.getAttribute('data-test-id') || null,
      id: el.id || null,
      name: el.name || null,
      role: el.getAttribute('role') || null,
      contenteditable: el.getAttribute('contenteditable') || null,
      parent_test_id: el.closest('[data-test-id]')?.getAttribute('data-test-id') || null,
      visible: r.width > 0 && r.height > 0,
      x: Math.round(r.x), y: Math.round(r.y),
      w: Math.round(r.width), h: Math.round(r.height),
    });
  });
  return out;
}
"""


def main() -> int:
    with PinterestBrowserPoster(state_path=str(SESSION_PATH), headless=True) as poster:
        page = poster.page
        page.goto("https://www.pinterest.com/pin-creation-tool/", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)

        # Upload image
        try:
            page.locator('input[type="file"]').first.set_input_files(str(IMAGE_PATH))
        except Exception as e:
            print(f"[ERR] upload: {e}", flush=True)
            return 1
        page.wait_for_timeout(5000)

        # Probe BEFORE any title fill
        print("=== STAGE 1: post-upload, no fill ===", flush=True)
        snap = page.evaluate(PROBE_JS)
        print(json.dumps(snap, indent=2), flush=True)

        # Save full-page screenshot for visual reference
        page.screenshot(path="data/debug/probe_stage1_post_upload.png", full_page=True)
        print("\n[saved] data/debug/probe_stage1_post_upload.png", flush=True)

        # Probe DOM for "title" or "tell everyone" or "description" text
        print("\n=== STAGE 2: text content matching ===", flush=True)
        text_probe = page.evaluate("""
          () => {
            const hay = ['title', 'tell everyone', 'description', 'detailed', "what's your pin"];
            const out = [];
            document.querySelectorAll('label, span, div, h1, h2, h3, h4').forEach(el => {
              const t = (el.textContent || '').toLowerCase().trim();
              if (t.length === 0 || t.length > 80) return;
              if (hay.some(h => t.includes(h))) {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0) {
                  out.push({tag: el.tagName, text: el.textContent.trim().slice(0,80), x: Math.round(r.x), y: Math.round(r.y)});
                }
              }
            });
            return out.slice(0, 30);
          }
        """)
        print(json.dumps(text_probe, indent=2), flush=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())
