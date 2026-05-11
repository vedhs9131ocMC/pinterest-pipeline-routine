"""
render.py — Render a Pinterest pin from template + product data.

Template uses Jinja2 syntax. Playwright screenshots the rendered HTML to PNG.
"""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import sync_playwright

PIN_WIDTH = 1000
PIN_HEIGHT = 1500
DEVICE_SCALE = 2


def _image_to_data_uri(path: Path) -> str:
    mime = "image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
    b64 = base64.b64encode(path.read_bytes()).decode()
    return f"data:{mime};base64,{b64}"


def render_pin(
    template_dir: Path,
    context: dict[str, Any],
    output_path: Path,
    product_image_path: Path | None = None,
) -> Path:
    """Render template.html from template_dir with context → PNG at output_path.

    context keys typically include:
        headline, subheadline, price, rating, review_count, brand,
        selling_points (list of str), badge_text, cta_text
    product_image_path: local file path; embedded as data URI so render works
        without network.
    """
    template_dir = Path(template_dir)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    env = Environment(
        loader=FileSystemLoader(str(template_dir)),
        autoescape=select_autoescape(["html"]),
    )
    template = env.get_template("template.html")

    render_context = dict(context)
    if product_image_path is not None:
        render_context["product_image_src"] = _image_to_data_uri(Path(product_image_path))

    html = template.render(**render_context)

    rendered_html_path = output_path.with_suffix(".html")
    rendered_html_path.write_text(html, encoding="utf-8")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            ctx = browser.new_context(
                viewport={"width": PIN_WIDTH, "height": PIN_HEIGHT},
                device_scale_factor=DEVICE_SCALE,
            )
            page = ctx.new_page()
            # wait_until=load: wait for the main document + same-document resources,
            # but NOT for every cross-origin network request to settle. Avoids hangs
            # when Google Fonts CDN is slow / partially blocked / DNS resolving slow.
            # The fallback timeout of 15s caps catastrophic stalls.
            page.goto(f"file:///{rendered_html_path.as_posix()}", wait_until="load", timeout=15000)
            # Brief settle for any fonts that DID load + final paint.
            page.wait_for_timeout(800)
            page.screenshot(
                path=str(output_path),
                clip={"x": 0, "y": 0, "width": PIN_WIDTH, "height": PIN_HEIGHT},
            )
        finally:
            browser.close()

    return output_path
