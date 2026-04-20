from playwright.sync_api import sync_playwright
from pathlib import Path

HERE = Path(__file__).parent
html_path = HERE / "pin.html"
out_path = HERE / "pin_output.png"

with sync_playwright() as p:
    browser = p.chromium.launch()
    context = browser.new_context(viewport={"width": 1000, "height": 1500}, device_scale_factor=2)
    page = context.new_page()
    page.goto(f"file:///{html_path.as_posix()}")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(500)
    page.screenshot(path=str(out_path), clip={"x": 0, "y": 0, "width": 1000, "height": 1500})
    browser.close()

print(f"Rendered to {out_path}")
