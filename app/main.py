import os, re, json, sqlite3, time, shutil, hashlib, asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
import httpx
from fastapi import FastAPI, UploadFile, File, Form, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
DB = Path(os.getenv("DB_PATH", "/data/kala.db"))
DB.parent.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "/data/uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MODEL = os.getenv("KALA_MODEL", "opencode-go/deepseek-v4.1-flash")
VPN_URL = os.getenv("VPN_WORKER_URL", "").rstrip("/")
VPN_TOKEN = os.getenv("VPN_WORKER_TOKEN", "")
OC_BIN = shutil.which("opencode") or "/usr/local/bin/opencode"

app = FastAPI(title="GheymatYab — قیمت‌یاب")
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

# ---------- query relevance (filters loose marketplace results) ----------
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_CHAR_MAP = str.maketrans({"ي": "ی", "ك": "ک", "ة": "ه", "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ـ": "", "\u200c": " "})
_QUERY_STOPWORDS = {
    "و", "در", "با", "برای", "از", "به", "تا", "یا", "که", "این", "آن", "یک", "مدل",
    "اصلی", "اورجینال", "ارزان", "ارزان‌ترین", "قیمت", "خرید", "فروش", "بهترین",
    "جدید", "سالم", "the", "a", "an", "for", "with", "and", "or", "price", "buy", "of", "in", "on", "best", "new",
}
_BRAND_ALIASES = [
    {"سامسونگ", "samsung"},
    {"اپل", "apple", "ایفون", "iphone", "آیفون"},
    {"شیائومی", "xiaomi", "ردمی", "redmi", "پوکو", "poco"},
    {"هواوی", "huawei"},
    {"آنر", "honor", "انر"},
    {"نوکیا", "nokia"},
    {"سونی", "sony"},
    {"ال جی", "lg"},
    {"جی پلاس", "gplus"},
    {"ریلمی", "realme"},
    {"وان پلاس", "oneplus"},
    {"تکنو", "tecno"},
    {"اینفینیکس", "infinix"},
    {"ایسوس", "asus"},
    {"ایسر", "acer"},
    {"لنوو", "lenovo"},
    {"موتورولا", "motorola", "moto"},
    {"گوگل", "google", "pixel", "پیکسل"},
]
_CATEGORY_ALIASES = {
    "phone": {"گوشی", "موبایل", "تلفن", "phone", "smartphone", "cellphone"},
    "tablet": {"تبلت", "tablet"},
    "laptop": {"لپ", "لپتاپ", "تاپ", "laptop", "notebook"},
    "watch": {"ساعت", "watch", "smartwatch"},
    "headphone": {"هدفون", "هندزفری", "headphone", "earphone", "earbuds", "ایرباد", "airpods"},
    "powerbank": {"پاوربانک", "powerbank"},
}
# Terms that make an offer an accessory/part rather than the product itself.
_ACCESSORY_TERMS = {
    "گلس", "محافظ", "قاب", "کاور", "کیس", "کبک", "کابل", "شارژر", "آداپتور",
    "هندزفری", "هدفون", "ایرباد", "پاوربانک", "اسپیکر", "هولدر", "پایه", "بند", "چسب", "فیلتر",
    "case", "cover", "glass", "protector", "cable", "charger", "adapter", "earbuds", "headphone", "holder", "film", "skin",
    # spare parts must not show up when the user searches for the whole device
    "lcd", "ال سی دی", "تاچ", "باتری", "سوکت", "برد", "دوربین", "بلندگو", "سنسور", "مادربرد",
}

def _norm_text(s: str) -> str:
    s = (s or "").translate(_FA_DIGITS).translate(_CHAR_MAP)
    s = re.sub(r"[\u064b-\u065f\u0670]", "", s)
    s = re.sub(r"[\u200c\u200e\u200f]", " ", s)
    return s.replace("_", " ").lower()

def _tokenize(s: str) -> list:
    return re.findall(r"[0-9a-z\u0600-\u06FF]+", _norm_text(s))

def _token_in(tok: str, text_norm: str) -> bool:
    if re.search(r"[a-z0-9]", tok):
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(tok) + r"(?![a-z0-9])", text_norm))
    return tok in text_norm

def _query_profile(q: str) -> dict:
    toks = _tokenize(q)
    brand = None
    categories = set()
    models = []
    for tok in toks:
        if tok in _QUERY_STOPWORDS:
            continue
        bg = next((g for g in _BRAND_ALIASES if tok in g), None)
        if bg is not None:
            brand = set(bg) if brand is None else (brand | bg)
            continue
        cats = {name for name, aliases in _CATEGORY_ALIASES.items() if tok in aliases}
        if cats:
            categories |= cats
            continue
        models.append(tok)
    allowed_acc = {t for t in toks if t in _ACCESSORY_TERMS} | {a for a in _ACCESSORY_TERMS if a in _norm_text(q)}
    return {"tokens": toks, "brand": brand, "categories": categories, "models": models, "allowed_acc": allowed_acc}

def _relevance(profile: dict, title: str, snippet: str = "") -> Optional[float]:
    """Return a relevance score or None if the offer is unrelated to the query."""
    text = f"{title or ''} {snippet or ''}"
    tnorm = _norm_text(text)
    if not tnorm.strip():
        return None
    # 1) accessory/part offers are noise unless the user asked for that accessory
    for acc in _ACCESSORY_TERMS:
        if acc in profile["allowed_acc"]:
            continue
        if _token_in(acc, tnorm):
            return None
    # 2) brand must match when the query names a brand
    brand_matched = False
    if profile["brand"]:
        brand_matched = any(_token_in(a, tnorm) for a in profile["brand"])
        if not brand_matched:
            return None
    # 3) at least one model/family token must match when present (e.g. a53, 15, 128)
    models = profile["models"]
    matched_models = [m for m in models if _token_in(m, tnorm)]
    if models and not matched_models:
        return None
    # 4) pure-category queries (e.g. "گوشی") need the category word in the title
    if not profile["brand"] and not models:
        if profile["categories"]:
            cat_ok = any(
                any(_token_in(a, tnorm) for a in _CATEGORY_ALIASES[name])
                for name in profile["categories"]
            )
            if not cat_ok:
                return None
        elif not any(t in profile["allowed_acc"] for t in profile["tokens"]):
            # generic multi-word query with no brand/model/category: require some token overlap
            q_tokens = [t for t in profile["tokens"] if t not in _QUERY_STOPWORDS]
            if q_tokens and not any(_token_in(t, tnorm) for t in q_tokens):
                return None
    score = 1.0
    if brand_matched:
        score += 0.5
    score += 0.6 * len(matched_models)
    if profile["categories"]:
        if any(any(_token_in(a, tnorm) for a in _CATEGORY_ALIASES[n]) for n in profile["categories"]):
            score += 0.3
    q_rest = [t for t in profile["tokens"] if t not in _QUERY_STOPWORDS]
    score += 0.15 * sum(1 for t in q_rest if _token_in(t, tnorm))
    return score

def db():
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = db()
    con.executescript("""
    CREATE TABLE IF NOT EXISTS searches (
      id INTEGER PRIMARY KEY AUTOINCREMENT, query TEXT, product_name TEXT, brand TEXT,
      image_url TEXT, created_at TEXT, result_json TEXT
    );
    CREATE TABLE IF NOT EXISTS offers (
      id INTEGER PRIMARY KEY AUTOINCREMENT, search_id INTEGER, source TEXT, title TEXT,
      price_toman INTEGER, price_text TEXT, url TEXT, image_url TEXT, snippet TEXT, fetched_at TEXT
    );
    """)
    con.commit(); con.close()

init_db()

IDENTIFY_PROMPT = """You are an expert product recognition assistant. Identify the product in the attached image (it may be a photo of a product, package, label, or shelf item). Respond ONLY with a single JSON object and no markdown:
{"name":"product name in Persian if known","brand":"brand","model":"model or empty","category":"category","confidence":0.0,"keywords_fa":["..."],"keywords_en":["..."]}
If you cannot identify it, return {"name":"","confidence":0.0}."""

def parse_json_obj(text: str) -> Optional[dict]:
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?", "", t, flags=re.I).strip()
    t = re.sub(r"```$", "", t).strip()
    try:
        d = json.loads(t)
        return d if isinstance(d, dict) else None
    except Exception:
        pass
    for m in re.finditer(r"\{", t):
        s = t[m.start():]
        depth = 0
        for i, ch in enumerate(s):
            if ch == "{": depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        d = json.loads(s[:i+1])
                        if isinstance(d, dict):
                            return d
                    except Exception:
                        pass
                    break
    return None

async def run_oc(prompt: str, images: Optional[list] = None, timeout: int = 180) -> dict:
    cmd = [OC_BIN, "run", "-m", MODEL]
    for im in (images or []):
        cmd += ["-f", str(im)]
    cmd.append(prompt)
    env = os.environ.copy()
    env.setdefault("HOME", "/root")
    try:
        p = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env)
        out, err = await asyncio.wait_for(p.communicate(), timeout=timeout)
        text = (out or b"").decode("utf-8", "ignore").strip()
        errtxt = (err or b"").decode("utf-8", "ignore").strip()
        return {"ok": p.returncode == 0, "text": text, "error": None if p.returncode == 0 else (errtxt or text)[-2000:]}
    except asyncio.TimeoutError:
        try: p.kill()
        except Exception: pass
        return {"ok": False, "text": "", "error": "ai_timeout"}
    except Exception as e:
        return {"ok": False, "text": "", "error": str(e)}

def extract_price_text(text: str) -> str:
    if not text:
        return ""
    tr = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    s = text.translate(tr)
    m = re.search(r"([0-9][0-9,\.،٬\s]{2,})\s*(هزار|میلیون)?\s*(تومان|تومن|ریال)", s)
    return m.group(0).strip() if m else ""

async def torob_search(q: str) -> tuple[list, dict]:
    out, meta = [], {"source": "torob", "ok": False}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "fa-IR,fa;q=0.9",
        "Referer": "https://torob.com/",
    }
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers=headers) as c:
            r = await c.get("https://api.torob.com/v4/base-product/search/", params={"q": q, "page": 0, "size": 20})
        meta["status"] = r.status_code
        if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
            data = r.json()
            meta["ok"] = True
            for it in (data.get("results") or [])[:20]:
                name = it.get("name1") or it.get("name2") or ""
                try:
                    pv = int(it.get("price")) if it.get("price") not in (None, "") else 0
                except Exception:
                    pv = 0
                if pv >= 1_000_000_000:
                    pv //= 10
                key = it.get("random_key") or ""
                url = it.get("web_client_absolute_url") or ""
                if url.startswith("//"):
                    url = "https:" + url
                elif url.startswith("/"):
                    url = "https://torob.com" + url
                elif not url.startswith("http") and key:
                    url = f"https://torob.com/p/{key}/"
                elif not url and key:
                    url = f"https://torob.com/p/{key}/"
                shop = it.get("shop_text") or ""
                snip = (shop + " | " + (it.get("name2") or "")).strip(" |")
                out.append({
                    "source": "ترب | Torob", "title": name,
                    "price_toman": pv or None,
                    "price_text": (f"{pv:,} تومان" if pv else ""),
                    "url": url, "image_url": it.get("image_url") or "",
                    "snippet": snip, "fetched_at": now_iso(),
                })
        elif r.status_code == 490 or "ربات" in (r.text or "")[:1000]:
            meta["error"] = "torob_captcha"
        else:
            meta["error"] = f"http_{r.status_code}"
    except Exception as e:
        meta["error"] = str(e)[:160]
    return out, meta

async def worker_search(q: str) -> tuple[list, dict]:
    if not VPN_URL:
        return [], {"ok": False, "error": "VPN_WORKER_URL not set"}
    try:
        async with httpx.AsyncClient(timeout=40) as c:
            r = await c.get(VPN_URL + "/search", params={"q": q, "with_images": 1}, headers={"X-Kala-Token": VPN_TOKEN})
        if r.status_code != 200:
            return [], {"ok": False, "status": r.status_code, "error": (r.text or "")[:200]}
        d = r.json()
        res = []
        for it in (d.get("results") or []):
            snip = it.get("snippet") or ""
            ptxt = it.get("price_text") or extract_price_text(it.get("title", "") + " " + snip)
            res.append({
                "source": it.get("source") or "خارجی / VPN", "title": it.get("title") or "",
                "price_toman": it.get("price_toman"), "price_text": ptxt,
                "url": it.get("url") or "", "image_url": it.get("image_url") or "",
                "snippet": snip, "fetched_at": it.get("fetched_at") or now_iso(),
            })
        return res, {"ok": True, "images": d.get("images") or [], "meta": d.get("meta") or {}}
    except Exception as e:
        return [], {"ok": False, "error": str(e)[:200]}

@app.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))

@app.get("/manifest.json")
async def manifest():
    return JSONResponse({"name": "قیمت‌یاب | GheymatYab", "short_name": "قیمت‌یاب", "start_url": "/", "display": "standalone", "background_color": "#0f172a", "theme_color": "#0f172a", "dir": "rtl", "lang": "fa"})

@app.get("/health")
async def health():
    return {"ok": True, "service": "gheymatyab", "model": MODEL, "opencode": bool(shutil.which("opencode") or os.path.exists(OC_BIN)), "vpn_worker_configured": bool(VPN_URL), "db": str(DB), "time": now_iso()}

@app.post("/api/ai/probe")
async def ai_probe():
    res = await run_oc("Reply with exactly: OK", timeout=120)
    return {"ok": res["ok"], "text": res["text"][:300], "error": (res["error"] or "")[:400]}

@app.post("/api/ai/chat")
async def ai_chat(prompt: str = Form(...)):
    res = await run_oc(prompt, timeout=180)
    return {"ok": res["ok"], "text": res["text"], "error": res["error"]}

@app.post("/api/search")
async def api_search(query: str = Form(""), image: Optional[UploadFile] = File(None)):
    t0 = time.time()
    q = (query or "").strip()
    img_rel = None
    img_path = None
    ident = None
    notes = []

    if image is not None and image.filename:
        raw = await image.read()
        if raw:
            ext = Path(image.filename).suffix.lower()
            if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
                ext = ".jpg"
            fn = f"{int(time.time())}_{hashlib.md5(raw).hexdigest()[:8]}{ext}"
            img_path = UPLOAD_DIR / fn
            img_path.write_bytes(raw)
            img_rel = f"/uploads/{fn}"
            res = await run_oc(IDENTIFY_PROMPT, [img_path], timeout=180)
            if res.get("ok"):
                data = parse_json_obj(res.get("text", ""))
                if data and data.get("name"):
                    ident = data
                    if not q:
                        q = " ".join([str(data.get("brand") or "").strip(), str(data.get("name") or "").strip()]).strip()
                else:
                    notes.append("ai_unrecognized")
            else:
                notes.append("ai_unavailable")
                if res.get("error"):
                    notes.append(str(res["error"])[:300])

    if not q and not img_rel:
        raise HTTPException(status_code=400, detail="نام محصول یا عکس لازم است")

    if not q:
        result = {
            "ok": True, "query": "", "product": ident, "image_url": img_rel,
            "need_clarification": True, "notes": notes, "warnings": [],
            "offers": [], "images": [], "elapsed_ms": int((time.time() - t0) * 1000), "updated_at": now_iso(),
        }
        return JSONResponse(result)

    offers = []
    warnings = []
    tor, tmeta = await torob_search(q)
    offers += tor
    if not tmeta.get("ok"):
        warnings.append("torob:" + str(tmeta.get("error")))
    wr, wmeta = await worker_search(q)
    offers += wr
    if not wmeta.get("ok"):
        warnings.append("vpn:" + str(wmeta.get("error")))

    profile = _query_profile(q)
    seen, kept, filtered_out = set(), [], 0
    for o in offers:
        u = o.get("url") or ""
        if not u or u in seen:
            continue
        seen.add(u)
        rel = _relevance(profile, o.get("title") or "", o.get("snippet") or "")
        if rel is None:
            filtered_out += 1
            continue
        o["_rel"] = rel
        kept.append(o)
    kept.sort(key=lambda x: (
        -float(x.get("_rel") or 0),
        0 if (x.get("price_toman") or x.get("price_text")) else 1,
    ))
    final = []
    for o in kept:
        o.pop("_rel", None)
        final.append(o)

    need_clarification = bool(img_rel and not ident)
    result = {
        "ok": True, "query": q, "product": ident, "image_url": img_rel,
        "need_clarification": need_clarification, "notes": notes, "warnings": warnings,
        "offers": final[:60], "images": (wmeta.get("images") or [])[:12],
        "filtered_out": filtered_out,
        "elapsed_ms": int((time.time() - t0) * 1000), "updated_at": now_iso(),
    }
    con = db()
    cur = con.execute(
        "INSERT INTO searches(query, product_name, brand, image_url, created_at, result_json) VALUES(?,?,?,?,?,?)",
        (q, (ident or {}).get("name"), (ident or {}).get("brand"), img_rel, now_iso(), json.dumps(result, ensure_ascii=False)),
    )
    sid = cur.lastrowid
    for o in final:
        con.execute(
            "INSERT INTO offers(search_id,source,title,price_toman,price_text,url,image_url,snippet,fetched_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (sid, o.get("source"), o.get("title"), o.get("price_toman"), o.get("price_text"), o.get("url"), o.get("image_url"), o.get("snippet"), o.get("fetched_at")),
        )
    con.commit(); con.close()
    result["search_id"] = sid
    return JSONResponse(result)

@app.get("/api/history")
async def api_history():
    con = db()
    rows = con.execute("SELECT id, query, product_name, image_url, created_at FROM searches ORDER BY id DESC LIMIT 20").fetchall()
    con.close()
    return {"ok": True, "items": [dict(r) for r in rows]}
