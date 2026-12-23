---
name: kala-search
description: Search for a product by photo or name across Iranian and foreign sources, extract prices and links.
---
# Kala Search Agent Workflow

1. **Recognize product:** If the user provides an image, identify product name/brand/model/category and keywords from the image using vision. If unsure or recognition fails, keep the uploaded image, show the guessed name (if any), and ask the user to type/correct the product name before searching.
2. **Iranian sources (from this container):** Search Torob (`api.torob.com/v4/base-product/search/`) and Iranian shops for the product name. Handle captcha/rate limits gracefully and cache results.
3. **Foreign/blocked sources (via VPN worker):** Call the VPN worker API (`VPN_WORKER_URL`) which runs Bing, Google (when configured), Instagram search and image search from the foreign server. Never call blocked sites directly from the container.
4. **Normalize results:** Deduplicate by URL; extract price (تومان/ریال) from title/snippet; keep `source`, `title`, `price_text`, `url`, `image_url`, `snippet`, `fetched_at`.
5. **Output:** Return cards with product image(s), title, seller/source, price if available, timestamp, and a clickable link to open the source and buy. Sort priced offers first. Store the search and offers in SQLite (`DB_PATH`).
