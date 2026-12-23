import os, re, json, base64, html
from datetime import datetime, timezone
from typing import Optional
import httpx
from bs4 import BeautifulSoup
from fastapi import FastAPI, Query, Header, HTTPException

app = FastAPI(title="KalaFinder VPN Worker")
TOKEN = os.getenv("VPN_WORKER_TOKEN", "")
SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def check_auth(token: Optional[str]):
    if TOKEN and token != TOKEN:
        raise HTTPException(status_code=401, detail="bad token")

def decode_bing(href: str) -> str:
    try:
        from urllib.parse import urlparse, parse_qs
        u = parse_qs(urlparse(href).query).get("u", [None])[0]
        if u and u.startswith("a1"):
            b = u[2:]
            b += "=" * (-len(b) % 4)
            return base64.urlsafe_b64decode(b).decode("utf-8", "ignore")
    except Exception:
        pass
    return href

TR = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
PRICE_RE = re.compile(r"([0-9][0-9,\.،٬\s]{2,})\s*(هزار|میلیون)?\s*(تومان|تومن|ریال)")

def extract_price(text: str) -> str:
    if not text:
        return ""
    s = text.translate(TR)
    m = PRICE_RE.search(s)
    return m.group(0).strip() if m else ""

async def bing_web(q: str, site: Optional[str] = None, count: int = 20):
    full = f"site:{site} {q}" if site else q
    res, meta = [], {}
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": UA, "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.8"}) as c:
            r = await c.get("https://www.bing.com/search", params={"q": full, "setlang": "fa", "count": count, "mkt": "fa-IR"})
        meta["bing"] = r.status_code
        if r.status_code != 200:
            return res, meta
        soup = BeautifulSoup(r.text, "lxml")
        for li in soup.select("li.b_algo")[:count]:
            a = li.select_one("h2 a") or li.select_one("a[href]")
            if not a:
                continue
            href = decode_bing(a.get("href", ""))
            title = a.get_text(" ", strip=True)
            sn = li.select_one(".b_caption p") or li.select_one("p")
            snippet = sn.get_text(" ", strip=True) if sn else li.get_text(" ", strip=True)[:300]
            img = li.select_one("img")
            img_url = (img.get("src") or img.get("data-src") or "") if img else ""
            src = "اینستاگرام | Instagram" if ("instagram.com" in href) else ("دیجی‌کالا | Digikala" if "digikala.com" in href else "Bing")
            res.append({
                "source": src, "title": title, "url": href, "snippet": snippet,
                "image_url": img_url, "price_text": extract_price(title + " " + snippet),
                "fetched_at": now(),
            })
    except Exception as e:
        meta["error"] = str(e)[:150]
    return res, meta

async def bing_images(q: str, count: int = 10):
    out = []
    try:
        async with httpx.AsyncClient(timeout=20, headers={"User-Agent": UA}) as c:
            r = await c.get("https://www.bing.com/images/async", params={"q": q, "first": 0, "count": count, "mkt": "fa-IR"})
        for murl in re.findall(r'murl(?:&quot;|\\?")\s*:\s*(?:&quot;|\\?")(.*?)(?:&quot;|\\?")', r.text)[:count]:
            u = html.unescape(murl).replace("\\/", "/")
            if u.startswith("http"):
                out.append(u)
    except Exception:
        pass
    return out

async def instagram_enrich(results):
    async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": UA, "Accept-Language": "fa-IR,fa;q=0.9"}) as c:
        for it in results:
            u = it.get("url", "")
            m = re.match(r"https?://(?:www\.)?instagram\.com/(p|reel)/([A-Za-z0-9_-]+)", u)
            if not m:
                continue
            try:
                r = await c.get(f"https://www.instagram.com/{m.group(1)}/{m.group(2)}/embed/captioned/")
                if r.status_code == 200:
                    txt = BeautifulSoup(r.text, "lxml").get_text(" ", strip=True)[:8000]
                    pr = extract_price(txt)
                    if pr:
                        it["price_text"] = pr
                        it["snippet"] = (pr + " | " + (it.get("snippet") or ""))[:350]
            except Exception:
                pass
    return results

async def serpapi_search(q: str):
    if not SERPAPI_KEY:
        return []
    out = []
    try:
        async with httpx.AsyncClient(timeout=25) as c:
            r = await c.get("https://serpapi.com/search.json", params={"engine": "google", "q": q, "api_key": SERPAPI_KEY, "hl": "fa", "gl": "ir", "num": 15})
        if r.status_code != 200:
            return []
        d = r.json()
        for it in (d.get("organic_results") or [])[:15]:
            sn = it.get("snippet") or ""
            out.append({
                "source": "گوگل | Google", "title": it.get("title") or "", "url": it.get("link") or "",
                "snippet": sn, "image_url": "", "price_text": extract_price(sn), "fetched_at": now(),
            })
        for it in (d.get("inline_images") or [])[:6]:
            if it.get("original"):
                out.append({"source": "گوگل تصاویر", "title": it.get("title") or "", "url": it.get("link") or "", "snippet": "", "image_url": it.get("original") or "", "price_text": "", "fetched_at": now()})
    except Exception:
        pass
    return out

@app.get("/health")
async def health():
    return {"ok": True, "service": "kala-vpn-worker", "time": now(), "serpapi": bool(SERPAPI_KEY)}

@app.get("/search")
async def search(q: str = Query(..., min_length=1), with_images: int = 1, x_kala_token: Optional[str] = Header(None)):
    check_auth(x_kala_token)
    res, meta = [], {}
    r1, m1 = await bing_web(q)
    res += r1; meta.update(m1)
    r2, m2 = await bing_web(q, site="digikala.com", count=10)
    res += r2; meta["digikala"] = m2.get("bing")
    r3, m3 = await bing_web(q, site="instagram.com", count=15)
    await instagram_enrich(r3)
    res += r3; meta["instagram"] = m3.get("bing")
    if SERPAPI_KEY:
        res += await serpapi_search(q)
        meta["google"] = "serpapi"
    seen, final = set(), []
    for x in res:
        u = x.get("url", "")
        if not u or u in seen:
            continue
        seen.add(u); final.append(x)
    images = await bing_images(q) if with_images else []
    return {"ok": True, "results": final[:45], "images": images, "meta": meta, "updated_at": now()}
