# قیمت‌یاب | GheymatYab (Kala Finder)

موتور جستجوی هوشمند قیمت محصول: عکس بگیر یا اسم بگو → هوش مصنوعی محصول را می‌شناسد → در منابع ایرانی (ترب/دیجی‌کالا/…) و منابع خارجی/فیلتر (گوگل، اینستاگرام، …) جستجو می‌کند → قیمت، لینک خرید و زمان آخرین بروزرسانی را در پنل وب/PWA نشان می‌دهد.

## Architecture
- **App container (Haio / Iran):** FastAPI (`app/main.py`) + SQLite main DB (`/data/kala.db`) + panel/PWA (`static/index.html`) + OpenCode CLI 2.6.6 (`opencode-go/deepseek-v4.1-flash`).
- **VPN worker (foreign server 45.59.122.116):** `vpn-worker/worker.py` — Bing web/images, Instagram (Bing site: search + embed caption price extraction), optional Google via SerpAPI. Protected by `X-Kala-Token`.
- **DNS:** `gheymatyab.haiocloud.com` → `94.182.94.3` (Cloudflare DNS only / grey cloud).

## Env
| var | meaning |
|---|---|
| `OPENCODE_API_KEY` | OpenCode Go key (used by OpenCode CLI) |
| `KALA_MODEL` | default `opencode-go/deepseek-v4.1-flash` |
| `DB_PATH` | default `/data/kala.db` |
| `VPN_WORKER_URL` | e.g. `http://45.59.122.116:18080` |
| `VPN_WORKER_TOKEN` | shared token for worker auth |
| `SERPAPI_KEY` | optional Google via SerpAPI (worker) |

## Endpoints
- `GET /` — panel/PWA (camera capture + gallery + text)
- `GET /health` — health/model/opencode/worker flags
- `POST /api/search` — multipart `query`, optional `image`
- `GET /api/history` — recent searches
- `POST /api/ai/probe`, `POST /api/ai/chat` — AI debug

## VPN worker deploy
```bash
export VPN_WORKER_TOKEN='...'
/opt/kala-finder/venv/bin/uvicorn worker:app --host 0.0.0.0 --port 18080
```

## Android
`android/` is reserved for the Kotlin + Jetpack Compose + CameraX client (next phase).
