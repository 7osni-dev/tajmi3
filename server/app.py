"""tajmi3 sync server: Google sign-in + one JSON blob per user (SQLite)."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from collections import deque
from contextlib import closing
from pathlib import Path

import requests
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

BASE = Path(__file__).resolve().parent
DB_PATH = os.environ.get("TAJMI3_DB", str(BASE / "data" / "tajmi3.db"))
CLIENT_IDS = [c.strip() for c in os.environ.get("GOOGLE_CLIENT_ID", "").split(",") if c.strip()]
ALLOWED = {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}
# Developer mode: which signed-in accounts see it and may read the totals (GET /stats). EMPTY = nobody.
# The list lives only in .env on the server, never in the app or the repository.
DEV_EMAILS = {e.strip().lower() for e in os.environ.get("DEV_EMAILS", "").split(",") if e.strip()}
SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "60"))
MAX_BYTES = int(os.environ.get("MAX_BYTES", str(15 * 1024 * 1024)))  # per user data
MAX_USERS = int(os.environ.get("MAX_USERS", "1000"))
# Who may create a new account: "open" = any Google account, "closed" = only people who already have one.
# ALLOWED_EMAILS, when set, is stricter than both: only those emails get in at all.
SIGNUP = os.environ.get("SIGNUP", "open").strip().lower()
if SIGNUP not in ("open", "closed"):
    raise SystemExit(f"SIGNUP must be open or closed, not {SIGNUP!r}")

# Pages that may call this server from a browser: the Android app, the Windows app (a local file, whose
# origin is the word "null") and the Chrome extension (fixed id).
DEFAULT_ORIGINS = "https://appassets.androidplatform.net,null,chrome-extension://mpjgcngmgfnjngoihfcknbhaionkkcji"
ORIGINS = [o.strip() for o in (os.environ.get("ALLOWED_ORIGINS") or DEFAULT_ORIGINS).split(",") if o.strip()]

# tajmi3 AI: the provider key stays here, the apps only ever see the answer
AI_KEY = os.environ.get("AI_KEY", "").strip()
AI_USER_DAILY = int(os.environ.get("AI_USER_DAILY", "40"))     # questions per account per day
AI_TOTAL_DAILY = int(os.environ.get("AI_TOTAL_DAILY", "800"))  # questions per day for everyone together
AI_MAX_CHARS = 60_000
AI_PROVIDERS = {
    "gsk_": ("https://api.groq.com/openai/v1/chat/completions",
             ["qwen/qwen3.8-27b", "openai/gpt-oss-120b", "openai/gpt-oss-20b"]),
    "sk-or-": ("https://openrouter.ai/api/v1/chat/completions",
               ["z-ai/glm-5.3:free", "openrouter/free", "google/gemma-4-31b-it:free"]),
}

SECRET_FILE = Path(os.environ.get("TAJMI3_SECRET_FILE", str(BASE / "data" / "session.key")))


def _load_secret() -> bytes:
    SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not SECRET_FILE.exists():
        SECRET_FILE.write_text(secrets.token_hex(32))
        try:
            SECRET_FILE.chmod(0o600)
        except OSError:
            pass
    return SECRET_FILE.read_text().strip().encode()


SECRET = _load_secret()


def db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init_db():
    with closing(db()) as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
              sub TEXT PRIMARY KEY, email TEXT, name TEXT, picture TEXT,
              created INTEGER, last_login INTEGER);
            CREATE TABLE IF NOT EXISTS blobs(
              sub TEXT PRIMARY KEY, data TEXT, ts INTEGER, updated INTEGER,
              rev INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS ai_use(
              day TEXT, sub TEXT, n INTEGER, PRIMARY KEY(day, sub));
            """
        )
        # databases made before rev existed
        if "rev" not in [c["name"] for c in con.execute("PRAGMA table_info(blobs)")]:
            con.execute("ALTER TABLE blobs ADD COLUMN rev INTEGER NOT NULL DEFAULT 1")
        con.commit()


init_db()


# ---------- Google ID token verification ----------
def verify_google(id_token_str: str) -> dict:
    """Verify signature (Google public keys), issuer, expiry and audience."""
    from google.auth.transport import requests as greq
    from google.oauth2 import id_token

    if not CLIENT_IDS:
        raise HTTPException(500, "GOOGLE_CLIENT_ID is not configured")
    try:
        info = id_token.verify_oauth2_token(id_token_str, greq.Request(), audience=None)
    except Exception:  # bad signature, expired, wrong issuer...
        raise HTTPException(401, "invalid token")
    if info.get("aud") not in CLIENT_IDS:
        raise HTTPException(401, "token audience mismatch")
    if info.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise HTTPException(401, "bad issuer")
    if not info.get("email_verified"):
        raise HTTPException(401, "email not verified")
    return info


# ---------- our own signed session token ----------
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(sub: str) -> str:
    payload = _b64(json.dumps({"sub": sub, "exp": int(time.time()) + SESSION_DAYS * 86400}).encode())
    sig = _b64(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def read_token(token: str) -> str:
    try:
        payload, sig = token.split(".")
        good = _b64(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            raise ValueError
        d = json.loads(_unb64(payload))
        if d["exp"] < time.time():
            raise ValueError
        return d["sub"]
    except Exception:
        raise HTTPException(401, "invalid session")


# When each account last talked to the server, for the "in the app lately" total. Kept in memory only: it is
# never written to disk and is empty again after a restart.
SEEN: dict[str, float] = {}
STARTED = time.time()


def current_user(authorization: str | None) -> sqlite3.Row:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing token")
    sub = read_token(authorization[7:].strip())
    with closing(db()) as con:
        u = con.execute("SELECT * FROM users WHERE sub=?", (sub,)).fetchone()
    if not u:
        raise HTTPException(401, "unknown user")
    if ALLOWED and (u["email"] or "").lower() not in ALLOWED:
        raise HTTPException(403, "email not allowed")
    SEEN[sub] = time.time()
    return u


def is_dev(email: str | None) -> bool:
    return (email or "").lower() in DEV_EMAILS


def peer_secret(sub: str) -> str:
    """Per-account secret for the backup sync between a person's own devices while this server is off.

    Only a device that has signed in here gets it, so knowing someone's email or Google id is not enough
    to read or fake their device-to-device copies."""
    return _b64(hmac.new(SECRET, b"peer|" + sub.encode(), hashlib.sha256).digest())


# ---------- limits ----------
class RateLimit:
    """At most `n` calls per `per` seconds for each key, kept in memory (the server is one process)."""

    def __init__(self, n: int, per: int):
        self.n, self.per, self.hits, self.lock = n, per, {}, threading.Lock()

    def check(self, key: str):
        now = time.monotonic()
        with self.lock:
            if len(self.hits) > 10_000:
                self.hits = {k: q for k, q in self.hits.items() if q and q[-1] > now - self.per}
            q = self.hits.setdefault(key, deque())
            while q and q[0] <= now - self.per:
                q.popleft()
            if len(q) >= self.n:
                wait = int(q[0] + self.per - now) + 1
                raise HTTPException(429, "too many requests", headers={"Retry-After": str(wait)})
            q.append(now)


LOGIN_LIMIT = RateLimit(20, 300)   # per address
SYNC_LIMIT = RateLimit(120, 60)    # per account
AI_LIMIT = RateLimit(6, 60)        # per account
STATS_LIMIT = RateLimit(30, 60)    # per account


def client_ip(request: Request) -> str:
    # uvicorn already replaced this with the visitor's address from Tailscale (X-Forwarded-For via 127.0.0.1)
    return request.client.host if request.client else "?"


async def read_json(request: Request, limit: int) -> dict:
    """Body as a JSON object, refusing it as soon as it passes `limit` bytes."""
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > limit:
        raise HTTPException(413, "too large")
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > limit:
            raise HTTPException(413, "too large")
    try:
        body = json.loads(bytes(raw))
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(400, "bad body")
    return body


# ---------- app ----------
app = FastAPI(title="tajmi3", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Authorization", "Content-Type"],
    max_age=3600,
)


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/auth/google")
async def auth_google(request: Request):
    LOGIN_LIMIT.check(client_ip(request))
    body = await read_json(request, 16 * 1024)
    # fetches Google's public keys over the network: keep it off the event loop
    info = await run_in_threadpool(verify_google, str(body.get("id_token", "")))
    email = (info.get("email") or "").lower()
    if ALLOWED and email not in ALLOWED:
        raise HTTPException(403, "email not allowed")
    now = int(time.time())
    with closing(db()) as con:
        known = con.execute("SELECT 1 FROM users WHERE sub=?", (info["sub"],)).fetchone()
        if not known and not ALLOWED and SIGNUP == "closed":
            raise HTTPException(403, "registration is closed")
        if not known and con.execute("SELECT COUNT(*) FROM users").fetchone()[0] >= MAX_USERS:
            raise HTTPException(503, "registration is full")
        con.execute(
            """INSERT INTO users(sub,email,name,picture,created,last_login) VALUES(?,?,?,?,?,?)
               ON CONFLICT(sub) DO UPDATE SET email=excluded.email,name=excluded.name,
               picture=excluded.picture,last_login=excluded.last_login""",
            (info["sub"], email, info.get("name") or email, info.get("picture") or "", now, now),
        )
        con.commit()
    return {
        "token": make_token(info["sub"]),
        "peer": peer_secret(info["sub"]),
        "user": {"email": email, "name": info.get("name") or email, "picture": info.get("picture") or ""},
        "dev": is_dev(email),
    }


@app.get("/me")
def me(authorization: str | None = Header(default=None)):
    u = current_user(authorization)
    # sub: the Google account id; the app uses it for the backup sync between devices while the server is off
    return {"email": u["email"], "name": u["name"], "picture": u["picture"], "sub": u["sub"],
            "peer": peer_secret(u["sub"]), "dev": is_dev(u["email"])}


# Every saved copy has a revision number. A client sends back, as "base", the revision it started from; if
# another device saved in between, the numbers differ and the write is refused (409) so the client can fetch,
# merge and try again. Nothing is overwritten unseen, and the devices' clocks do not decide who wins.
@app.get("/sync")
def get_sync(authorization: str | None = Header(default=None)):
    u = current_user(authorization)
    SYNC_LIMIT.check(u["sub"])
    with closing(db()) as con:
        r = con.execute("SELECT data, ts, rev FROM blobs WHERE sub=?", (u["sub"],)).fetchone()
    if not r:
        return {"data": None, "ts": 0, "rev": 0}
    return {"data": r["data"], "ts": r["ts"], "rev": r["rev"]}


@app.put("/sync")
async def put_sync(request: Request, authorization: str | None = Header(default=None)):
    u = current_user(authorization)
    SYNC_LIMIT.check(u["sub"])
    body = await read_json(request, MAX_BYTES + 1024)
    try:
        data, ts = body["data"], int(body["ts"])
        base = None if body.get("base") is None else int(body["base"])
        if not isinstance(data, str):
            raise ValueError
        json.loads(data)  # must itself be valid JSON
    except Exception:
        raise HTTPException(400, "bad body")
    return await run_in_threadpool(save_blob, u["sub"], data, ts, base)


def save_blob(sub: str, data: str, ts: int, base: int | None):
    with closing(db()) as con:
        con.execute("BEGIN IMMEDIATE")  # check and write as one step, even with two devices at once
        r = con.execute("SELECT data, ts, rev FROM blobs WHERE sub=?", (sub,)).fetchone()
        have = r["rev"] if r else 0
        if base is not None:
            stale = base != have
        else:  # apps from before revisions: only the time is known, and a tie counts as a conflict
            stale = bool(r) and r["ts"] >= ts
        if stale:
            if r and r["data"] == data and (base is not None or r["ts"] == ts):
                return {"ok": True, "ts": r["ts"], "rev": have}  # the same copy again: the first answer got lost
            return JSONResponse(
                {"ok": False, "conflict": True, "ts": r["ts"] if r else 0, "rev": have}, status_code=409
            )
        if r:
            ts = max(ts, r["ts"] + 1)  # always newer than the copy it replaces, even if this device's clock is slow
        con.execute(
            """INSERT INTO blobs(sub,data,ts,updated,rev) VALUES(?,?,?,?,?)
               ON CONFLICT(sub) DO UPDATE SET data=excluded.data,ts=excluded.ts,updated=excluded.updated,
               rev=excluded.rev""",
            (sub, data, ts, int(time.time()), have + 1),
        )
        con.commit()
    return {"ok": True, "ts": ts, "rev": have + 1}


# ---------- totals for developer mode ----------
# Numbers only: no names, emails, ids, page names or amounts of money leave this function. It counts what the
# server already has, so people who use the app without signing in are not in it.
KINDS = ("item", "car", "trip")
COUNTS: dict[str, tuple[int, dict]] = {}  # account -> (revision, its counts), so only changed copies are read again
COUNTS_LOCK = threading.Lock()


def count_blob(data: str) -> dict:
    n = {"pages": 0, "tx": 0, "done": 0, "item": 0, "car": 0, "trip": 0}
    try:
        pages = json.loads(data).get("pages")
    except (ValueError, AttributeError):
        return n
    for g in pages if isinstance(pages, list) else []:
        if not isinstance(g, dict):
            continue
        p = g.get("p") if isinstance(g.get("p"), dict) else {}
        tx = [t for t in g["tx"] if isinstance(t, dict)] if isinstance(g.get("tx"), list) else []
        kind = p.get("kind")
        n["pages"] += 1
        n["tx"] += len(tx)
        n[kind if kind in KINDS else "item"] += 1
        try:
            price = float(p.get("price") or 0)
            if price > 0 and sum(float(t.get("a") or 0) for t in tx) + 0.005 >= price:
                n["done"] += 1
        except (TypeError, ValueError):
            pass
    return n


def totals() -> dict:
    now = int(time.time())
    out = {"pages": 0, "tx": 0, "done": 0, "item": 0, "car": 0, "trip": 0}
    with COUNTS_LOCK, closing(db()) as con:
        def one(sql, *a):
            return con.execute(sql, a).fetchone()[0]

        revs = {r["sub"]: r["rev"] for r in con.execute("SELECT sub, rev FROM blobs")}
        for sub in [s for s in COUNTS if s not in revs]:
            del COUNTS[sub]
        for sub, rev in revs.items():
            if sub not in COUNTS or COUNTS[sub][0] != rev:
                r = con.execute("SELECT data, rev FROM blobs WHERE sub=?", (sub,)).fetchone()
                if r:
                    COUNTS[sub] = (r["rev"], count_blob(r["data"]))
        for _, n in COUNTS.values():
            for k in out:
                out[k] += n[k]
        users = {
            "total": one("SELECT COUNT(*) FROM users"),
            "new7": one("SELECT COUNT(*) FROM users WHERE created>=?", now - 7 * 86400),
            "synced": len(revs),
            "saved7": one("SELECT COUNT(*) FROM blobs WHERE updated>=?", now - 7 * 86400),
            "saved30": one("SELECT COUNT(*) FROM blobs WHERE updated>=?", now - 30 * 86400),
        }
    seen = list(SEEN.values())
    users["now"] = sum(t >= now - 15 * 60 for t in seen)
    users["day"] = sum(t >= now - 86400 for t in seen)
    return {"users": users, "data": out, "up": int(now - STARTED), "at": now}


@app.get("/stats")
def stats(authorization: str | None = Header(default=None)):
    u = current_user(authorization)
    if not is_dev(u["email"]):
        raise HTTPException(403, "not a developer account")
    STATS_LIMIT.check(u["sub"])
    return totals()


# ---------- tajmi3 AI ----------
def ai_count(sub: str):
    """Count one question, or refuse it when today's limit is reached."""
    day = time.strftime("%Y-%m-%d")
    with closing(db()) as con:
        con.execute("BEGIN IMMEDIATE")
        con.execute("DELETE FROM ai_use WHERE day<>?", (day,))
        mine = con.execute("SELECT n FROM ai_use WHERE day=? AND sub=?", (day, sub)).fetchone()
        total = con.execute("SELECT COALESCE(SUM(n),0) FROM ai_use WHERE day=?", (day,)).fetchone()[0]
        if (mine and mine["n"] >= AI_USER_DAILY) or total >= AI_TOTAL_DAILY:
            raise HTTPException(429, "daily limit")
        con.execute(
            "INSERT INTO ai_use(day,sub,n) VALUES(?,?,1) ON CONFLICT(day,sub) DO UPDATE SET n=n+1", (day, sub)
        )
        con.commit()


def ai_ask(messages: list[dict]) -> str:
    url, models = next((v for k, v in AI_PROVIDERS.items() if AI_KEY.startswith(k)), (None, []))
    if not url:
        raise HTTPException(503, "ai is not configured")
    status = 0
    for model in models:
        try:
            r = requests.post(
                url,
                headers={"Authorization": "Bearer " + AI_KEY},
                json={"model": model, "messages": messages, "temperature": 0.4, "max_tokens": 4000},
                timeout=(10, 40),
            )
            status = r.status_code
            if status in (401, 403):
                break  # the key itself is refused: another model will not help
            if status == 200:
                text = r.json()["choices"][0]["message"]["content"]
                if text:
                    return text
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
            status = 0
    print(f"tajmi3 AI: no answer, last provider status {status}", flush=True)  # never the key or the question
    raise HTTPException(503 if status == 429 else 502, "ai is not available")


@app.post("/ai")
async def ai(request: Request, authorization: str | None = Header(default=None)):
    u = current_user(authorization)
    if not AI_KEY:
        raise HTTPException(503, "ai is not configured")
    AI_LIMIT.check(u["sub"])
    body = await read_json(request, 4 * AI_MAX_CHARS)
    msgs = body.get("messages")
    if not isinstance(msgs, list) or not 1 <= len(msgs) <= 60:
        raise HTTPException(400, "bad messages")
    clean = []
    for m in msgs:
        if (not isinstance(m, dict) or m.get("role") not in ("system", "user", "assistant")
                or not isinstance(m.get("content"), str)):
            raise HTTPException(400, "bad messages")
        clean.append({"role": m["role"], "content": m["content"]})
    if sum(len(m["content"]) for m in clean) > AI_MAX_CHARS:
        raise HTTPException(413, "too large")
    await run_in_threadpool(ai_count, u["sub"])
    return {"text": await run_in_threadpool(ai_ask, clean)}
