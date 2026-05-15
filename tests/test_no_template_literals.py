"""
Prevention lint: assert NO hardcoded visible-text literals in motion templates.

This is the durable guard against the 2026-05-13 + 2026-05-15 regression class
documented in feedback_audit_template_hardcoded_before_widening_pool.md.

A motion template's HTML body MUST contain only:
- Tag structure + CSS class names + attribute values
- Jinja variables: {{ var }} or {% block %}
- Decoration symbols: ★ ♥ · → ↘ ↗ ⚡ ♻ ✓ ✦ ✨ etc.
- Punctuation: . , : ; ! ? ( ) [ ] " ' — – -
- Whitespace

Any capital-led English word (>=3 letters) appearing as visible text node OR
inside common content-attributes (alt, title, aria-label) is a bug — it should
be a Jinja variable populated by lib/copy_gen.generate_copy().

Exempt content:
- <script>...</script>, <style>...</style> bodies
- href / src / class / id / data-* / style attribute values
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = ROOT / "templates" / "motion"

# Templates that are pure structure today and don't go through copy_gen.
# m11 already uses Jinja vars exclusively (validated by inspection 2026-05-15).
ALL_MOTION_TEMPLATES = sorted(
    [d.name for d in TEMPLATES_DIR.iterdir() if d.is_dir()]
)


def _strip_script_and_style(html: str) -> str:
    """Remove <script>...</script> and <style>...</style> bodies (keep <body>)."""
    html = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
    html = re.sub(r"<style\b[^>]*>.*?</style>", "", html, flags=re.DOTALL | re.IGNORECASE)
    return html


def _strip_jinja(text: str) -> str:
    """Remove all {{ ... }} expressions, {% ... %} blocks, HTML entities, comments."""
    text = re.sub(r"\{\{.*?\}\}", " ", text, flags=re.DOTALL)
    text = re.sub(r"\{%.*?%\}", " ", text, flags=re.DOTALL)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)
    # HTML entities like &ldquo; &rdquo; &amp; — punctuation/decoration, not text
    text = re.sub(r"&[a-zA-Z0-9#]+;", " ", text)
    return text


_TEXT_NODE_RE = re.compile(r">([^<]+)<")
_ATTR_TEXT_RE = re.compile(
    r"""\b(alt|title|aria-label|placeholder)\s*=\s*["']([^"']*)["']""",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[A-Za-z]{3,}")

# Words allowed in template literals — these are role labels / single-letter
# anchors that don't carry product-editorial meaning. Keep this set TINY.
# Note: do NOT add product-noun-ish words here — they belong in copy_gen.
ALLOWED_LITERALS: set[str] = {
    # ratio/legal/format particles
    "by", "to", "from", "and", "or", "the", "of", "in", "on", "at", "for",
    # universal unit-noun for review count — every Amazon product has reviews
    "reviews",
    # SVG/HTML primitives kept on rare visible nodes
    "true", "false",
}


def _flag_literals_in_text(text: str) -> list[str]:
    """Return list of disallowed English words found in the supplied text snippet."""
    cleaned = _strip_jinja(text)
    flagged = []
    for m in _WORD_RE.finditer(cleaned):
        word = m.group(0)
        if word.lower() in ALLOWED_LITERALS:
            continue
        flagged.append(word)
    return flagged


def _scan_template(template_path: Path) -> list[str]:
    """Return list of disallowed literal occurrences in a single template HTML."""
    html_raw = template_path.read_text(encoding="utf-8")
    html = _strip_script_and_style(html_raw)

    findings: list[str] = []

    # 1. Text nodes between tags
    for tn in _TEXT_NODE_RE.finditer(html):
        snippet = tn.group(1)
        flagged = _flag_literals_in_text(snippet)
        if flagged:
            findings.append(f"  text-node: {' '.join(flagged)!r}  in  {snippet.strip()[:80]!r}")

    # 2. Content-bearing attribute values (alt / title / aria-label / placeholder)
    for am in _ATTR_TEXT_RE.finditer(html):
        attr, value = am.group(1), am.group(2)
        flagged = _flag_literals_in_text(value)
        if flagged:
            findings.append(f"  {attr}-attr: {' '.join(flagged)!r}  in  {value.strip()[:80]!r}")

    return findings


def test_no_literal_text_in_motion_templates():
    """The structural guarantee: every visible string in a motion template is a Jinja var.

    If this fails, the offending template has hardcoded literal text that will
    bleed across products. Convert the literal to a {{ var }} and add the var
    to lib/copy_gen.generate_copy() output (with a variant pool entry per voice).
    """
    all_findings: dict[str, list[str]] = {}
    for tmpl_name in ALL_MOTION_TEMPLATES:
        tmpl_path = TEMPLATES_DIR / tmpl_name / "index.html"
        if not tmpl_path.exists():
            continue
        findings = _scan_template(tmpl_path)
        if findings:
            all_findings[tmpl_name] = findings

    if all_findings:
        lines = ["\nLiteral text detected in motion templates — convert to {{ jinja_var }}:\n"]
        for tmpl, hits in all_findings.items():
            lines.append(f"[{tmpl}]")
            lines.extend(hits[:10])  # cap to 10 per template
            if len(hits) > 10:
                lines.append(f"  ...and {len(hits) - 10} more")
            lines.append("")
        assert False, "\n".join(lines)


if __name__ == "__main__":
    import sys
    try:
        test_no_literal_text_in_motion_templates()
        print(f"[OK] {len(ALL_MOTION_TEMPLATES)} motion templates — no literal text found.")
    except AssertionError as e:
        print("[FAIL]", e)
        sys.exit(1)
