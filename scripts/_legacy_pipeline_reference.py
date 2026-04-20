"""
pipeline.py — Amazon Kitchen Pipeline Skill
Usage:
  python3 pipeline.py "rice cooker"
  python3 pipeline.py "rice cooker" --products 3
  python3 pipeline.py "rice cooker" --products 3 --phase1-only
"""
import sys
import os
import json
import re
import subprocess
import datetime
import shutil
import requests
import argparse

# ── Load .env ──────────────────────────────────────────────────────────────
ENV_PATH = '/root/.openclaw/workspace/.env'
if os.path.exists(ENV_PATH):
    with open(ENV_PATH) as f:
        for line in f:
            line = line.strip()
            if line.startswith('export '):
                line = line[7:]
            if not line or line.startswith('#'):
                continue
            if '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())

AFFILIATE_TAG = 'homediy086-20'

SKILL_DIR = os.path.expanduser('~/.openclaw/workspace/skills')
PIPELINE_DIR = f"{SKILL_DIR}/amazon-kitchen-pipeline-skill/scripts"
SCRAPER_SCRIPT = f"{PIPELINE_DIR}/amazon_product_scraper.py"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}


# ── Helpers ────────────────────────────────────────────────────────────────

def run_script(args, timeout=360):
    env = os.environ.copy()
    try:
        result = subprocess.run(
            ['python3'] + args,
            capture_output=True, text=True, timeout=timeout, env=env
        )
        return result.stdout.strip()
    except subprocess.TimeoutExpired:
        return ''
    except Exception:
        return ''


def extract_json_from_output(output):
    """Extract first valid JSON array/object from multi-line script output.
    Skips BrowserAct log lines like [10:30:23] Task Status: ...
    """
    lines = output.split('\n')
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith('{'):
            try:
                return json.loads('\n'.join(lines[i:]))
            except Exception:
                pass
        if stripped.startswith('[') and not re.match(r'^\[\d{2}:\d{2}:\d{2}\]', stripped):
            candidate = '\n'.join(lines[i:])
            try:
                return json.loads(candidate)
            except Exception:
                for j in range(len(lines), i, -1):
                    try:
                        return json.loads('\n'.join(lines[i:j]))
                    except Exception:
                        pass
    return None


def download_file(url, dest_path, timeout=30):
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout, stream=True)
        r.raise_for_status()
        with open(dest_path, 'wb') as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)
        return os.path.getsize(dest_path) > 0
    except Exception:
        if os.path.exists(dest_path):
            os.remove(dest_path)
        return False


def make_text_overlay(idx, title, price, rating, review_count, features):
    brand = title.split()[0] if title else 'Product'
    short = ' '.join(title.split()[:3]) if title else ''
    feat = features[0][:45] if features else 'Top rated pick'
    overlays = [
        f"${price} — {brand} {short[:20]} 💰",
        f"⭐ {rating}/5 — {review_count}+ reviews",
        f"{feat} ✅",
        f"Perfect for everyday cooking 🍳",
        f"Shop now → link in bio 👇",
        f"{review_count}+ happy buyers 🏆",
    ]
    return overlays[(idx - 1) % len(overlays)][:60]


def generate_brief(keyword, products_data, tmp_dir, date_str, year):
    total_reviews = 0
    for p in products_data:
        try:
            total_reviews += int(str(p.get('review_count', 0)).replace(',', '').split()[0])
        except Exception:
            pass

    lines = [
        f"BATCH: {keyword} — {date_str}",
        f"CATEGORY: {keyword}",
        f"TOTAL PRODUCTS: {len(products_data)}",
        "",
        "=== COLLAGE PIN ===",
        f'Title: "{len(products_data)} Best {keyword.title()} on Amazon {year} 🏆"',
        f'Caption: "{total_reviews:,}+ buyers love these! Links in bio 👇"',
        "",
    ]

    for i, p in enumerate(products_data, 1):
        title = p.get('title', '')
        brand = title.split()[0] if title else 'Brand'
        short_title = ' '.join(title.split()[:5])
        price = p.get('price', 'N/A')
        rating = p.get('rating', 'N/A')
        rc = p.get('review_count', '0')
        asin = p.get('asin', '')
        aff = f"https://amazon.com/dp/{asin}?tag={AFFILIATE_TAG}"
        lines.append(f"Product {i}: {brand} {short_title} | ${price} | ⭐{rating} | {rc} reviews")
        lines.append(f"Affiliate: {aff}")

    lines += ["", "=== SINGLE PINS ===", ""]

    for i, p in enumerate(products_data, 1):
        asin = p.get('asin', '')
        title = p.get('title', '')
        price = p.get('price', 'N/A')
        rating = p.get('rating', 'N/A')
        rc = p.get('review_count', '0')
        features = p.get('features', [])
        if isinstance(features, str):
            features = [features]
        brand = title.split()[0] if title else 'Brand'
        aff = f"https://amazon.com/dp/{asin}?tag={AFFILIATE_TAG}"
        product_folder = os.path.join(tmp_dir, f"product_{i}_{asin}")

        lines += [
            f"-- Product {i}: {brand} ({asin}) --",
            f"Full Title: {title}",
            f"Price: ${price}",
            f"Rating: {rating}/5 ({rc} reviews)",
            f"Affiliate: {aff}",
            "",
        ]

        images = sorted([
            fn for fn in os.listdir(product_folder)
            if fn.lower().endswith(('.jpg', '.jpeg', '.png'))
        ]) if os.path.isdir(product_folder) else []

        if images:
            lines.append("Images:")
            for j, img in enumerate(images, 1):
                overlay = make_text_overlay(j, title, price, rating, rc, features)
                lines.append(f'{img} → "{overlay}"')
        else:
            lines.append("Images: none downloaded")

        videos = sorted([
            fn for fn in os.listdir(product_folder)
            if fn.lower().endswith('.mp4')
        ]) if os.path.isdir(product_folder) else []

        if videos:
            lines += ["", "Videos:"]
            for j, vid in enumerate(videos, 1):
                lines.append(f'{vid} → "Use as background video pin — {title[:40]} 🎬"')

        lines.append("")

    return '\n'.join(lines)


# ── Main ───────────────────────────────────────────────────────────────────

def main(keyword, num_products=5, phase1_only=False):
    now = datetime.datetime.now()
    date_str = now.strftime('%Y-%m-%d')
    year = now.year
    slug = re.sub(r'[^a-z0-9]+', '-', keyword.lower()).strip('-')
    batch_name = f"{slug}-{date_str}"
    tmp_dir = f"/tmp/pipeline/{batch_name}"

    print(f"\n{'='*60}")
    print(f"AMAZON KITCHEN PIPELINE — {keyword.upper()}")
    print(f"{'='*60}")

    # ── PHASE 1: Scrape best sellers (no BrowserAct) ──────────────
    print(f"\n[PHASE 1] Scraping Amazon (popularity + score): {keyword}")
    sys.path.insert(0, PIPELINE_DIR)
    from best_seller_scraper import scrape_best_sellers

    products = scrape_best_sellers(keyword, limit=num_products * 2)  # fetch 2x, filter down

    if not products:
        print("ERROR: No products found. Amazon may be blocking.")
        sys.exit(1)

    products = products[:num_products]
    print(f"\n  Selected {len(products)} products for pipeline:")
    for i, p in enumerate(products, 1):
        score = p.get('score', 0)
        print(f"    {i}. ASIN: {p['asin']} | ${p.get('price','?')} | ⭐{p.get('rating','?')} | {p.get('review_count','?')} reviews | score: {score:.2f}")
        print(f"       {p.get('title','')[:65]}")

    if phase1_only:
        print(f"\n[--phase1-only] Stopping after Phase 1.")
        print(f"\nASINs to be processed:")
        for i, p in enumerate(products, 1):
            print(f"  {i}. {p['asin']} — {p.get('title','')[:50]}")
        print(f"\nPhase 2–5 would enrich, download media, and upload to GDrive.")
        print(f"GDrive target: Pinterest Pipeline/Ready to Edit/{batch_name}/")
        return

    os.makedirs(tmp_dir, exist_ok=True)

    # ── PHASE 2: Enrich each product ──────────────────────────────
    print(f"\n[PHASE 2] Enriching {len(products)} products via direct scraper...")
    products_data = []

    for i, p in enumerate(products, 1):
        asin = p.get('asin', '')
        if not asin:
            print(f"  Product {i}: no ASIN, skipping")
            continue

        print(f"\n  Product {i}/{len(products)}: ASIN={asin}")
        product_dir = os.path.join(tmp_dir, f"product_{i}_{asin}")
        os.makedirs(product_dir, exist_ok=True)

        # Scrape all data in one call (no BrowserAct needed)
        print(f"    [a] Scraping product page...")
        raw = run_script([SCRAPER_SCRIPT, asin], timeout=120)
        info = {}
        try:
            info = json.loads(raw)
        except Exception:
            parsed = extract_json_from_output(raw)
            if isinstance(parsed, dict):
                info = parsed

        # Merge: prefer live scrape, fall back to Phase 1 scraper data
        title        = info.get('title') or p.get('title', '')
        price        = info.get('price') or p.get('price', 'N/A')
        rating       = info.get('rating') or p.get('rating', 'N/A')
        review_count = info.get('review_count') or p.get('review_count', '0')
        description  = info.get('description', '')
        features     = info.get('features', [])
        product_url  = info.get('product_url') or f"https://www.amazon.com/dp/{asin}"
        images       = info.get('images', [])
        videos       = info.get('videos', [])

        print(f"    Title: {title[:60]}")
        print(f"    Price: ${price} | Rating: {rating} | Reviews: {review_count}")
        print(f"    Images found: {len(images)} | Videos found: {len(videos)}")

        # Download media
        print(f"    [b] Downloading media...")
        img_count = 0
        for j, img_url in enumerate(images[:8], 1):
            dest = os.path.join(product_dir, f"image_{j}.jpg")
            if download_file(img_url, dest):
                img_count += 1

        vid_count = 0
        for j, vid_url in enumerate(videos[:3], 1):
            dest = os.path.join(product_dir, f"video_{j}.mp4")
            if download_file(vid_url, dest):
                vid_count += 1

        print(f"    Downloaded: {img_count} images, {vid_count} videos")

        products_data.append({
            'asin': asin,
            'title': title,
            'price': price,
            'rating': rating,
            'review_count': review_count,
            'description': description,
            'features': features,
            'product_url': product_url,
            'img_count': img_count,
            'vid_count': vid_count,
        })
    if not products_data:
        print("ERROR: No products enriched successfully.")
        sys.exit(1)

    # ── PHASE 3: Generate brief ───────────────────────────────────
    print(f"\n[PHASE 3] Generating brief.md...")
    brief_content = generate_brief(keyword, products_data, tmp_dir, date_str, year)
    brief_path = os.path.join(tmp_dir, 'brief.md')
    with open(brief_path, 'w') as f:
        f.write(brief_content)
    print(f"  brief.md written ({len(brief_content)} chars)")

    # ── PHASE 4: Upload to Google Drive ──────────────────────────
    print(f"\n[PHASE 4] Uploading to Google Drive...")
    from gdrive_helper import get_drive_service, find_folder, get_or_create_folder, upload_file

    service = get_drive_service()

    pp_id = find_folder(service, 'Pinterest Pipeline')
    if not pp_id:
        print("ERROR: Folder 'Pinterest Pipeline' not found in Drive.")
        sys.exit(1)
    print(f"  Pinterest Pipeline: {pp_id}")

    rte_id = get_or_create_folder(service, 'Ready to Edit', pp_id)
    print(f"  Ready to Edit: {rte_id}")

    batch_id = get_or_create_folder(service, batch_name, rte_id)
    print(f"  Batch folder: {batch_name}")

    upload_ok = True
    for i, p in enumerate(products_data, 1):
        asin = p['asin']
        product_folder = os.path.join(tmp_dir, f"product_{i}_{asin}")
        if not os.path.isdir(product_folder):
            continue

        subfolder_id = get_or_create_folder(service, f"product_{i}_{asin}", batch_id)
        uploaded = 0
        for fn in sorted(os.listdir(product_folder)):
            local = os.path.join(product_folder, fn)
            if os.path.isfile(local) and os.path.getsize(local) > 0:
                try:
                    upload_file(service, local, fn, subfolder_id)
                    uploaded += 1
                except Exception as e:
                    print(f"    Upload failed {fn}: {e}")
                    upload_ok = False
        print(f"  product_{i}_{asin}: {uploaded} files uploaded")

    try:
        upload_file(service, brief_path, 'brief.md', batch_id)
        print(f"  brief.md uploaded")
    except Exception as e:
        print(f"  brief.md upload failed: {e}")
        upload_ok = False

    # ── PHASE 5: Cleanup & Report ─────────────────────────────────
    print(f"\n[PHASE 5] Cleanup & Report")
    try:
        shutil.rmtree(tmp_dir)
        cleanup_ok = True
        print(f"  VPS temp folder deleted: {tmp_dir}")
    except Exception as e:
        cleanup_ok = False
        print(f"  Cleanup failed: {e}")

    print(f"\n{'='*60}")
    print(f"PIPELINE COMPLETE — {keyword.upper()}")
    print(f"{'='*60}")
    print(f"Keyword   : {keyword}")
    print(f"Products  : {len(products_data)}")
    for i, p in enumerate(products_data, 1):
        print(f"  {i}. {p['title'][:50]} | ASIN:{p['asin']} | ⭐{p['rating']} | {p['img_count']} imgs | {p['vid_count']} vids")
    print(f"GDrive    : Pinterest Pipeline/Ready to Edit/{batch_name}/")
    print(f"Upload    : {'OK' if upload_ok else 'PARTIAL ERRORS'}")
    print(f"Cleanup   : {'OK' if cleanup_ok else 'FAILED'}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Amazon Kitchen Pipeline')
    parser.add_argument('keyword', help='Search keyword e.g. "rice cooker"')
    parser.add_argument('--products', type=int, default=5, help='Number of products (default: 5)')
    parser.add_argument('--phase1-only', action='store_true', help='Dry run: only Phase 1, print ASINs and stop')
    args = parser.parse_args()

    main(args.keyword, num_products=args.products, phase1_only=args.phase1_only)
