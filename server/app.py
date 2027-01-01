"""tajmi3 sync server: Google sign-in + one JSON blob per user (SQLite)."""
import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager, closing
from pathlib import Path

import requests
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

BASE = Path(__file__).resolve().parent
DB_PATH = os.environ.get("TAJMI3_DB", str(BASE / "data" / "tajmi3.db"))
CLIENT_IDS = [c.strip() for c in os.environ.get("GOOGLE_CLIENT_ID", "").split(",") if c.strip()]
ALLOWED = {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}
# Owners of the app: they have all of developer mode and are the only ones who give other accounts a role in it
# (see "roles" below). EMPTY = nobody. The list lives only in .env on the server, never in the app or the
# repository, so no request can add, change or remove an owner.
DEV_EMAILS = {e.strip().lower() for e in os.environ.get("DEV_EMAILS", "").split(",") if e.strip()}
# Trial versions of the app for those accounts: files of the GitHub release "trials" in this repository. The token
# (fine-grained, this repository only, Contents: read) is needed only once the repository is private.
TRIALS_REPO = os.environ.get("TRIALS_REPO", "7osni-dev/tajmi3").strip()
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "60"))
MAX_BYTES = int(os.environ.get("MAX_BYTES", str(15 * 1024 * 1024)))  # per user data
MAX_USERS = int(os.environ.get("MAX_USERS", "1000"))
# When the disk has less free space than this, new accounts and copies that grow a lot are refused (507), so that
# there is always room for everyone's everyday changes and for the daily backup.
MIN_FREE = int(os.environ.get("MIN_FREE_MB") or "1024") * 1024 * 1024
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
# Receipt photos: only Groq's model that can see. The free OpenRouter models may keep what they are sent, and a receipt
# is personal, so with an OpenRouter key this stays off.
AI_PHOTO_MODEL = "qwen/qwen3.8-27b"
AI_PHOTO_MAX = 3_000_000  # characters of the photo as text, about 2 MB
AI_PHOTO = re.compile(r"data:image/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}")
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
        with os.fdopen(os.open(SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_hex(32))
    return SECRET_FILE.read_text().strip().encode()


SECRET = _load_secret()


def db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def keep_private():
    """Other users of this computer may not read the accounts, the backups or the keys."""
    for f in (DB_PATH, DB_PATH + "-wal", DB_PATH + "-shm", SECRET_FILE, BASE / ".env", *BACKUPS.glob("tajmi3-*.db")):
        try:
            os.chmod(f, 0o600)  # SQLite gives the files it makes beside the database the same mode
        except OSError:
            pass


BACKUPS = Path(os.environ.get("TAJMI3_BACKUPS", str(BASE / "backups")))


def low_disk() -> bool:
    try:
        return shutil.disk_usage(Path(DB_PATH).parent).free < MIN_FREE
    except OSError:
        return False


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
            CREATE TABLE IF NOT EXISTS gift_levels(
              sub TEXT PRIMARY KEY, n INTEGER NOT NULL, updated INTEGER);
            CREATE TABLE IF NOT EXISTS roles(
              email TEXT PRIMARY KEY, role TEXT NOT NULL, updated INTEGER);
            CREATE TABLE IF NOT EXISTS friend_groups(
              id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
              n INTEGER NOT NULL, d0 INTEGER NOT NULL, created INTEGER);
            CREATE TABLE IF NOT EXISTS friend_members(
              gid TEXT NOT NULL, mid TEXT NOT NULL, sub TEXT NOT NULL, name TEXT NOT NULL,
              cid INTEGER NOT NULL, done INTEGER NOT NULL, last INTEGER NOT NULL,
              owner INTEGER NOT NULL, joined INTEGER, PRIMARY KEY(gid, sub));
            CREATE INDEX IF NOT EXISTS friend_members_sub ON friend_members(sub);
            CREATE TABLE IF NOT EXISTS signed_out(
              token TEXT PRIMARY KEY, exp INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS visits(
              day INTEGER NOT NULL, kind TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY(day, kind));
            CREATE TABLE IF NOT EXISTS api_keys(
              id TEXT PRIMARY KEY, hash TEXT NOT NULL UNIQUE, sub TEXT NOT NULL, name TEXT NOT NULL,
              created INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0);
            CREATE INDEX IF NOT EXISTS api_keys_sub ON api_keys(sub);
            """
        )
        # databases made before rev existed
        if "rev" not in [c["name"] for c in con.execute("PRAGMA table_info(blobs)")]:
            con.execute("ALTER TABLE blobs ADD COLUMN rev INTEGER NOT NULL DEFAULT 1")
        con.commit()


init_db()
keep_private()


# ---------- Google ID token verification ----------
class GoogleKeys:
    """Google's public keys, kept for as long as Google says they are good (some hours). Without this every sign-in,
    a bot's junk too, is a trip to Google, and nobody can sign in while Google is slow to answer."""

    def __init__(self):
        self.page, self.until, self.at, self.lock = None, 0.0, 0.0, threading.Lock()

    def __call__(self, url, method="GET", **kw):
        from google.auth.transport import requests as greq

        with self.lock:  # a hundred people at once: one fetches, the others wait for it
            if self.page is None or time.monotonic() >= self.until:
                page = greq.Request()(url, method=method, timeout=8)
                if page.status != 200:
                    return page
                m = re.search(r"max-age=(\d+)", page.headers.get("Cache-Control") or "")
                self.at = time.monotonic()
                self.page, self.until = page, self.at + min(int(m[1]) if m else 300, 86400)
            return self.page

    def renew(self) -> bool:
        """Google changed its keys early? Look again, at most once a minute, whoever asks."""
        with self.lock:
            if self.page is None or time.monotonic() - self.at < 60:
                return False
            self.until = 0.0
            return True


GOOGLE_KEYS = GoogleKeys()


def verify_google(id_token_str: str) -> dict:
    """Verify signature (Google public keys), issuer, expiry and audience."""
    from google.auth.exceptions import TransportError
    from google.oauth2 import id_token

    if not CLIENT_IDS:
        raise HTTPException(500, "GOOGLE_CLIENT_ID is not configured")
    try:
        try:
            info = id_token.verify_oauth2_token(id_token_str, GOOGLE_KEYS, audience=None)
        except ValueError as e:
            if "key id" not in str(e) or not GOOGLE_KEYS.renew():
                raise
            info = id_token.verify_oauth2_token(id_token_str, GOOGLE_KEYS, audience=None)
    except TransportError:  # Google did not answer: not the person's fault, the app tries again by itself
        raise HTTPException(503, "google is not available")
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
    now = int(time.time())
    # id: two devices that sign in during the same second still get two sessions, so signing out ends only one
    payload = _b64(json.dumps({"sub": sub, "iat": now, "exp": now + SESSION_DAYS * 86400,
                               "id": secrets.token_hex(6)}).encode())
    sig = _b64(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def read_token(token: str) -> dict:
    try:
        payload, sig = token.split(".")
        good = _b64(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            raise ValueError
        d = json.loads(_unb64(payload))
        if d["exp"] < time.time():
            raise ValueError
        # sessions from before "iat" was written: worked out from when they end
        return {"sub": d["sub"], "exp": int(d["exp"]), "iat": int(d.get("iat", d["exp"] - SESSION_DAYS * 86400))}
    except Exception:
        raise HTTPException(401, "invalid session")


# When each account last talked to the server, for the "in the app lately" total. Kept in memory only: it is
# never written to disk and is empty again after a restart.
SEEN: dict[str, float] = {}


def current_user(authorization: str | None) -> sqlite3.Row:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing token")
    token = authorization[7:].strip()
    t = read_token(token)
    sub = t["sub"]
    with closing(db()) as con:
        u = con.execute("SELECT * FROM users WHERE sub=?", (sub,)).fetchone()
        out = con.execute("SELECT 1 FROM signed_out WHERE token=?", (token_hash(token),)).fetchone()
    if not u:
        raise HTTPException(401, "unknown user")
    # signed out, or from an account that was deleted before this one was made
    if out or t["iat"] < (u["created"] or 0):
        raise HTTPException(401, "invalid session")
    if ALLOWED and (u["email"] or "").lower() not in ALLOWED:
        raise HTTPException(403, "email not allowed")
    SEEN[sub] = time.time()
    return u


# What each role may do. tester: trial versions and the tools that show only their own device. admin: also the
# totals of the whole app and gift levels. owner: also the roles themselves.
RANK = {"": 0, "tester": 1, "admin": 2, "owner": 3}


def role_of(email: str | None) -> str:
    email = (email or "").lower()
    if email in DEV_EMAILS:
        return "owner"
    with closing(db()) as con:
        r = con.execute("SELECT role FROM roles WHERE email=?", (email,)).fetchone()
    return r["role"] if r and r["role"] in ("tester", "admin") else ""


def role_info(email: str | None) -> dict:
    role = role_of(email)
    return {"dev": bool(role), "role": role}


def peer_secret(sub: str) -> str:
    """Per-account secret for the backup sync between a person's own devices while this server is off.

    Only a device that has signed in here gets it, so knowing someone's email or Google id is not enough
    to read or fake their device-to-device copies."""
    return _b64(hmac.new(SECRET, b"peer|" + sub.encode(), hashlib.sha256).digest())


# ---------- limits ----------
class RateLimit:
    """At most `n` calls per `per` seconds for each key, kept in memory (the server is one process)."""

    def __init__(self, n: int, per: int):
        self.n, self.per, self.hits, self.lock, self.swept = n, per, {}, threading.Lock(), 0.0

    def check(self, key: str, count: bool = True):
        """count=False only asks whether the limit is reached; the caller counts later, when it matters."""
        now = time.monotonic()
        with self.lock:
            if len(self.hits) > 10_000 and now - self.swept > 5:  # not on every call while thousands of addresses come
                self.swept = now
                self.hits = {k: q for k, q in self.hits.items() if q and q[-1] > now - self.per}
            q = self.hits.setdefault(key, deque())
            while q and q[0] <= now - self.per:
                q.popleft()
            if len(q) >= self.n:
                wait = int(q[0] + self.per - now) + 1
                raise HTTPException(429, "too many requests", headers={"Retry-After": str(wait)})
            if count:
                q.append(now)


# A school, an office or a phone company can be one address for very many people, so real sign-ins get plenty of room
# and only refused ones are counted tightly.
ANY_LIMIT = RateLimit(1200, 60)    # per address, every request together
LOGIN_LIMIT = RateLimit(300, 300)  # per address
BAD_LOGIN_LIMIT = RateLimit(20, 300)  # per address: tokens that Google did not sign
SYNC_LIMIT = RateLimit(120, 60)    # per account
AI_LIMIT = RateLimit(6, 60)        # per account
STATS_LIMIT = RateLimit(30, 60)    # per account
TRIAL_LIMIT = RateLimit(30, 60)    # per account
LEVEL_LIMIT = RateLimit(30, 60)    # per account


def client_ip(request: Request) -> str:
    # uvicorn already replaced this with the visitor's address from Tailscale (X-Forwarded-For via 127.0.0.1)
    return address(request.client.host if request.client else "?")


def address(host: str) -> str:
    """One home or phone has a whole block of IPv6 addresses (/64) and can change them at will: count the block."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    if ip.version == 6:
        return str(ip.ipv4_mapped or ipaddress.ip_network((int(ip) >> 64 << 64, 64)))
    return host


BIG = 64 * 1024
BIG_TURNS = asyncio.Semaphore(2)


async def work(size: int, fn, *args):
    """Reading a big copy takes a while: away from where everyone else is waiting, and two at a time, because each
    one needs several times its own size in memory."""
    if size <= BIG:
        return fn(*args)
    async with BIG_TURNS:
        return await run_in_threadpool(fn, *args)


BODY_WAIT = 30  # seconds without a single byte: someone is holding the line open on purpose, or is gone


async def read_json(request: Request, limit: int) -> dict:
    """Body as a JSON object, refusing it as soon as it passes `limit` bytes."""
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > limit:
        raise HTTPException(413, "too large")
    raw, stream = bytearray(), request.stream()
    while True:
        try:
            chunk = await asyncio.wait_for(anext(stream), BODY_WAIT)
        except StopAsyncIteration:
            break
        except asyncio.TimeoutError:
            raise HTTPException(408, "too slow")
        raw += chunk
        if len(raw) > limit:
            raise HTTPException(413, "too large")
    try:
        # a big copy takes a while to read: not where everyone else is waiting
        body = await work(len(raw), json.loads, raw)
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        raise HTTPException(400, "bad body")
    return body


# ---------- app ----------
@asynccontextmanager
async def running(_):
    threading.Thread(target=backup_watch, daemon=True).start()
    yield


app = FastAPI(title="tajmi3", docs_url=None, redoc_url=None, openapi_url=None, lifespan=running)


class Gate:
    """Every request passes here first: too many from one address are refused before any work is done for them, and
    the quick ones are timed, so that the owner hears about a slow server before people complain."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        host = (scope.get("client") or ("?",))[0]
        # this computer itself is not counted. Visitors never look like it: Tailscale writes their address
        if host not in ("127.0.0.1", "::1"):
            try:
                ANY_LIMIT.check(address(host))
            except HTTPException as e:
                return await JSONResponse({"detail": e.detail}, e.status_code, e.headers)(scope, receive, send)
        if (scope["method"], scope["path"]) not in TIMED:
            return await self.app(scope, receive, send)
        t0 = time.monotonic()

        async def first(message):
            # until the answer starts: how long it takes to arrive depends on the person's internet
            if message["type"] == "http.response.start" and time.monotonic() - t0 > SLOW:
                TROUBLE["slow"].append(time.monotonic())
            await send(message)

        await self.app(scope, receive, first)


app.add_middleware(Gate)
# added last, so it is outermost: the app can read a refusal from Gate too
class Cors:
    """Only our own apps may call the server from a page, except the public API (/v1): people build their own pages
    with it. That is safe, because a page gets nothing there without a key that its owner typed into it."""

    def __init__(self, app):
        self.ours = CORSMiddleware(app, allow_origins=ORIGINS, allow_methods=["GET", "POST", "PUT"],
                                   allow_headers=["Authorization", "Content-Type"], max_age=3600)
        self.anyone = CORSMiddleware(app, allow_origins=["*"], allow_methods=["GET"],
                                     allow_headers=["Authorization"], expose_headers=["Retry-After"], max_age=3600)

    async def __call__(self, scope, receive, send):
        public = scope["type"] == "http" and scope["path"].startswith("/v1/")
        await (self.anyone if public else self.ours)(scope, receive, send)


app.add_middleware(Cors)


# ---------- is everything all right ----------
# GET /health is asked by the apps and, again and again, by .github/workflows/watch.yml, which tells the owner when
# something is wrong. It is public, so it answers with yes or no only.
TIMED = {("POST", "/auth/google"), ("GET", "/me"), ("GET", "/sync"), ("GET", "/friends"), ("GET", "/health")}
SLOW = 3.0  # seconds; these normally take a few hundredths
TROUBLE = {"slow": deque(maxlen=100), "errors": deque(maxlen=100)}  # when they happened, nothing else
TROUBLE_KEEP = 3 * 3600  # GitHub often starts the check hours late: long enough for it to still see them


def calm(what: str, n: int) -> bool:
    """Fewer than n of them lately."""
    return sum(t > time.monotonic() - TROUBLE_KEEP for t in list(TROUBLE[what])) < n


BACKUP_LATE = 36 * 3600  # one copy a day, at 03:30
ERRORS = {"n": 0, "last": 0, "what": ""}  # since the server started; shown to the owner only


def backup_at() -> int:
    """When the newest backup was made (0 = none). backup.py keeps a copy only after opening and checking it."""
    try:
        return max((int(f.stat().st_mtime) for f in BACKUPS.glob("tajmi3-*.db")), default=0)
    except OSError:
        return 0


@app.exception_handler(Exception)
async def unexpected(request: Request, e: Exception):
    # the kind of error and the route only: a message could hold someone's data
    route = request.scope.get("route")
    TROUBLE["errors"].append(time.monotonic())
    ERRORS.update(n=ERRORS["n"] + 1, last=int(time.time()),
                  what=f"{type(e).__name__} {request.method} {getattr(route, 'path', '?')}")
    return JSONResponse({"detail": "server error"}, status_code=500)


@app.get("/health")
def health():
    try:
        with closing(db()) as con:
            con.execute("SELECT COUNT(*) FROM users").fetchone()
    except sqlite3.Error:
        return JSONResponse({"ok": False}, status_code=503)
    return {"ok": True, "backup": time.time() - backup_at() < BACKUP_LATE, "disk": not low_disk(),
            "errors": calm("errors", 3), "speed": calm("slow", 5)}


def backup_watch():
    """The daily copy is made by cron at 03:30. When that did not happen, for whatever reason, make it from here."""
    time.sleep(60)
    while True:
        if time.time() - backup_at() > 26 * 3600:
            backup_now()
        time.sleep(1800)


def backup_now() -> bool:
    try:
        run_cmd([sys.executable, str(BASE / "backup.py")], 600, "backup", cwd=BASE, env={
            "TAJMI3_DB": DB_PATH, "TAJMI3_BACKUPS": str(BACKUPS),
            "BACKUP_COPY_DIR": os.environ.get("BACKUP_COPY_DIR", "")})
        return True
    except UpdateError:  # run_cmd wrote why in the log; /health tells after 36 hours
        return False


# ---------- how many people use it ----------
# A visit is one number going up: which app (or the website) was opened today. The request carries nothing about the
# person or the device, and no address, account or id is stored with it, so nobody can be followed. Anyone can send
# one, so these are estimates.
VISIT_LIMIT = RateLimit(20, 3600)  # per address, in memory only
VISIT_KINDS = ("site", "android", "windows", "chrome", "web", "new", "crash")
VISIT_KEEP = 90  # days


@app.post("/visit")
async def visit(request: Request):
    """{"k": kind}. The website sends it as plain text, which needs no permission for its address (CORS)."""
    VISIT_LIMIT.check(client_ip(request))
    kind = (await read_json(request, 256)).get("k")
    if kind not in VISIT_KINDS:
        raise HTTPException(400, "bad body")
    await run_in_threadpool(count_visit, kind)
    return {"ok": True}


def count_visit(kind: str):
    today = int(time.time() // 86400)
    with closing(db()) as con:
        con.execute("DELETE FROM visits WHERE day<?", (today - VISIT_KEEP,))
        con.execute("INSERT INTO visits(day,kind,n) VALUES(?,?,1) ON CONFLICT(day,kind) DO UPDATE SET n=n+1",
                    (today, kind))
        con.commit()


def visit_totals() -> dict:
    today = int(time.time() // 86400)
    out = {k: {"day": 0, "week": 0} for k in VISIT_KINDS}
    with closing(db()) as con:
        for r in con.execute("SELECT day, kind, n FROM visits WHERE day>?", (today - 7,)):
            if r["kind"] in out:
                out[r["kind"]]["week"] += r["n"]
                if r["day"] == today:
                    out[r["kind"]]["day"] = r["n"]
    return out


@app.post("/auth/google")
async def auth_google(request: Request):
    ip = client_ip(request)
    LOGIN_LIMIT.check(ip)
    BAD_LOGIN_LIMIT.check(ip, count=False)
    body = await read_json(request, 16 * 1024)
    try:
        info = await run_in_threadpool(verify_google, str(body.get("id_token", "")))
    except HTTPException as e:
        if e.status_code == 401:
            BAD_LOGIN_LIMIT.check(ip)
        raise
    email = (info.get("email") or "").lower()
    if ALLOWED and email not in ALLOWED:
        raise HTTPException(403, "email not allowed")
    # may wait for another write to finish: not where everyone else is waiting
    return await run_in_threadpool(sign_in, info, email)


SIGN_IN = threading.Lock()


def sign_in(info: dict, email: str) -> dict:
    now = int(time.time())
    # SIGN_IN: waiting here is quicker than in SQLite, which looks again only now and then
    with SIGN_IN, closing(db()) as con:
        con.execute("BEGIN IMMEDIATE")  # count and add as one step, so that many at once cannot pass MAX_USERS
        known = con.execute("SELECT 1 FROM users WHERE sub=?", (info["sub"],)).fetchone()
        if not known and not ALLOWED and SIGNUP == "closed":
            raise HTTPException(403, "registration is closed")
        if not known and con.execute("SELECT COUNT(*) FROM users").fetchone()[0] >= MAX_USERS:
            raise HTTPException(503, "registration is full")
        if not known and low_disk():
            raise HTTPException(507, "no space")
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
        **role_info(email),
    }


@app.get("/me")
def me(authorization: str | None = Header(default=None)):
    u = current_user(authorization)
    # sub: the Google account id; the app uses it for the backup sync between devices while the server is off
    return {"email": u["email"], "name": u["name"], "picture": u["picture"], "sub": u["sub"],
            "peer": peer_secret(u["sub"]), **role_info(u["email"])}


@app.post("/signout")
def signout(authorization: str | None = Header(default=None)):
    """End this session: a copy of its token stops working too. The person's other devices stay signed in."""
    current_user(authorization)
    token = authorization[7:].strip()
    with closing(db()) as con:
        con.execute("DELETE FROM signed_out WHERE exp<?", (int(time.time()),))
        con.execute("INSERT OR IGNORE INTO signed_out(token,exp) VALUES(?,?)",
                    (token_hash(token), read_token(token)["exp"]))
        con.commit()
    return {"ok": True}


# ---------- deleting an account ----------
@app.post("/account/delete")
async def delete_account(request: Request, authorization: str | None = Header(default=None)):
    """Everything this server keeps about the signed-in account, at once and for good. Only the account itself can
    ask: there is no field for whose account it is. The daily backups still hold it until they are replaced (14 days)."""
    u = current_user(authorization)
    DELETE_LIMIT.check(u["sub"])
    if (await read_json(request, 256)).get("confirm") != "delete":
        raise HTTPException(400, "bad body")
    await run_in_threadpool(erase_account, u["sub"], (u["email"] or "").lower())
    return {"ok": True}


DELETE_LIMIT = RateLimit(5, 600)  # per account


def erase_account(sub: str, email: str):
    with closing(db()) as con:
        con.execute("PRAGMA secure_delete=ON")  # overwrite the freed space, not only unlink it
        con.execute("BEGIN IMMEDIATE")
        for r in con.execute("SELECT gid FROM friend_members WHERE sub=?", (sub,)).fetchall():
            friend_leave(con, sub, {"id": r["gid"]})  # hands a challenge they made to the next person
        for table in ("blobs", "gift_levels", "api_keys", "users"):
            con.execute(f"DELETE FROM {table} WHERE sub=?", (sub,))
        con.execute("DELETE FROM roles WHERE email=?", (email,))
        # today's AI questions stay counted for everyone together, no longer tied to the account
        con.execute("UPDATE ai_use SET sub=? WHERE sub=?", ("gone-" + secrets.token_hex(6), sub))
        con.commit()
    SEEN.pop(sub, None)
    with COUNTS_LOCK:
        COUNTS.pop(sub, None)
    with GOALS_LOCK:
        GOALS.pop(sub, None)


# Every saved copy has a revision number. A client sends back, as "base", the revision it started from; if
# another device saved in between, the numbers differ and the write is refused (409) so the client can fetch,
# merge and try again. Nothing is overwritten unseen, and the devices' clocks do not decide who wins.
@app.get("/sync")
def get_sync(authorization: str | None = Header(default=None)):
    u = current_user(authorization)
    SYNC_LIMIT.check(u["sub"])
    with closing(db()) as con:
        r = con.execute("SELECT data, ts, rev FROM blobs WHERE sub=?", (u["sub"],)).fetchone()
        g = con.execute("SELECT n FROM gift_levels WHERE sub=?", (u["sub"],)).fetchone()
    lv = g["n"] if g else 0  # levels given (or taken, below 0) in developer mode, on top of the ones the app works out itself
    if not r:
        return {"data": None, "ts": 0, "rev": 0, "lv": lv}
    return {"data": r["data"], "ts": r["ts"], "rev": r["rev"], "lv": lv}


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
        await work(len(data), json.loads, data)  # must itself be valid JSON
    except Exception:
        raise HTTPException(400, "bad body")
    return await run_in_threadpool(save_blob, u["sub"], data, ts, base)


def save_blob(sub: str, data: str, ts: int, base: int | None):
    with closing(db()) as con:
        con.execute("BEGIN IMMEDIATE")  # check and write as one step, even with two devices at once
        if not con.execute("SELECT 1 FROM users WHERE sub=?", (sub,)).fetchone():
            raise HTTPException(401, "unknown user")  # the account was deleted while this request was on its way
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
        if len(data) > (len(r["data"]) if r else 0) + 64 * 1024 and low_disk():
            raise HTTPException(507, "no space")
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


# ---------- roles ----------
ROLE_LIMIT = RateLimit(30, 60)  # per account
ROLES_MAX = 50


def need_role(authorization: str | None, role: str, limit: RateLimit):
    """The account's role is read again on every request, so taking it away works at once."""
    u = current_user(authorization)
    if RANK[role_of(u["email"])] < RANK[role]:
        raise HTTPException(403, "not allowed for this account")
    limit.check(u["sub"])


def role_list(con) -> list[dict]:
    known = {r["email"] for r in con.execute("SELECT email FROM users")}
    rows = [(e, "owner") for e in sorted(DEV_EMAILS)]
    rows += [(r["email"], r["role"]) for r in con.execute("SELECT email, role FROM roles ORDER BY updated DESC")
             if r["email"] not in DEV_EMAILS]
    return [{"email": e, "role": r, "joined": e in known} for e, r in rows]


@app.get("/roles")
def roles(authorization: str | None = Header(default=None)):
    need_role(authorization, "owner", ROLE_LIMIT)
    with closing(db()) as con:
        return {"roles": role_list(con)}


@app.post("/roles")
async def set_role(request: Request, authorization: str | None = Header(default=None)):
    """Give an email a role, or take it away with role "". The person may sign in later."""
    need_role(authorization, "owner", ROLE_LIMIT)
    body = await read_json(request, 4 * 1024)
    email, role = body.get("email"), body.get("role")
    if not isinstance(email, str) or role not in ("", "tester", "admin"):
        raise HTTPException(400, "bad body")
    email = email.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(400, "bad email")
    if email in DEV_EMAILS:
        raise HTTPException(409, "the owner cannot be changed")
    return await run_in_threadpool(save_role, email, role)


def save_role(email: str, role: str) -> dict:
    with closing(db()) as con:
        con.execute("BEGIN IMMEDIATE")
        if not role:
            con.execute("DELETE FROM roles WHERE email=?", (email,))
        else:
            if con.execute("SELECT COUNT(*) FROM roles WHERE email<>?", (email,)).fetchone()[0] >= ROLES_MAX:
                raise HTTPException(409, "too many roles")
            con.execute(
                """INSERT INTO roles(email,role,updated) VALUES(?,?,?)
                   ON CONFLICT(email) DO UPDATE SET role=excluded.role,updated=excluded.updated""",
                (email, role, int(time.time())),
            )
        con.commit()
        return {"roles": role_list(con)}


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
    except (ValueError, AttributeError, RecursionError):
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
        except (TypeError, ValueError, OverflowError):  # OverflowError: a number with hundreds of digits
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
    return {"users": users, "data": out, "up": int(now - STARTED / 1000), "at": now, "visits": visit_totals()}


@app.get("/stats")
def stats(authorization: str | None = Header(default=None)):
    need_role(authorization, "admin", STATS_LIMIT)
    return totals()


# ---------- gift levels for developer mode ----------
# An admin or the owner can give levels to any account by its email, or take some away. The difference is kept here
# (above or below zero), apart from the person's own data: the app adds it to the level it works out from their
# savings, never going under level 1, so nothing they saved is touched.
GIFT_MAX = 100  # per account, all changes together, up or down


def gift_list(con) -> list[dict]:
    return [{"email": r["email"], "n": r["n"]} for r in con.execute(
        "SELECT u.email, g.n FROM gift_levels g JOIN users u ON u.sub=g.sub WHERE g.n<>0 ORDER BY g.updated DESC")]


@app.get("/levels")
def levels(authorization: str | None = Header(default=None)):
    need_role(authorization, "admin", LEVEL_LIMIT)
    with closing(db()) as con:
        return {"gifts": gift_list(con)}


@app.post("/levels")
async def add_levels(request: Request, authorization: str | None = Header(default=None)):
    need_role(authorization, "admin", LEVEL_LIMIT)
    body = await read_json(request, 4 * 1024)
    email, add = body.get("email"), body.get("add")
    if not isinstance(email, str) or type(add) is not int or not add or abs(add) > GIFT_MAX:
        raise HTTPException(400, "bad body")
    return await run_in_threadpool(give_levels, email.strip().lower(), add)


def give_levels(email: str, add: int) -> dict:
    with closing(db()) as con:
        con.execute("BEGIN IMMEDIATE")
        # the same email twice only when someone made their Google account anew: the one in use counts
        u = con.execute("SELECT sub FROM users WHERE email=? ORDER BY last_login DESC", (email,)).fetchone()
        if not u:
            raise HTTPException(404, "no account with this email")
        r = con.execute("SELECT n FROM gift_levels WHERE sub=?", (u["sub"],)).fetchone()
        n = max(-GIFT_MAX, min(GIFT_MAX, (r["n"] if r else 0) + add))
        con.execute(
            """INSERT INTO gift_levels(sub,n,updated) VALUES(?,?,?)
               ON CONFLICT(sub) DO UPDATE SET n=excluded.n,updated=excluded.updated""",
            (u["sub"], n, int(time.time())),
        )
        con.commit()
        return {"email": email, "n": n, "gifts": gift_list(con)}

# ---------- saving challenges with friends ----------
# Amounts never reach this part: the app works out on the device which days are done and sends only how many.
# There is no field for an amount, a currency, a page name or a goal, and none may be added. A member sees of the
# others only a chosen name, the number of days done and the last day done; never an email, a photo or an account id.
FRIEND_LIMIT = RateLimit(60, 60)   # per account
CODE_LIMIT = RateLimit(15, 600)    # per account: trying invite codes
FRIEND_GROUPS = 8                  # challenges one account can be in
FRIEND_MEMBERS = 10                # people in one challenge
FRIEND_KEEP = 90                   # days a challenge stays after its last day
CODE_CHARS = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # no 0 O 1 I L


def day_now() -> int:
    """Today's number. The app counts days in the phone's own time zone, so it can be one more or one less."""
    return int(time.time() // 86400)


def clean_text(v, limit: int) -> str:
    """One line of visible text: no control characters and no marks that turn the text direction around."""
    if not isinstance(v, str):
        raise HTTPException(400, "bad body")
    v = "".join(ch if ch.isprintable() else " " for ch in v)
    v = " ".join(v.split())[:limit].strip()
    if not v:
        raise HTTPException(400, "empty text")
    return v


def as_int(v, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise HTTPException(400, "bad body")
    return v


def clean_code(v) -> str:
    code = re.sub(r"[\s-]", "", v).upper() if isinstance(v, str) else ""
    if len(code) != 8 or any(ch not in CODE_CHARS for ch in code):
        raise HTTPException(404, "no such code")
    return code


def new_code(con) -> str:
    while True:
        code = "".join(secrets.choice(CODE_CHARS) for _ in range(8))
        if not con.execute("SELECT 1 FROM friend_groups WHERE code=?", (code,)).fetchone():
            return code


def friend_list(con, sub: str) -> dict:
    out = []
    for g in con.execute(
        """SELECT g.*, m.cid, m.owner FROM friend_groups g JOIN friend_members m ON m.gid=g.id
           WHERE m.sub=? ORDER BY g.created, g.id""", (sub,)).fetchall():
        members = [
            {"id": m["mid"], "name": m["name"], "done": m["done"], "last": m["last"],
             "owner": bool(m["owner"]), "me": m["sub"] == sub}
            for m in con.execute("SELECT * FROM friend_members WHERE gid=? ORDER BY joined, mid", (g["id"],))
        ]
        item = {"id": g["id"], "title": g["title"], "n": g["n"], "d0": g["d0"], "cid": g["cid"],
                "owner": bool(g["owner"]), "members": members}
        if g["owner"]:  # only the person who made the challenge can invite
            item["code"] = g["code"]
        out.append(item)
    return {"groups": out}


def friend_begin(con):
    con.execute("BEGIN IMMEDIATE")
    con.execute("DELETE FROM friend_groups WHERE d0+n+? < ?", (FRIEND_KEEP, day_now()))
    con.execute("DELETE FROM friend_members WHERE gid NOT IN (SELECT id FROM friend_groups)")


def friend_room(con, sub: str):
    if con.execute("SELECT COUNT(*) FROM friend_members WHERE sub=?", (sub,)).fetchone()[0] >= FRIEND_GROUPS:
        raise HTTPException(409, "too many challenges")


def friend_add(con, gid: str, sub: str, name: str, cid: int, owner: int):
    con.execute(
        "INSERT INTO friend_members(gid,mid,sub,name,cid,done,last,owner,joined) VALUES(?,?,?,?,?,0,-1,?,?)",
        (gid, secrets.token_hex(6), sub, name, cid, owner, time.time_ns()),
    )


def friend_owner(con, gid, sub: str):
    if not con.execute("SELECT 1 FROM friend_members WHERE gid=? AND sub=? AND owner=1", (gid, sub)).fetchone():
        raise HTTPException(403, "only the owner")


def friend_by_code(con, code: str):
    g = con.execute("SELECT * FROM friend_groups WHERE code=?", (code,)).fetchone()
    if not g or g["d0"] + g["n"] < day_now():
        raise HTTPException(404, "no such code")
    return g


def friend_new(con, sub: str, b: dict):
    title, name = clean_text(b.get("title"), 40), clean_text(b.get("name"), 24)
    if b.get("n") not in (30, 100):
        raise HTTPException(400, "bad body")
    n, cid = int(b["n"]), as_int(b.get("cid"), 1, 2**53)
    d0 = as_int(b.get("d0"), day_now() - n, day_now() + 1)
    if con.execute("SELECT 1 FROM friend_members WHERE sub=? AND cid=?", (sub, cid)).fetchone():
        return  # the same request again: the first answer got lost
    friend_room(con, sub)
    gid = secrets.token_hex(8)
    con.execute("INSERT INTO friend_groups(id,code,title,n,d0,created) VALUES(?,?,?,?,?,?)",
                (gid, new_code(con), title, n, d0, int(time.time())))
    friend_add(con, gid, sub, name, cid, 1)


def friend_peek(con, sub: str, b: dict) -> dict:
    """What an invited person sees before deciding: nobody is added yet."""
    g = friend_by_code(con, clean_code(b.get("code")))
    rows = con.execute("SELECT name, sub, owner FROM friend_members WHERE gid=?", (g["id"],)).fetchall()
    return {"title": g["title"], "n": g["n"], "d0": g["d0"], "count": len(rows),
            "by": next((r["name"] for r in rows if r["owner"]), ""),
            "in": any(r["sub"] == sub for r in rows), "full": len(rows) >= FRIEND_MEMBERS}


def friend_join(con, sub: str, b: dict):
    g = friend_by_code(con, clean_code(b.get("code")))
    name, cid = clean_text(b.get("name"), 24), as_int(b.get("cid"), 1, 2**53)
    if con.execute("SELECT 1 FROM friend_members WHERE gid=? AND sub=?", (g["id"], sub)).fetchone():
        return
    friend_room(con, sub)
    if con.execute("SELECT COUNT(*) FROM friend_members WHERE gid=?", (g["id"],)).fetchone()[0] >= FRIEND_MEMBERS:
        raise HTTPException(409, "challenge is full")
    friend_add(con, g["id"], sub, name, cid, 0)


def friend_progress(con, sub: str, b: dict):
    items = b.get("items")
    if not isinstance(items, list) or len(items) > FRIEND_GROUPS:
        raise HTTPException(400, "bad body")
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str):
            raise HTTPException(400, "bad body")
        g = con.execute("SELECT n, d0 FROM friend_groups WHERE id=?", (it["id"],)).fetchone()
        if not g:
            continue  # it ended, or was removed meanwhile
        passed = max(0, min(g["n"], day_now() - g["d0"] + 2))  # no more days than have come
        done, last = as_int(it.get("done"), 0, g["n"]), as_int(it.get("last"), -1, g["n"] - 1)
        con.execute("UPDATE friend_members SET done=?, last=? WHERE gid=? AND sub=?",
                    (min(done, passed), min(last, passed - 1), it["id"], sub))
        if it.get("cid") is not None:  # the person chose another page for it
            con.execute("UPDATE friend_members SET cid=? WHERE gid=? AND sub=?",
                        (as_int(it["cid"], 1, 2**53), it["id"], sub))


def friend_leave(con, sub: str, b: dict):
    gid = b.get("id")
    if not isinstance(gid, str):
        raise HTTPException(400, "bad body")
    me = con.execute("SELECT owner FROM friend_members WHERE gid=? AND sub=?", (gid, sub)).fetchone()
    if not me:
        return
    con.execute("DELETE FROM friend_members WHERE gid=? AND sub=?", (gid, sub))
    nxt = con.execute("SELECT mid FROM friend_members WHERE gid=? ORDER BY joined, mid LIMIT 1", (gid,)).fetchone()
    if not nxt:
        con.execute("DELETE FROM friend_groups WHERE id=?", (gid,))
    elif me["owner"]:  # the one who joined first takes over
        con.execute("UPDATE friend_members SET owner=1 WHERE gid=? AND mid=?", (gid, nxt["mid"]))
        con.execute("UPDATE friend_groups SET code=? WHERE id=?", (new_code(con), gid))


def friend_code(con, sub: str, b: dict):
    """A new invite code; the old one stops working at once."""
    gid = b.get("id") if isinstance(b.get("id"), str) else ""
    friend_owner(con, gid, sub)
    con.execute("UPDATE friend_groups SET code=? WHERE id=?", (new_code(con), gid))


def friend_remove(con, sub: str, b: dict):
    gid = b.get("id") if isinstance(b.get("id"), str) else ""
    friend_owner(con, gid, sub)
    if not isinstance(b.get("member"), str):
        raise HTTPException(400, "bad body")
    con.execute("DELETE FROM friend_members WHERE gid=? AND mid=? AND sub<>?", (gid, b["member"], sub))
    con.execute("UPDATE friend_groups SET code=? WHERE id=?", (new_code(con), gid))  # they still have the old code


FRIEND_ACTIONS = {"new": friend_new, "peek": friend_peek, "join": friend_join, "progress": friend_progress,
                  "leave": friend_leave, "code": friend_code, "remove": friend_remove}


def friend_do(sub: str, action: str, body: dict) -> dict:
    with closing(db()) as con:
        friend_begin(con)
        if not con.execute("SELECT 1 FROM users WHERE sub=?", (sub,)).fetchone():
            raise HTTPException(401, "unknown user")
        out = FRIEND_ACTIONS[action](con, sub, body)
        con.commit()
        return out or friend_list(con, sub)


@app.get("/friends")
def friends(authorization: str | None = Header(default=None)):
    u = current_user(authorization)
    FRIEND_LIMIT.check(u["sub"])
    with closing(db()) as con:
        return friend_list(con, u["sub"])


@app.post("/friends/{action}")
async def friends_do(action: str, request: Request, authorization: str | None = Header(default=None)):
    """Every action answers with the account's challenges as they are now (peek: with the invitation)."""
    u = current_user(authorization)
    if action not in FRIEND_ACTIONS:
        raise HTTPException(404, "unknown action")
    FRIEND_LIMIT.check(u["sub"])
    if action in ("peek", "join"):
        CODE_LIMIT.check(u["sub"])
    body = await read_json(request, 8 * 1024)
    return await run_in_threadpool(friend_do, u["sub"], action, body)


# ---------- public API: a person's own goals in their own projects ----------
# A signed-in person makes a key in the app (/keys) and puts it in a small device or a page of their own, which then
# reads /v1. What a key can do is fixed here: read the goals of the account that made it. It is not a session, so it
# opens nothing else (no sync, no records, notes, salary, spending or email), and a session does not open /v1.
# Only a hash of the key is stored: it is shown once, and nobody can read it from the database or a backup.
# The page for the people who use it is docs/api.html. Programs depend on these answers: add fields, never change one.
KEYS_MAX = 5                        # per account
KEYS_LIMIT = RateLimit(30, 60)      # per account: making, listing and cancelling
API_LIMIT = RateLimit(60, 60)       # per account, all its keys together
API_IMAGE_LIMIT = RateLimit(30, 60)  # per account
API_GOALS = 200
API_IMAGE = re.compile(r"data:(image/(?:jpeg|png|webp|gif));base64,", re.I)
GOALS: OrderedDict[str, tuple[int, list[dict]]] = OrderedDict()  # account -> (revision, its goals), without pictures
GOALS_LOCK = threading.Lock()


def key_list(con, sub: str) -> dict:
    return {"keys": [dict(r) for r in con.execute(
        "SELECT id, name, created, used FROM api_keys WHERE sub=? ORDER BY created, rowid", (sub,))], "max": KEYS_MAX}


@app.get("/keys")
def keys(authorization: str | None = Header(default=None)):
    u = current_user(authorization)
    KEYS_LIMIT.check(u["sub"])
    with closing(db()) as con:
        return key_list(con, u["sub"])


@app.post("/keys")
async def new_key(request: Request, authorization: str | None = Header(default=None)):
    """{"name"}: a new key. This answer is the only time the key itself is shown."""
    u = current_user(authorization)
    KEYS_LIMIT.check(u["sub"])
    name = clean_text((await read_json(request, 1024)).get("name"), 40)
    return await run_in_threadpool(make_key, u["sub"], name)


def make_key(sub: str, name: str) -> dict:
    key = "tj3_" + secrets.token_urlsafe(24)
    with closing(db()) as con:
        con.execute("BEGIN IMMEDIATE")
        if not con.execute("SELECT 1 FROM users WHERE sub=?", (sub,)).fetchone():
            raise HTTPException(401, "unknown user")
        if con.execute("SELECT COUNT(*) FROM api_keys WHERE sub=?", (sub,)).fetchone()[0] >= KEYS_MAX:
            raise HTTPException(409, "too many keys")
        con.execute("INSERT INTO api_keys(id,hash,sub,name,created) VALUES(?,?,?,?,?)",
                    (secrets.token_hex(6), token_hash(key), sub, name, int(time.time())))
        con.commit()
        return {"key": key, **key_list(con, sub)}


@app.post("/keys/cancel")
async def cancel_key(request: Request, authorization: str | None = Header(default=None)):
    """{"id"}: the key stops working at once."""
    u = current_user(authorization)
    KEYS_LIMIT.check(u["sub"])
    kid = (await read_json(request, 1024)).get("id")
    if not isinstance(kid, str):
        raise HTTPException(400, "bad body")
    return await run_in_threadpool(drop_key, u["sub"], kid)


def drop_key(sub: str, kid: str) -> dict:
    with closing(db()) as con:
        con.execute("DELETE FROM api_keys WHERE id=? AND sub=?", (kid, sub))
        con.commit()
        return key_list(con, sub)


def key_owner(authorization: str | None) -> str:
    """The account a key belongs to. Read again on every request, so a cancelled key stops at once."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing key")
    now = int(time.time())
    with closing(db()) as con:
        r = con.execute("""SELECT k.id, k.sub, k.used, u.email FROM api_keys k JOIN users u ON u.sub=k.sub
                           WHERE k.hash=?""", (token_hash(authorization[7:].strip()),)).fetchone()
        if not r:
            raise HTTPException(401, "invalid key")
        if ALLOWED and (r["email"] or "").lower() not in ALLOWED:
            raise HTTPException(403, "email not allowed")
        API_LIMIT.check(r["sub"])
        if now - r["used"] >= 3600:  # so that the person sees which key is in use; once an hour is enough
            con.execute("UPDATE api_keys SET used=? WHERE id=?", (now, r["id"]))
            con.commit()
    return r["sub"]


def number(v) -> float:
    """A saved amount as the app reads it; anything that is not a usable number counts as 0."""
    try:
        v = float(v or 0)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return v if abs(v) < 1e15 else 0.0  # also false for "not a number"


def plain(v, limit: int) -> str:
    """Text that can always be sent: half of an emoji, left by something that cut it in two, becomes a question mark."""
    return str(v or "")[:limit].encode("utf-8", "replace").decode()


def goal_picture(p: dict) -> str:
    """The picture the app shows for this goal: the small one if there is one, or else the first."""
    imgs = p.get("imgs") if isinstance(p.get("imgs"), list) else []
    return next((x for x in [p.get("avatar"), *[i for i in imgs if isinstance(i, str)][:1]]
                 if isinstance(x, str) and x), "")


def goal_pages(data: str) -> tuple[list[dict], str]:
    try:
        d = json.loads(data)
    except (ValueError, RecursionError):
        return [], ""
    if not isinstance(d, dict):
        return [], ""
    pages = d.get("pages") if isinstance(d.get("pages"), list) else []
    good = [g for g in pages if isinstance(g, dict) and isinstance(g.get("p"), dict)
            and type(g.get("id")) is int and abs(g["id"]) < 2**53]
    return good[:API_GOALS], plain(d.get("cur"), 12).strip() or "₪"  # no currency saved = shekels, as in the app


def read_goals(data: str) -> list[dict]:
    out = []
    pages, cur = goal_pages(data)
    for g in pages:
        p, tx = g["p"], g["tx"] if isinstance(g.get("tx"), list) else []
        saved = max(0.0, round(sum(number(t.get("a")) for t in tx if isinstance(t, dict)), 2))
        price = max(0.0, round(number(p.get("price")), 2))
        done = price > 0 and saved >= price
        # rounded down: 100 appears only when the goal is really reached
        percent = 100.0 if done else int(saved * 1000 / price + 1e-9) / 10 if price else 0.0
        pic = goal_picture(p)
        inside = bool(API_IMAGE.match(pic))
        out.append({
            "id": g["id"], "name": plain(p.get("name"), 200),
            "kind": p.get("kind") if p.get("kind") in KINDS else "item",
            "percent": percent, "saved": saved, "price": price, "remaining": max(0.0, round(price - saved, 2)),
            "done": done, "currency": cur,
            # the path changes with the picture, so a device downloads it again only when it is a new one
            "image": f"/v1/goals/{g['id']}/image?v={hashlib.sha256(pic.encode("utf-8", "replace")).hexdigest()[:12]}" if inside else None,
            # a picture that is only a link to another site: the key must not be sent there
            "image_link": plain(pic, 2000) if re.match(r"https?://", pic, re.I) else None,
        })
    return out


def blob_of(sub: str) -> tuple[str, int]:
    with closing(db()) as con:
        r = con.execute("SELECT data, rev FROM blobs WHERE sub=?", (sub,)).fetchone()
    return (r["data"], r["rev"]) if r else ("{}", 0)


def load_goals(sub: str) -> list[dict]:
    data, rev = blob_of(sub)
    goals = read_goals(data)
    with GOALS_LOCK:
        GOALS[sub] = (rev, goals)
        GOALS.move_to_end(sub)
        while len(GOALS) > 500:
            GOALS.popitem(last=False)
    return goals


def saved_at(sub: str) -> tuple[int, int]:
    with closing(db()) as con:
        r = con.execute("SELECT rev, updated FROM blobs WHERE sub=?", (sub,)).fetchone()
    return (r["rev"], r["updated"]) if r else (0, 0)


def find_picture(sub: str, gid: int) -> tuple[str, bytes] | None:
    for g in goal_pages(blob_of(sub)[0])[0]:
        if g["id"] == gid:
            pic = goal_picture(g["p"])
            m = API_IMAGE.match(pic)
            try:
                return (m[1].lower(), base64.b64decode(pic[m.end():])) if m else None
            except ValueError:
                return None
    return None


PRIVATE = {"Cache-Control": "private, no-cache"}


@app.get("/v1/goals")
async def api_goals(authorization: str | None = Header(default=None)):
    """{"goals": [...], "updated": when the app last saved to the server, in Unix seconds (0 = never)}"""
    sub = await run_in_threadpool(key_owner, authorization)
    rev, updated = await run_in_threadpool(saved_at, sub)
    have = GOALS.get(sub)
    if have and have[0] == rev:
        goals = have[1]
    else:
        async with BIG_TURNS:  # the whole copy is read, and it can be big
            goals = await run_in_threadpool(load_goals, sub)
    return JSONResponse({"goals": goals, "updated": updated}, headers=PRIVATE)


@app.get("/v1/goals/{gid}/image")
async def api_image(gid: int, authorization: str | None = Header(default=None)):
    sub = await run_in_threadpool(key_owner, authorization)
    API_IMAGE_LIMIT.check(sub)
    async with BIG_TURNS:
        pic = await run_in_threadpool(find_picture, sub, gid)
    if not pic:
        raise HTTPException(404, "no picture")
    return Response(pic[1], media_type=pic[0], headers={
        **PRIVATE, "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"})


# ---------- trial versions for developer mode ----------
# Every branch with something to try publishes trial-<id>.json and trial-<id>.html (see build.yml). This server
# picks them up by itself when a developer account asks, checks them and keeps a copy, so the last ones still
# open when GitHub does not answer.
TRIALS_DIR = Path(os.environ.get("TRIALS_DIR", str(BASE / "data" / "trials")))
TRIAL_ID = re.compile(r"[a-z0-9-]{1,40}")
TRIAL_MAX = 5 * 1024 * 1024
TRIAL_EVERY = 120  # seconds between looks at GitHub
TRIALS = {"at": 0.0, "stale": False}
TRIALS_LOCK = threading.Lock()


def gh_get(url: str, accept: str, limit: int) -> bytes:
    head = {"Accept": accept, "User-Agent": "tajmi3-server"}
    if GITHUB_TOKEN:
        head["Authorization"] = "Bearer " + GITHUB_TOKEN  # requests drops it when GitHub redirects to its file host
    with requests.get(url, headers=head, timeout=(5, 15), stream=True) as r:
        if r.status_code == 404:
            raise FileNotFoundError(url)
        r.raise_for_status()
        out = bytearray()
        for part in r.iter_content(65536):
            out += part
            if len(out) > limit:
                raise ValueError("file too large")
    return bytes(out)


def trial_index() -> dict:
    try:
        d = json.loads((TRIALS_DIR / "index.json").read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def trial_put(name: str, data: bytes):
    TRIALS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = TRIALS_DIR / (name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(TRIALS_DIR / name)


def trial_fetch(tid: str, meta_asset: dict, page_asset: dict) -> dict:
    m = json.loads(gh_get(meta_asset["url"], "application/octet-stream", 64 * 1024))
    page = gh_get(page_asset["url"], "application/octet-stream", TRIAL_MAX)
    if hashlib.sha256(page).hexdigest() != m["sha256"]:
        raise ValueError("checksum")  # seen while a new build is being uploaded: the next look gets it
    page.decode("utf-8")
    t = {"id": tid, "v": int(m["v"]), "api": int(m["api"]), "title": str(m["title"])[:80],
         "note": str(m.get("note") or "")[:400], "sha256": m["sha256"]}
    trial_put(tid + ".html", page)
    return t


def trials_refresh() -> dict:
    """The trials on GitHub now, downloading only what changed. Keeps the saved ones when GitHub does not answer."""
    with TRIALS_LOCK:
        have = trial_index()
        if time.time() - TRIALS["at"] < TRIAL_EVERY:
            return have
        TRIALS["at"] = time.time()
        stale, new = False, {}
        try:
            url = f"https://api.github.com/repos/{TRIALS_REPO}/releases/tags/trials"
            files = {a["name"]: a for a in json.loads(gh_get(url, "application/vnd.github+json", TRIAL_MAX))["assets"]}
        except FileNotFoundError:
            # no trials yet. A private repository without a token looks the same, so keep what we have
            files, stale, new = {}, bool(have), have
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            print(f"tajmi3 trials: GitHub did not answer ({type(e).__name__})", flush=True)
            files, stale, new = {}, True, have
        for name, a in files.items():
            tid = name[6:-5]
            page = files.get(f"trial-{tid}.html")
            if not (name.startswith("trial-") and name.endswith(".json") and TRIAL_ID.fullmatch(tid) and page):
                continue
            stamp = f'{a["id"]}-{page["id"]}'
            old = have.get(tid)
            if old and old["stamp"] == stamp:
                new[tid] = old
                continue
            try:
                new[tid] = {"stamp": stamp, "t": trial_fetch(tid, a, page)}
            except (requests.RequestException, OSError, ValueError, KeyError, TypeError) as e:
                print(f"tajmi3 trials: {tid} skipped ({type(e).__name__})", flush=True)
                stale = True
                if old:
                    new[tid] = old
        TRIALS["stale"] = stale
        if new != have:
            trial_put("index.json", json.dumps(new, ensure_ascii=False).encode())
            for tid in have.keys() - new.keys():
                (TRIALS_DIR / (tid + ".html")).unlink(missing_ok=True)
        return new


@app.get("/trials")
def trials(authorization: str | None = Header(default=None)):
    need_role(authorization, "tester", TRIAL_LIMIT)
    l = sorted((x["t"] for x in trials_refresh().values()), key=lambda t: -t["v"])
    return {"trials": l, "stale": TRIALS["stale"]}


@app.get("/trials/{tid}/{v}")
def trial_page(tid: str, v: int, authorization: str | None = Header(default=None)):
    need_role(authorization, "tester", TRIAL_LIMIT)
    with TRIALS_LOCK:
        x = trial_index().get(tid)  # only ids from our own list reach the file name
        if not x or x["t"]["v"] != v:
            raise HTTPException(404, "no such trial")
        try:
            page = (TRIALS_DIR / (tid + ".html")).read_bytes().decode("utf-8")
        except OSError:
            raise HTTPException(404, "no such trial")
    return {"html": page}  # inside JSON, so a browser never opens it as a page of this server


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


def ai_ask(messages: list[dict], photo: bool = False) -> str:
    url, models = next((v for k, v in AI_PROVIDERS.items() if AI_KEY.startswith(k)), (None, []))
    extra = {"temperature": 0.4, "max_tokens": 4000}
    if photo:
        models = [AI_PHOTO_MODEL] * 2  # it is often busy for a moment: one more try
        extra = {"temperature": 0, "max_tokens": 700, "reasoning_effort": "none",
                 "response_format": {"type": "json_object"}}
    if not url:
        raise HTTPException(503, "ai is not configured")
    status = 0
    for model in models:
        try:
            r = requests.post(
                url,
                headers={"Authorization": "Bearer " + AI_KEY},
                json={"model": model, "messages": messages, **extra},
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


# ---------- updating this server ----------
# The owner can bring the server to the newest published version from the app: the same steps as by hand (git pull,
# the libraries if their list changed, restart). The steps are fixed: a request only starts them, and nothing it
# contains reaches a command. If the new version does not load, the old one is put back and keeps running.
UPDATE_LIMIT = RateLimit(6, 600)   # per account
SERVER_LIMIT = RateLimit(60, 60)   # per account
REPO = BASE.parent
STARTED = int(time.time() * 1000)
UPDATE = {"busy": False, "error": ""}
UPDATE_LOCK = threading.Lock()


class UpdateError(Exception):
    """The text is a short code the app explains to the owner."""


def run_cmd(args: list[str], timeout: int, code: str, cwd: Path = REPO, env: dict | None = None) -> str:
    base = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "USER", "HTTPS_PROXY", "SSL_CERT_FILE")}
    try:
        r = subprocess.run(args, cwd=cwd, env={**base, "GIT_TERMINAL_PROMPT": "0", **(env or {})}, timeout=timeout,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"update: {args[0]} did not finish: {type(e).__name__}", flush=True)
        raise UpdateError(code) from None
    if r.returncode:
        print(f"update: {' '.join(args[:3])} failed: {r.stderr[-1500:]}", flush=True)  # details stay in the server's log
        raise UpdateError(code)
    return r.stdout.strip()


def version() -> dict:
    try:
        h, at = run_cmd(["git", "log", "-1", "--format=%h %ct"], 10, "git").split()
        return {"id": h, "at": int(at) * 1000}
    except (UpdateError, ValueError):
        return {"id": "", "at": 0}


RUNNING = version()  # what this process was started with


def can_restart() -> bool:
    """Only as the tajmi3 service, which systemd starts again whenever it stops."""
    if not os.environ.get("INVOCATION_ID"):
        return False
    try:
        return run_cmd(["systemctl", "show", "tajmi3", "-p", "Restart", "--value"], 10, "service") == "always"
    except UpdateError:
        return False


def install_libraries():
    run_cmd([sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt"], 600, "libraries", cwd=BASE)


def update_code():
    if run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], 10, "git") != "main":
        raise UpdateError("branch")
    old = run_cmd(["git", "rev-parse", "HEAD"], 10, "git")
    run_cmd(["git", "pull", "--ff-only", "-q", "origin", "main"], 120, "pull")
    # compared with the running version: an earlier pull by hand may have skipped the libraries
    since = RUNNING["id"] or old
    libs = bool(run_cmd(["git", "diff", "--name-only", since, "HEAD", "--", "server/requirements.txt"], 10, "git"))
    try:
        if libs:
            install_libraries()
        with tempfile.TemporaryDirectory() as d:  # load the new code once, away from the real data
            run_cmd([sys.executable, "-c", "import app"], 60, "broken", cwd=BASE,
                    env={**os.environ, "TAJMI3_DB": d + "/t.db", "TAJMI3_SECRET_FILE": d + "/k"})
    except UpdateError:
        run_cmd(["git", "reset", "--keep", old], 30, "rollback")
        if libs:
            install_libraries()
        raise


def restart():
    # the service manager starts the server again by itself, so no administrator password is needed
    late = threading.Timer(20, os._exit, (0,))  # in case an open request holds the normal stop back
    late.daemon = True
    late.start()
    os.kill(os.getpid(), signal.SIGTERM)


def update_job():
    try:
        update_code()
        time.sleep(1)  # let the answer to the request go out
        restart()
    except UpdateError as e:
        UPDATE.update(busy=False, error=str(e))
    except Exception as e:  # never leave the page waiting
        print(f"update: {type(e).__name__}: {e}", flush=True)
        UPDATE.update(busy=False, error="unknown")


@app.get("/server")
def server_info(authorization: str | None = Header(default=None)):
    need_role(authorization, "owner", SERVER_LIMIT)
    return {"started": STARTED, "version": RUNNING, "backup": backup_at(), "errors": ERRORS,
            "disk": not low_disk(), **UPDATE}


@app.post("/server/update")
def server_update(authorization: str | None = Header(default=None)):
    need_role(authorization, "owner", UPDATE_LIMIT)
    if not can_restart():
        raise HTTPException(409, "service")
    with UPDATE_LOCK:
        if UPDATE["busy"]:
            raise HTTPException(409, "busy")
        UPDATE.update(busy=True, error="")
    threading.Thread(target=update_job, daemon=True).start()
    return {"started": STARTED}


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


@app.post("/ai/photo")
async def ai_photo(request: Request, authorization: str | None = Header(default=None)):
    """One question about one photo (a receipt). The photo is passed on and never stored or logged here."""
    u = current_user(authorization)
    if not AI_KEY.startswith("gsk_"):
        raise HTTPException(503, "ai is not configured")
    AI_LIMIT.check(u["sub"])
    body = await read_json(request, AI_PHOTO_MAX + 20_000)
    ask, image = body.get("ask"), body.get("image")
    if not isinstance(ask, str) or not 1 <= len(ask) <= 4000 or not isinstance(image, str):
        raise HTTPException(400, "bad request")
    if len(image) > AI_PHOTO_MAX:
        raise HTTPException(413, "too large")
    if not AI_PHOTO.fullmatch(image):  # only a photo itself, never an address for the provider to open
        raise HTTPException(400, "bad image")
    await run_in_threadpool(ai_count, u["sub"])
    msgs = [{"role": "user", "content": [{"type": "text", "text": ask},
                                         {"type": "image_url", "image_url": {"url": image}}]}]
    return {"text": await run_in_threadpool(ai_ask, msgs, True)}
