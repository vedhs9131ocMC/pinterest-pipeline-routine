"""
manifest.py — Write per-pin metadata JSON alongside each rendered PNG.

Serves as foundation for future scoring/feedback loop (v3).
Schema v1 — log everything now, analyze later.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


def build_manifest(
    pin_id: str,
    product: dict[str, Any],
    pin_attributes: dict[str, Any],
    posting: dict[str, Any],
) -> dict[str, Any]:
    """Assemble manifest dict. Pinterest fields populated later after post."""
    return {
        "schema_version": SCHEMA_VERSION,
        "pin_id": pin_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "product": product,
        "pin_attributes": pin_attributes,
        "posting": posting,
        "pinterest": {
            "pin_id_after_post": None,
            "pin_url": None,
            "posted_at": None,
        },
        "performance": {
            "saves": None,
            "clicks": None,
            "impressions": None,
            "last_polled": None,
            "score": None,
        },
    }


def write_manifest(manifest: dict[str, Any], output_path: Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return output_path


def load_manifest(path: Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def update_after_post(manifest_path: Path, pinterest_pin_id: str, pinterest_pin_url: str) -> None:
    manifest = load_manifest(manifest_path)
    manifest["pinterest"]["pin_id_after_post"] = pinterest_pin_id
    manifest["pinterest"]["pin_url"] = pinterest_pin_url
    manifest["pinterest"]["posted_at"] = datetime.now(timezone.utc).isoformat()
    write_manifest(manifest, manifest_path)


def update_performance(manifest_path: Path, saves: int, clicks: int, impressions: int) -> None:
    """Called by v3 engagement poller."""
    manifest = load_manifest(manifest_path)
    score = (saves * 3) + (clicks * 2) + (impressions / 1000)
    manifest["performance"] = {
        "saves": saves,
        "clicks": clicks,
        "impressions": impressions,
        "last_polled": datetime.now(timezone.utc).isoformat(),
        "score": round(score, 2),
    }
    write_manifest(manifest, manifest_path)


def make_pin_id(category: str, date: str, keyword: str, brand: str, variant: int) -> str:
    """Canonical pin_id format: {category}_{date}_{keyword}_{brand}_v{variant}"""
    slug = lambda s: "-".join(str(s).lower().split())
    return f"{slug(category)}_{date}_{slug(keyword)}_{slug(brand)}_v{variant}"
