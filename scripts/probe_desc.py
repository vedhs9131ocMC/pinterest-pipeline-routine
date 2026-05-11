"""Deeper probe — what's actually below the Description label?"""
from __future__ import annotations
import json, sys
from pathlib import Path

ROOT = Path("/root/repos/pinterest-pipeline-routine")
sys.path.insert(0, str(ROOT))
from lib.pinterest_browser_poster import PinterestBrowserPoster

SESSION_PATH = ROOT / "data" / "pinterest_session.json"
IMAGE_PATH = ROOT / "assets" / "pin_hydrojug-traveler-32-oz-water-bottle-with-handle-flip-straw.png"

DEEP_JS = """
() => {
  // 1) Find the Description label
  let descLabel = null;
  document.querySelectorAll('label, div, span, h1, h2, h3, h4').forEach(el => {
    const t = (el.textContent || '').trim();
    if (t === 'Description' && !descLabel) {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) descLabel = el;
    }
  });
  if (!descLabel) return {error: 'no Description label found'};

  const lr = descLabel.getBoundingClientRect();

  // 2) Walk siblings/descendants of the label's container looking for editor candidates
  let container = descLabel.parentElement;
  let depth = 0;
  while (container && depth < 6) {
    const r = container.getBoundingClientRect();
    if (r.height > 60) break;
    container = container.parentElement;
    depth++;
  }

  // 3) Enumerate ALL descendants under that container — every tag, attrs
  const descendants = [];
  if (container) {
    container.querySelectorAll('*').forEach(el => {
      const r = el.getBoundingClientRect();
      const attrs = {};
      for (const a of el.attributes) attrs[a.name] = a.value;
      descendants.push({
        tag: el.tagName,
        text: (el.textContent || '').trim().slice(0, 60),
        x: Math.round(r.x), y: Math.round(r.y),
        w: Math.round(r.width), h: Math.round(r.height),
        attrs: attrs,
      });
    });
  }

  // 4) Hit-test at coordinates just below the label
  const probeY = lr.y + lr.height + 30;
  const probeX = lr.x + 50;
  const hit = document.elementFromPoint(probeX, probeY);
  const hitInfo = hit ? {
    tag: hit.tagName,
    id: hit.id,
    cls: hit.className,
    attrs: Array.from(hit.attributes).reduce((a, x) => (a[x.name] = x.value, a), {}),
    contenteditable: hit.getAttribute('contenteditable'),
    rect: (() => { const r = hit.getBoundingClientRect(); return {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)}; })(),
  } : null;

  // 5) Iframes anywhere on the page
  const iframes = Array.from(document.querySelectorAll('iframe')).map(f => {
    const r = f.getBoundingClientRect();
    return {src: f.src, name: f.name, x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)};
  });

  // 6) Shadow roots
  const shadowHosts = [];
  document.querySelectorAll('*').forEach(el => {
    if (el.shadowRoot) {
      const r = el.getBoundingClientRect();
      shadowHosts.push({tag: el.tagName, id: el.id, cls: el.className.toString().slice(0,80), x: Math.round(r.x), y: Math.round(r.y)});
    }
  });

  return {
    descLabel: {x: Math.round(lr.x), y: Math.round(lr.y)},
    container_descendants: descendants,
    hit_test: {probeX, probeY, hit: hitInfo},
    iframes: iframes,
    shadowHosts: shadowHosts,
  };
}
"""

with PinterestBrowserPoster(state_path=str(SESSION_PATH), headless=True) as poster:
    page = poster.page
    page.goto("https://www.pinterest.com/pin-creation-tool/", wait_until="domcontentloaded")
    page.wait_for_timeout(3000)
    page.locator('input[type="file"]').first.set_input_files(str(IMAGE_PATH))
    page.wait_for_timeout(5000)

    # Scroll the right panel to make sure description is rendered
    page.evaluate("window.scrollTo(0, 400)")
    page.wait_for_timeout(800)

    # Click title to settle focus elsewhere
    try:
        page.locator('#storyboard-selector-title').first.click()
        page.wait_for_timeout(500)
        # Click somewhere neutral
        page.mouse.click(50, 50)
        page.wait_for_timeout(500)
    except Exception as e:
        print(f"[warn] title focus: {e}")

    out = page.evaluate(DEEP_JS)
    print(json.dumps(out, indent=2, default=str))

    page.screenshot(path="data/debug/probe_desc_area.png", full_page=True)
