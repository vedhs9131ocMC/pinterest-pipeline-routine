"""
amazon_product_scraper.py — Scrape Amazon product data directly.
Usage: python3 amazon_product_scraper.py <ASIN>
Output: JSON with title, price, rating, images, videos, etc.
"""
import sys
import json
import re
import time
import random
import requests
from bs4 import BeautifulSoup

AFFILIATE_TAG = 'homediy086-20'

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
]


def make_headers():
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Encoding": "gzip, deflate, br",
        "Referer": "https://www.google.com/",
        "DNT": "1",
        "Upgrade-Insecure-Requests": "1",
    }


def to_high_res(url):
    url = re.sub(r'[\x00-\x1f\x7f]', '', url).strip()
    if not url.startswith('http'):
        return url
    if re.search(r'\._AC_SL\d+_\.', url):
        return re.sub(r'\._AC_SL\d+_\.', '._AC_SL1500_.', url)
    url = re.sub(r'\._[A-Z]{1,3}[\w,]*_\.', '.', url)
    url = re.sub(r'(\.\w{3,4})$', '._AC_SL1500_\\1', url)
    return url


def extract_images(html):
    images = []
    seen = set()

    def add(url):
        url = to_high_res(url)
        if url and url.startswith('http') and url not in seen:
            seen.add(url)
            images.append(url)

    # Method 1: hiRes keys in colorImages block (most reliable)
    for url in re.findall(r'"hiRes"\s*:\s*"(https://[^"]+)"', html):
        add(url)

    # Method 2: colorImages single-quote format
    if not images:
        m = re.search(r"'colorImages'\s*:\s*\{\s*'initial'\s*:\s*(\[.*?\])\s*\}", html, re.DOTALL)
        if m:
            try:
                for img in json.loads(m.group(1)):
                    url = (img.get('hiRes') or img.get('large') or
                           (img.get('main') or {}).get('hiRes') or
                           (img.get('main') or {}).get('large'))
                    if url:
                        add(url)
            except Exception:
                pass

    # Method 3: data-a-dynamic-image on main image
    if not images:
        soup = BeautifulSoup(html, 'html.parser')
        el = soup.find('img', id='landingImage') or soup.find('img', id='imgBlkFront')
        if el:
            src = el.get('data-old-hires') or el.get('src', '')
            if src:
                add(src)
            dyn = el.get('data-a-dynamic-image', '')
            if dyn:
                try:
                    img_map = json.loads(dyn.replace('&quot;', '"'))
                    for url in sorted(img_map, key=lambda u: img_map[u][0]*img_map[u][1], reverse=True):
                        add(url)
                except Exception:
                    pass

    return images


def extract_videos(html):
    videos = []
    seen = set()

    def add(url):
        url = url.strip().rstrip('"\'')
        if url and '.mp4' in url and url not in seen:
            seen.add(url)
            videos.append(url)

    for url in re.findall(r'"url"\s*:\s*"(https://[^"]+\.mp4[^"]*)"', html):
        add(url)
    for match in re.findall(r'videoUrl["\'\s:=]+(["\'])(https?://[^"\']+\.mp4)', html):
        add(match[1])

    return videos


def scrape_product(asin):
    url = "https://www.amazon.com/dp/" + asin
    affiliate_link = "https://www.amazon.com/dp/" + asin + "?tag=" + AFFILIATE_TAG
    html = None

    for attempt in range(1, 4):
        delay = random.uniform(2, 5)
        time.sleep(delay)
        try:
            resp = requests.get(url, headers=make_headers(), timeout=25)
            if resp.status_code == 200 and len(resp.text) > 10000:
                html = resp.text
                break
            elif resp.status_code == 503:
                print("  Attempt " + str(attempt) + ": 503 (bot detected), retrying...", file=sys.stderr)
            else:
                print("  Attempt " + str(attempt) + ": HTTP " + str(resp.status_code), file=sys.stderr)
        except Exception as e:
            print("  Attempt " + str(attempt) + ": " + str(e), file=sys.stderr)
        if attempt < 3:
            time.sleep(3)

    if not html:
        return {"asin": asin, "error": "Failed to fetch after 3 attempts", "images": [], "videos": []}

    soup = BeautifulSoup(html, 'html.parser')

    # Title
    title_el = soup.find('span', id='productTitle')
    title = title_el.get_text(strip=True) if title_el else ''

    # Price
    price = ''
    price_el = soup.select_one('span.a-price span.a-offscreen')
    if price_el:
        m = re.search(r'[\d]+[\d.,]*', price_el.get_text(strip=True))
        price = m.group(0).replace(',', '') if m else ''
    if not price:
        for sel in ['#priceblock_ourprice', '#priceblock_dealprice', '.a-color-price']:
            el = soup.select_one(sel)
            if el:
                m = re.search(r'[\d]+[\d.,]*', el.get_text(strip=True))
                price = m.group(0).replace(',', '') if m else ''
                if price:
                    break

    # Rating
    rating = ''
    rating_el = soup.find('span', {'data-hook': 'rating-out-of-text'})
    if rating_el:
        m = re.search(r'([\d.]+)', rating_el.get_text())
        if m:
            rating = m.group(1)
    if not rating:
        alt_el = soup.select_one('span.a-icon-alt')
        if alt_el:
            m = re.search(r'([\d.]+)', alt_el.get_text())
            if m:
                rating = m.group(1)

    # Review count
    review_count = ''
    rc_el = soup.find('span', id='acrCustomerReviewText')
    if rc_el:
        m = re.search(r'[\d,]+', rc_el.get_text(strip=True))
        review_count = m.group(0).replace(',', '') if m else ''

    # Description
    desc_el = soup.find('div', id='productDescription')
    description = desc_el.get_text(strip=True)[:500] if desc_el else ''

    # Features
    features = []
    bullets = soup.find('ul', id='feature-bullets')
    if not bullets:
        # alternate selector Amazon sometimes uses
        bullets = soup.find('div', id='feature-bullets')
    if bullets:
        for li in bullets.find_all(['span', 'li']):
            cls = li.get('class', [])
            if 'a-list-item' in cls or li.name == 'li':
                text = li.get_text(strip=True)
                if text and len(text) > 10 and text not in features:
                    features.append(text[:200])

    # Brand
    brand = ''
    brand_el = soup.find('span', id='bylineInfo')
    if brand_el:
        # Try anchor text first (most reliable — "Visit the Instant Pot Store")
        a_el = brand_el.find('a')
        if a_el:
            raw = a_el.get_text(strip=True)
            brand = re.sub(r'^Visit the\s*', '', raw, flags=re.IGNORECASE).strip()
            brand = re.sub(r'\s+Store$', '', brand, flags=re.IGNORECASE).strip()
        if not brand or brand.lower() == 'brand':
            raw = brand_el.get_text(strip=True)
            brand = re.sub(r'^[Bb]rand:\s*', '', raw).strip()
            brand = re.sub(r'^Visit the\s*', '', brand, flags=re.IGNORECASE).strip()
            brand = re.sub(r'\s+Store$', '', brand, flags=re.IGNORECASE).strip()
    if not brand or brand.lower() == 'brand':
        brand_row = soup.select_one('tr.po-brand td span.a-size-base')
        if brand_row:
            brand = brand_row.get_text(strip=True)
    if not brand or brand.lower() == 'brand':
        brand = ''

    # Images & Videos
    images = extract_images(html)
    videos = extract_videos(html)

    return {
        "asin": asin,
        "title": title,
        "price": price,
        "rating": rating,
        "review_count": review_count,
        "description": description,
        "features": features[:8],
        "brand": brand,
        "images": images[:8],
        "videos": videos[:3],
        "affiliate_link": affiliate_link,
        "product_url": url,
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 amazon_product_scraper.py <ASIN>")
        sys.exit(1)
    asin = sys.argv[1].strip()
    result = scrape_product(asin)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Images: " + str(len(result.get('images', []))) + " | Videos: " + str(len(result.get('videos', []))), file=sys.stderr)
