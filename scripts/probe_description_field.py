"""Targeted probe v2: find the Description editor element type.

Approach: dump full HTML of the form area (300-1300px right pane), grep for
description-related anchors.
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


def main() -> int:
    with PinterestBrowserPoster(state_path=str(SESSION_PATH), headless=True) as poster:
        page = poster.page
        page.goto("https://www.pinterest.com/pin-creation-tool/", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)

        # Upload image
        page.locator('input[type="file"]').first.set_input_files(str(IMAGE_PATH))
        page.wait_for_timeout(6000)

        # Step 1: find ALL elements whose textContent or aria-label or placeholder
        # includes 'describe' or 'description' (case-insensitive), and dump their attrs + parent chain.
        print("=== STAGE A: all elements matching 'describ' ===", flush=True)
        snap = page.evaluate("""
          () => {
            const out = [];
            document.querySelectorAll('*').forEach(el => {
              const tag = el.tagName;
              if (['SCRIPT','STYLE','META','LINK','HEAD','HTML','BODY'].includes(tag)) return;
              const aria = el.getAttribute('aria-label') || '';
              const placeholder = el.getAttribute('placeholder') || el.getAttribute('aria-placeholder') || '';
              const dataTestId = el.getAttribute('data-test-id') || '';
              const text = (el.textContent || '').trim().slice(0, 100);
              const matches = (
                aria.toLowerCase().includes('describ') ||
                placeholder.toLowerCase().includes('describ') ||
                dataTestId.toLowerCase().includes('describ') ||
                (text.length < 50 && text.toLowerCase().includes('description'))
              );
              if (matches) {
                const r = el.getBoundingClientRect();
                out.push({
                  tag,
                  aria_label: aria || null,
                  placeholder: placeholder || null,
                  data_test_id: dataTestId || null,
                  contenteditable: el.getAttribute('contenteditable'),
                  role: el.getAttribute('role'),
                  id: el.id || null,
                  classes: (typeof el.className === 'string') ? el.className.slice(0, 200) : null,
                  text: text.slice(0, 60),
                  x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
                  visible: r.width > 0 && r.height > 0,
                  parent_tag: el.parentElement?.tagName,
                  parent_test_id: el.parentElement?.getAttribute?.('data-test-id'),
                });
              }
            });
            return out;
          }
        """)
        print(json.dumps(snap, indent=2), flush=True)
        page.screenshot(path="data/debug/probe_v3_stageA.png", full_page=True)

        # Step 2: click in the right pane area below the title input, where description should be
        # Title is at y=770, description label was at y=890, field probably y=900-1000
        print("\n=== STAGE B: click at right-pane (800, 950), then dump same query ===", flush=True)
        page.mouse.click(800, 950)
        page.wait_for_timeout(1000)

        snap_b = page.evaluate("""
          () => {
            const out = [];
            // Now look for contenteditables, textareas, inputs near y=900-1100
            document.querySelectorAll('input, textarea, [contenteditable], [role="textbox"]').forEach(el => {
              const r = el.getBoundingClientRect();
              out.push({
                tag: el.tagName,
                type: el.type || null,
                aria_label: el.getAttribute('aria-label') || null,
                placeholder: el.getAttribute('placeholder') || el.getAttribute('aria-placeholder') || null,
                data_test_id: el.getAttribute('data-test-id') || null,
                contenteditable: el.getAttribute('contenteditable'),
                role: el.getAttribute('role'),
                id: el.id || null,
                visible: r.width > 0 && r.height > 0,
                x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
                is_active: document.activeElement === el,
              });
            });
            return out;
          }
        """)
        print(json.dumps(snap_b, indent=2), flush=True)
        page.screenshot(path="data/debug/probe_v3_stageB.png", full_page=True)

        # Step 3: type something now
        print("\n=== STAGE C: type 'TEST_PROBE_XYZ', see what gets text ===", flush=True)
        page.keyboard.type("TEST_PROBE_XYZ", delay=30)
        page.wait_for_timeout(800)

        found_text = page.evaluate("""
          () => {
            const out = [];
            const probe = (el) => {
              const v = el.value !== undefined ? el.value : (el.innerText || el.textContent || '');
              if (v && v.includes('TEST_PROBE_XYZ')) {
                const r = el.getBoundingClientRect();
                out.push({
                  tag: el.tagName,
                  aria_label: el.getAttribute('aria-label') || null,
                  placeholder: el.getAttribute('placeholder') || el.getAttribute('aria-placeholder') || null,
                  data_test_id: el.getAttribute('data-test-id') || null,
                  contenteditable: el.getAttribute('contenteditable'),
                  role: el.getAttribute('role'),
                  id: el.id || null,
                  x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
                  value: v.slice(0, 100),
                });
              }
            };
            document.querySelectorAll('input, textarea, [contenteditable], [role="textbox"]').forEach(probe);
            return out;
          }
        """)
        print(json.dumps(found_text, indent=2), flush=True)
        page.screenshot(path="data/debug/probe_v3_stageC.png", full_page=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())
