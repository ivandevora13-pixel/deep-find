# DeepFind

**Search until it finds exactly what you asked for — not just a page that ranks well.**

DeepFind is a local Python app that turns one query into a multi-round hunt across the open web. It fans out to web, source code, Q&A, package, book and video sources, scores what comes back, then **opens the most promising pages and checks the actual text**. If you demand an exact phrase, it keeps searching round after round until that phrase is verified — or the time budget runs out.

No API keys. Free accounts. Nothing runs in the cloud except the public search requests your machine sends.

```
C:\Users\ivand\DeepFind> run.bat
```

Then the app opens at **http://127.0.0.1:7860**. Create an account on first visit, then sign in from any browser.

---

## Quick start

**Requirements:** Windows (works on macOS/Linux too), Python 3.10+.

1. Double-click `run.bat`.
   - First run creates `.venv` and installs Flask, requests and BeautifulSoup.
   - Later runs start instantly.
2. The browser opens at `http://127.0.0.1:7860`.
3. Type what you want, pick a mode, hit **Deep search**.

Manual start:

```bat
python -m pip install -r requirements.txt
python app.py
```

Optional environment variables:

| Variable | Effect |
| --- | --- |
| `PORT` | Server port (default `7860`) |
| `HOST` | Bind address (default `127.0.0.1`; use `0.0.0.0` in a container) |
| `DEEPFIND_NO_BROWSER=1` | Don't auto-open the browser |
| `DEEPFIND_DEBUG=1` | Flask debug mode |
| `DEEPFIND_DB` | SQLite database path (default `deepfind.db` next to `app.py`) |
| `DEEPFIND_SIGNUP_DISABLED=1` | Close self-service registration (existing accounts still work) |
| `DEEPFIND_SIGNUP_LIMIT` | Sign-ups per IP per hour (default `5`) |
| `DEEPFIND_SECRET` | Signs session cookies; set a long random value for persistence |
| `DEEPFIND_COOKIE_SECURE=1` | Send cookies over HTTPS only (set on public hosting) |
| `DEEPFIND_TRUST_PROXY=1` | Read `CF-Connecting-IP` / `X-Forwarded-For` for per-client limits |
| `DEEPFIND_SEARCH_LIMIT` | Searches per user per 10 minutes (default `10`) |
| `DEEPFIND_LOGIN_LIMIT` | Login attempts per IP per 10 minutes (default `8`) |
| `DEEPFIND_MAX_ACTIVE` | Simultaneous searches per user (default `2`) |
| `DEEPFIND_POLL_LIMIT` | Job polls per user per 5 minutes (default `1500`) |

---

## Accounts and rate limits

**Accounts are required.** Anyone can create one from the sign-in page — no invite, no shared password. Passwords are hashed with Werkzeug (PBKDF2). Accounts live in a local SQLite database (`deepfind.db` by default) that persists across restarts.

Public routes (no sign-in needed) are `/login`, `/signup`, `/api/health` and static assets. Everything else redirects to sign-in, and API calls return `401`.

```powershell
$env:DEEPFIND_SECRET="a-long-random-string"
$env:DEEPFIND_COOKIE_SECURE="1"
$env:DEEPFIND_TRUST_PROXY="1"
run.bat
```

To run a private instance where only people you invite can join, create their accounts, then set `DEEPFIND_SIGNUP_DISABLED=1`. Existing accounts keep working; the sign-up form shows "Registration is closed".

Built-in limits are in-memory and reset on restart:

- Search starts: `10` per user per 10 minutes, plus `2` active searches per user.
- Login attempts: `8` per IP per 10 minutes.
- Sign-ups: `5` per IP per hour.
- Job polling: `1500` per user per 5 minutes.
- Health checks: `300` per IP per minute.

Search and poll limits key by account, so users behind the same network don't block each other. Login and sign-up limits key by IP to slow brute force. Each search job belongs to its owner; polling another user's job returns `404`.

Behind Render or Cloudflare Tunnel, set `DEEPFIND_TRUST_PROXY=1` so limits use the real client IP. Without a reverse proxy, leave it off — forwarded headers are spoofable when the app is directly exposed. Because the limiter and job store live in process memory, run a single Gunicorn worker.

Sessions last 30 days, are `HttpOnly` and `SameSite=Lax`. Set `DEEPFIND_SECRET` to a long random value in production so restarts don't invalidate every session.

**Current limits of the account system:** no email verification, no password reset, and no account deletion yet. Choose a password you can remember, or ask the operator to reset the database. On free hosting with an ephemeral disk, accounts reset when the instance restarts — mount a volume or use a real database for permanence.

---

## How it works

Each search is a small investigation, not a single API call:

1. **Understand the query** — extracts key terms, quoted phrases, site filters, and detects intent (code, Q&A, packages, books, media, web).
2. **Fan out** — queries every relevant source in parallel, then normalizes and de-duplicates URLs.
3. **Score** — title, snippet, URL, phrase hits, source type, trust and structured signals (stars, answers, points) produce a 0–100 confidence.
4. **Verify** — opens the top unseen candidate pages, extracts readable text, and recomputes confidence against what the page *actually says*. All search terms present is strong evidence; a verbatim phrase is an exact match.
5. **Repeat** — round 2 and 3 broaden the query and paginate deeper. It stops early only when the exact phrase is found, a result covers every term, or confidence is very high.
6. **Rank honestly** — exact matches first, then confidence. Verified-but-irrelevant pages never outrank a genuinely better result.

The **Live search log** shows what each source returned, what failed, and which pages were opened.

### Exact phrase mode

Type `"a phrase in quotes"` anywhere in the query, or flip **Exact phrase** on in the UI. With the switch on, the whole query becomes the phrase to verify. The search continues until the phrase is found verbatim on a page, or the round/time budget ends. The result banner tells you which happened — it will never pretend a near match is exact.

Format words (`hardcover`, `paperback`, `first edition`, `price`, `used`, …) are treated as **specs**, not as required page text. They help sources find the item, but they don't poison the match score.

---

## Sources (all keyless)

| Source | What it adds | Type |
| --- | --- | --- |
| Bing | Broad web results, paginated across rounds | HTML |
| Wikipedia | Reference / entity context | API |
| GitHub | Repositories with stars and language | API |
| grep.app | Actual code lines across public repos | API |
| Stack Overflow | Accepted answers and troubleshooting | API |
| Hacker News | Practitioner discussion and launches | API |
| npm | JavaScript packages | API |
| Open Library | Books, authors and editions | API |
| YouTube | Tutorials, talks, documentaries | HTML |

Each source fails independently. If one is rate-limited or blocked, the search logs it and continues with the rest.

---

## Modes

| Mode | Best for |
| --- | --- |
| **Auto** | Detects intent from the query |
| **Web** | General research, entities, discussions, videos |
| **Code** | Repos, source snippets, errors, implementations |
| **Q&A** | "How do I…", "why does…", troubleshooting |
| **Packages** | npm packages and GitHub projects |
| **Media** | Video, film, music, books |

**Advanced** adds site allow/deny lists, 1–5 rounds, and a 20–100 second budget. More rounds = broader recall; the budget is a hard ceiling.

---

## Tips for better results

- Put the **thing** first: `wh-1000xm5 firmware update download`, not `I need help with my headphones`.
- Use quotes for code strings, error messages, names or exact titles.
- Use **Code** mode for a function name or file extension (`.py`, `.ts`, `Dockerfile`).
- Use site filters when you know the ecosystem: `Only these sites = github.com, docs.python.org`.
- If the verdict says "Closest matches", hit **Search deeper** to double the rounds and budget.

---

## Project layout

```
DeepFind/
├─ app.py                  Flask server, accounts, rate limits, job queue, JSON API
├─ run.bat                 One-click launcher (venv + server)
├─ Dockerfile              Production container image
├─ gunicorn.conf.py        Single-worker Gunicorn config
├─ render.yaml             Render Blueprint (Starter + persistent disk)
├─ fly.toml                Fly.io config (one machine + volume)
├─ Procfile                Gunicorn start command for free hosting
├─ DEPLOY.md               Step-by-step public hosting guide
├─ requirements.txt
├─ deepfind.db             SQLite accounts database (created on first run)
├─ deepfind/
│  ├─ engines.py           Keyless search backends + result model
│  ├─ fetcher.py           Page download and readable-text extraction
│  ├─ scoring.py           Confidence scoring + exact verification
│  ├─ search.py            Rounds, query expansion, orchestration
│  └─ textutil.py          Tokens, phrases, URL normalization
├─ templates/index.html    Search UI
├─ templates/login.html    Sign in / sign up
└─ static/
   ├─ style.css             Winter field-instrument design system
   ├─ app.js                Search UI, polling, result rendering
   ├─ snow.js               Canvas snowfall (falls back off for reduced motion)
   ├─ fonts.css             Local @font-face rules
   └─ fonts/                Bundled woff2 files (works offline)
```

The interface is deliberately offline-friendly: fonts are bundled, the snowfall is a local canvas, and no UI assets are fetched from a CDN.

Page routes: `/`, `/login`, `/signup`, `/logout`. API endpoints: `POST /api/search`, `GET /api/job/<id>`, `GET /api/health`.

---

## Make it a public website

For a real public site with accounts that survive restarts, use a container
host with a persistent disk. Full step-by-step instructions, including
custom domains and troubleshooting, are in **[DEPLOY.md](DEPLOY.md)**.

| Path | Cost | Accounts persist? |
| --- | --- | --- |
| Render + persistent disk (recommended) | ~$7/month | Yes |
| Google Compute Engine VM (free-tier eligible) | $0–10/month | Yes |
| Fly.io + volume | ~$2–5/month | Yes |
| Render free | Free | No — resets on restart |
| Cloudflare Tunnel from this PC | Free | Yes while the PC stays on |

The repository already includes `Dockerfile`, `gunicorn.conf.py`,
`render.yaml`, and `fly.toml`, so Render and Fly can deploy it without extra
configuration. Static hosts (Netlify, Vercel, GitHub Pages) will not work:
DeepFind needs one long-running process, a writable SQLite file, and outbound
HTTP for the keyless sources.

Keep exactly **one instance**. Search jobs and rate-limit counters live in
process memory, so a second instance would make polling miss jobs. A single
region is reachable worldwide; multiple regions would require moving jobs to
Redis and accounts to Postgres.

For a quick free demo from your own PC:

1. Install `cloudflared` (`winget install --id Cloudflare.cloudflared`).
2. Run `run.bat`.
3. In a second terminal: `cloudflared tunnel --url http://127.0.0.1:7860`.
4. Share the printed `https://….trycloudflare.com` URL.

The PC must stay on and the URL changes each run.

---

## Honest limits

- **No keys means public endpoints.** Bing and YouTube are parsed from their public HTML, so they can rate-limit or change markup. Specialized APIs have their own quotas (GitHub search is ~10 requests/minute unauthenticated).
- **"Exact" means the text is on the page**, not that the item is in stock, affordable, legal in your region, or the right edition. Format specs are used as search hints, not physical guarantees.
- **Some sites block automated fetching** (Cloudflare, logins, paywalls). The result still appears, just marked unverified.
- **The web is not complete.** DeepFind reaches a broad set of public indexes, not every page on the internet.
- **Datacenter IPs can be rate-limited.** Hosted deployments may get thinner results from Bing or other sources than a home connection.
- Queries and page requests leave the server to the listed public services. There is no telemetry. Accounts and their hashed passwords stay in the SQLite database.

---

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `python` not found | Install Python 3.10+ and tick "Add to PATH" |
| Port 7860 busy | `set PORT=7861 && run.bat` |
| "No results came back" | Sources may be rate-limiting; wait a minute or shorten the query |
| Everything unverified | That site blocks bots; try another mode or add a site filter |
| Slow first search | Cold DNS/TLS plus page verification; later searches are faster |

---

Built as a local-first research tool. Use it to find things, not to hammer public services.
