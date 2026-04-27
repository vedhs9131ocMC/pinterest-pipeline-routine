import requests
from bs4 import BeautifulSoup
import math
import re
import time
import random
import json
import sys

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept-Language': 'en-US,en;q=0.9',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Accept-Encoding': 'gzip, deflate, br',
    'Referer': 'https://www.google.com/',
    'DNT': '1',
    'Connection': 'keep-alive',
    'Cookie': 'i18n-prefs=USD; lc-main=en_US',
}


def get_search_url(keyword):
    keyword_encoded = keyword.replace(' ', '+')
    return f"https://www.amazon.com/s?k={keyword_encoded}&s=exact-aware-popularity-rank"


def calculate_score(product):
    """Score = rating × log(review_count). Balances high rating with many reviews."""
    try:
        rating = float(product.get('rating') or 0)
        review_count = int(product.get('review_count') or 0)
        if rating == 0 or review_count == 0:
            return 0
        return rating * math.log(review_count)
    except Exception:
        return 0


def parse_search_item(item):
    """Parse a single div[data-asin] item from Amazon search results."""
    product = {}

    # ASIN from attribute (primary — no regex needed)
    asin = item.get('data-asin', '').strip()
    if not asin or len(asin) < 10:
        return None

    # Skip sponsored
    if item.get('data-component-type') == 's-sponsored-result':
        return None
    if item.find('span', string=re.compile(r'Sponsored', re.I)):
        return None

    product['asin'] = asin
    product['product_url'] = f"https://www.amazon.com/dp/{asin}"

    # Title — from h2 > span
    h2 = item.find('h2')
    if h2:
        span = h2.find('span')
        if span:
            product['title'] = span.get_text(strip=True)

    if not product.get('title'):
        return None

    # Rating — span.a-icon-alt "4.5 out of 5 stars"
    rating_el = item.find('span', {'class': 'a-icon-alt'})
    if rating_el:
        m = re.search(r'([\d.]+)\s*out of', rating_el.get_text())
        if m:
            product['rating'] = float(m.group(1))

    # Review count — aria-label starts with digits: "5,072 ratings"
    for tag in item.find_all(True):
        lbl = tag.get('aria-label', '')
        if re.match(r'\d[\d,]*\s+ratings?', lbl, re.I):
            product['review_count'] = int(lbl.replace(',', '').split()[0])
            break

    # Price — span.a-price > span.a-offscreen
    price_el = item.select_one('span.a-price span.a-offscreen')
    if price_el:
        price_text = price_el.get_text(strip=True).replace(',', '')
        m = re.search(r'[\d.]+', price_text)
        if m:
            product['price'] = float(m.group())

    return product


def scrape_best_sellers(keyword, limit=5):
    url = get_search_url(keyword)
    print(f"Fetching: {url}", flush=True)

    candidates = []
    attempts = 0
    max_attempts = 3

    while attempts < max_attempts and not candidates:
        try:
            time.sleep(random.uniform(2, 4))
            response = requests.get(url, headers=HEADERS, timeout=30)

            if response.status_code != 200:
                print(f"Attempt {attempts + 1}: Status {response.status_code}, retrying...", flush=True)
                attempts += 1
                continue

            soup = BeautifulSoup(response.text, 'lxml')

            items = [
                el for el in soup.find_all('div', attrs={'data-asin': True})
                if el.get('data-asin', '').strip()
            ]
            print(f"  Found {len(items)} data-asin containers", flush=True)

            seen_asins = set()
            for item in items:
                try:
                    p = parse_search_item(item)
                    if not p:
                        continue
                    asin = p['asin']
                    if asin in seen_asins:
                        continue
                    seen_asins.add(asin)
                    p['score'] = calculate_score(p)
                    candidates.append(p)
                except Exception:
                    continue

            if not candidates:
                print(f"  No products parsed, retrying...", flush=True)
                attempts += 1

        except requests.exceptions.Timeout:
            print(f"Attempt {attempts + 1}: Timeout, retrying...", flush=True)
            attempts += 1
        except Exception as e:
            print(f"Attempt {attempts + 1}: Error — {e}", flush=True)
            attempts += 1

    # Filter: skip missing price or price > $250
    filtered = []
    for p in candidates:
        price = p.get('price')
        if price is None:
            continue
        try:
            if float(price) > 250:
                continue
        except (TypeError, ValueError):
            continue
        filtered.append(p)

    # Sort by score descending, return top N
    filtered.sort(key=lambda x: x['score'], reverse=True)
    print(f"  {len(filtered)} candidates after price filter (≤$250), returning top {limit}", flush=True)
    return filtered[:limit]


if __name__ == "__main__":
    keyword = sys.argv[1] if len(sys.argv) > 1 else 'kitchen'
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 5

    print(f"Scraping top {limit} products (popularity + score) for: {keyword}", flush=True)
    results = scrape_best_sellers(keyword, limit)

    if not results:
        print("No products found. Amazon may be blocking or page structure changed.")
        sys.exit(1)

    print(f"\nTop {len(results)} products by score (rating × log(reviews)):\n")
    for i, p in enumerate(results, 1):
        score = p.get('score', 0)
        print(f"  {i}. {p.get('title', 'N/A')[:65]}")
        print(f"     ASIN: {p.get('asin')} | ${p.get('price', 'N/A')} | ⭐{p.get('rating', 'N/A')} | {p.get('review_count', 'N/A')} reviews | score: {score:.2f}")
        print(f"     URL: {p.get('product_url')}")
        print()

    print(json.dumps(results, indent=2, ensure_ascii=False))
