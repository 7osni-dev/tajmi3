import json, os, tempfile, time
import pytest
d = tempfile.mkdtemp()
os.environ.update(TAJMI3_DB=d+"/t.db", TAJMI3_SECRET_FILE=d+"/k", GOOGLE_CLIENT_ID="cid.apps.googleusercontent.com", ALLOWED_EMAILS="a@gmail.com")
import app as A
from fastapi.testclient import TestClient
c = TestClient(A.app)

def fake(email, aud="cid.apps.googleusercontent.com", verified=True, sub="s1"):
    return lambda tok: {"sub": sub, "email": email, "name": "Hosni", "picture": "p", "aud": aud,
                        "iss": "accounts.google.com", "email_verified": verified}

def test_bad_token_rejected():
    r = c.post("/auth/google", json={"id_token": "garbage"})
    assert r.status_code == 401          # real verifier rejects junk

def test_flow():
    orig = A.verify_google
    # wrong audience / unverified are rejected by the real checks
    import google.oauth2.id_token as idt
    idt_orig = idt.verify_oauth2_token
    idt.verify_oauth2_token = lambda t, r, audience=None: fake("a@gmail.com", aud="other")(t)
    assert c.post("/auth/google", json={"id_token": "x"}).status_code == 401
    idt.verify_oauth2_token = lambda t, r, audience=None: fake("a@gmail.com", verified=False)(t)
    assert c.post("/auth/google", json={"id_token": "x"}).status_code == 401
    idt.verify_oauth2_token = lambda t, r, audience=None: fake("evil@gmail.com", sub="s2")(t)
    assert c.post("/auth/google", json={"id_token": "x"}).status_code == 403
    idt.verify_oauth2_token = lambda t, r, audience=None: fake("a@gmail.com")(t)
    r = c.post("/auth/google", json={"id_token": "x"}); assert r.status_code == 200
    tok = r.json()["token"]; H = {"Authorization": "Bearer " + tok}
    assert c.get("/me", headers=H).json()["email"] == "a@gmail.com"
    assert c.get("/me", headers=H).json()["sub"] == "s1"
    assert c.get("/sync").status_code == 401
    assert c.get("/sync", headers={"Authorization": "Bearer abc.def"}).status_code == 401
    assert c.get("/sync", headers=H).json() == {"data": None, "ts": 0, "rev": 0, "lv": 0}
    p = json.dumps({"pages": [1]})
    assert c.put("/sync", headers=H, json={"data": p, "ts": 100}).json()["ok"]
    assert c.get("/sync", headers=H).json() == {"data": p, "ts": 100, "rev": 1, "lv": 0}
    r = c.put("/sync", headers=H, json={"data": p, "ts": 50}); assert r.status_code == 409   # older write refused
    assert c.put("/sync", headers=H, json={"data": "not json", "ts": 200}).status_code == 400
    assert c.put("/sync", headers=H, json={"data": p, "ts": 300}).json()["ts"] == 300
    # tampered token
    bad = tok[:-2] + ("AA" if not tok.endswith("AA") else "BB")
    assert c.get("/me", headers={"Authorization": "Bearer " + bad}).status_code == 401
    # allowlist removed later -> blocked even with valid session
    A.ALLOWED.clear(); A.ALLOWED.add("someone@else.com")
    assert c.get("/me", headers=H).status_code == 403
    idt.verify_oauth2_token = idt_orig

def test_open_signup_and_limits():
    import google.oauth2.id_token as idt
    A.ALLOWED.clear()
    o = idt.verify_oauth2_token
    idt.verify_oauth2_token = lambda t, r, audience=None: fake("new@gmail.com", sub="n1")(t)
    r = c.post("/auth/google", json={"id_token": "x"}); assert r.status_code == 200
    H = {"Authorization": "Bearer " + r.json()["token"]}
    big = json.dumps({"x": "a" * (A.MAX_BYTES + 5000)})
    assert c.put("/sync", headers=H, json={"data": big, "ts": 1}).status_code == 413
    A.MAX_USERS = 1
    idt.verify_oauth2_token = lambda t, r, audience=None: fake("other@gmail.com", sub="n2")(t)
    assert c.post("/auth/google", json={"id_token": "x"}).status_code == 503
    idt.verify_oauth2_token = lambda t, r, audience=None: fake("new@gmail.com", sub="n1")(t)
    assert c.post("/auth/google", json={"id_token": "x"}).status_code == 200   # existing user still fine
    idt.verify_oauth2_token = o


# ---------- shared helper for the tests below ----------
def signin(sub, email=None):
    import google.oauth2.id_token as idt
    o = idt.verify_oauth2_token
    idt.verify_oauth2_token = lambda t, r, audience=None: fake(email or sub + "@gmail.com", sub=sub)(t)
    try:
        return c.post("/auth/google", json={"id_token": "x"})
    finally:
        idt.verify_oauth2_token = o


@pytest.fixture
def user(monkeypatch):
    monkeypatch.setattr(A, "ALLOWED", set())
    monkeypatch.setattr(A, "MAX_USERS", 1000)
    for lim in (A.LOGIN_LIMIT, A.BAD_LOGIN_LIMIT, A.ANY_LIMIT, A.SYNC_LIMIT, A.AI_LIMIT):
        lim.hits.clear()
    r = signin("u-" + os.urandom(4).hex())
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["token"]}


def put(H, data, ts, base=None):
    b = {"data": json.dumps(data), "ts": ts}
    if base is not None:
        b["base"] = base
    return c.put("/sync", headers=H, json=b)


def test_revision_refuses_unseen_overwrite(user):
    assert put(user, [1], 100, base=0).json() == {"ok": True, "ts": 100, "rev": 1}
    # two devices both start from revision 1; the second one to save must not win silently
    assert put(user, [1, 2], 200, base=1).json()["rev"] == 2
    r = put(user, [1, 3], 999, base=1)          # its clock is even ahead
    assert r.status_code == 409 and r.json()["rev"] == 2
    assert c.get("/sync", headers=user).json()["data"] == "[1, 2]"
    # after merging it saves on top of revision 2
    assert put(user, [1, 2, 3], 999, base=2).json()["rev"] == 3


def test_slow_clock_and_retry(user):
    put(user, [1], 5000, base=0)
    r = put(user, [1, 2], 10, base=1).json()    # clock far behind: accepted, and still marked newer
    assert r == {"ok": True, "ts": 5001, "rev": 2}
    assert put(user, [1, 2], 10, base=1).json() == r   # same upload repeated after a lost answer


def test_old_apps_equal_time_is_a_conflict(user):
    assert put(user, [1], 100).status_code == 200
    assert put(user, [2], 100).status_code == 409
    assert put(user, [1], 100).status_code == 200
    assert put(user, [2], 101).status_code == 200


def test_old_database_gets_revisions(tmp_path, monkeypatch):
    import sqlite3
    p = str(tmp_path / "old.db")
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE blobs(sub TEXT PRIMARY KEY, data TEXT, ts INTEGER, updated INTEGER)")
    con.execute("INSERT INTO blobs VALUES('s','[1]',7,7)")
    con.commit(); con.close()
    monkeypatch.setattr(A, "DB_PATH", p)
    A.init_db(); A.init_db()
    with A.closing(A.db()) as con:
        con.execute("INSERT INTO users(sub) VALUES('s')"); con.commit()
    assert A.save_blob("s", "[2]", 8, 1)["rev"] == 2


def test_closed_signup(user, monkeypatch):
    assert signin("before").status_code == 200
    monkeypatch.setattr(A, "SIGNUP", "closed")
    assert signin("newcomer").status_code == 403
    assert signin("before").status_code == 200


def test_cors_only_our_apps():
    ok = ["https://appassets.androidplatform.net", "null", "chrome-extension://mpjgcngmgfnjngoihfcknbhaionkkcji"]
    pre = {"Access-Control-Request-Method": "PUT", "Access-Control-Request-Headers": "authorization,content-type"}
    for o in ok:
        r = c.options("/sync", headers={"Origin": o, **pre})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == o
    r = c.options("/sync", headers={"Origin": "https://evil.example", **pre})
    assert "access-control-allow-origin" not in r.headers


def test_login_rate_limit(user):
    codes = [c.post("/auth/google", json={"id_token": "x"}).status_code for _ in range(25)]
    assert codes[-1] == 429 and 401 in codes
    A.LOGIN_LIMIT.hits.clear()
    A.BAD_LOGIN_LIMIT.hits.clear()


def test_bad_and_huge_bodies(user):
    assert c.post("/auth/google", content=b"[]").status_code == 400
    assert c.post("/auth/google", content=b"x" * 20000).status_code == 413
    big = (b"x" * 65536 for _ in range(A.MAX_BYTES // 65536 + 2))   # chunked: no content-length to check
    assert c.put("/sync", headers=user, content=big).status_code == 413


def test_peer_secret(user):
    a = c.get("/me", headers=user).json()
    assert a["peer"] == A.peer_secret(a["sub"]) and len(a["peer"]) == 43
    assert A.peer_secret("someone-else") != a["peer"]


class Reply:
    def __init__(self, code, text=None):
        self.status_code, self.text = code, text
    def json(self):
        return {"choices": [{"message": {"content": self.text}}]}


def test_ai(user, monkeypatch):
    ask = {"messages": [{"role": "user", "content": "hi"}]}
    assert c.post("/ai", json=ask).status_code == 401
    assert c.post("/ai", headers=user, json=ask).status_code == 503     # no key on the server
    monkeypatch.setattr(A, "AI_KEY", "gsk_secret")
    calls = []
    def post(url, headers, json, timeout):
        calls.append((url, headers["Authorization"], json["model"]))
        return Reply(429) if len(calls) == 1 else Reply(200, "hello")
    monkeypatch.setattr(A.requests, "post", post)
    r = c.post("/ai", headers=user, json=ask)
    assert r.json() == {"text": "hello"} and "gsk_" not in r.text       # busy model: the next one answers
    assert len(calls) == 2 and calls[0][1] == "Bearer gsk_secret" and "groq.com" in calls[0][0]
    for bad in ({}, {"messages": []}, {"messages": [{"role": "tool", "content": "x"}]}, {"messages": ["x"]}):
        assert c.post("/ai", headers=user, json=bad).status_code == 400
    assert c.post("/ai", headers=user, json={"messages": [{"role": "user", "content": "x" * 60001}]}).status_code == 413
    A.AI_LIMIT.hits.clear()
    monkeypatch.setattr(A, "AI_USER_DAILY", 1)
    r = c.post("/ai", headers=user, json=ask)
    assert r.status_code == 429 and r.json()["detail"] == "daily limit"
    monkeypatch.setattr(A, "AI_USER_DAILY", 40)
    monkeypatch.setattr(A.requests, "post", lambda *a, **k: Reply(401))
    r = c.post("/ai", headers=user, json=ask)
    assert r.status_code == 502 and "gsk_" not in r.text


def test_ai_photo(user, monkeypatch):
    A.AI_LIMIT.hits.clear()
    ask = {"ask": "read", "image": "data:image/jpeg;base64,/9j/4AAQ"}
    post = lambda j, h=user: c.post("/ai/photo", headers=h, json=j)
    assert post(ask, {}).status_code == 401
    monkeypatch.setattr(A, "AI_KEY", "sk-or-secret")
    assert post(ask).status_code == 503     # receipts never go to the free OpenRouter models
    monkeypatch.setattr(A, "AI_KEY", "gsk_secret")
    sent = []
    def answer(url, headers, json, timeout):
        sent.append(json)
        return Reply(200, "{}")
    monkeypatch.setattr(A.requests, "post", answer)
    assert post(ask).json() == {"text": "{}"}
    assert sent[0]["model"] == A.AI_PHOTO_MODEL
    assert sent[0]["messages"][0]["content"][1]["image_url"]["url"] == ask["image"]
    A.AI_LIMIT.hits.clear()
    for bad in ("https://example.com/a.jpg", "data:text/html;base64,AAAA", ask["image"] + "\n", 5, None):
        assert post({"ask": "read", "image": bad}).status_code == 400
    assert len(sent) == 1
    A.AI_LIMIT.hits.clear()
    assert post({"ask": "", "image": ask["image"]}).status_code == 400
    assert post({"ask": "read", "image": "data:image/jpeg;base64," + "A" * A.AI_PHOTO_MAX}).status_code == 413
    monkeypatch.setattr(A, "AI_USER_DAILY", 1)
    assert post(ask).status_code == 429     # counted with the other questions of the day
    A.AI_LIMIT.hits.clear()


def test_stats_only_for_developers(user, monkeypatch):
    A.COUNTS.clear(); A.SEEN.clear()
    assert c.get("/stats").status_code == 401
    # nobody is a developer until the server owner lists them
    assert c.get("/me", headers=user).json()["dev"] is False
    assert c.get("/stats", headers=user).status_code == 403
    monkeypatch.setattr(A, "DEV_EMAILS", {"boss@gmail.com"})
    assert c.get("/stats", headers=user).status_code == 403
    r = signin("boss", "Boss@gmail.com").json()
    assert r["dev"] is True
    B = {"Authorization": "Bearer " + r["token"]}
    assert c.get("/me", headers=B).json()["dev"] is True
    before = c.get("/stats", headers=B).json()

    put(user, {"pages": [
        {"id": 1, "p": {"name": "secret camera", "price": 100, "kind": "item"}, "tx": [{"id": 1, "a": 60}, {"id": 2, "a": 40}]},
        {"id": 2, "p": {"name": "secret trip", "price": 900, "kind": "trip"}, "tx": [{"id": 3, "a": 5}]},
        "junk", {"p": None, "tx": {}}]}, 100, base=0)
    r = c.get("/stats", headers=B)
    after = r.json()
    diff = {k: after["data"][k] - before["data"][k] for k in after["data"]}
    assert diff == {"pages": 3, "tx": 3, "done": 1, "item": 2, "car": 0, "trip": 1}
    assert after["users"]["synced"] == before["users"]["synced"] + 1
    assert after["users"]["now"] == 2
    # a changed copy is counted again, not added on top
    put(user, {"pages": []}, 200, base=1)
    assert c.get("/stats", headers=B).json()["data"] == before["data"]
    # numbers only
    def leaves(x):
        return [y for v in x.values() for y in leaves(v)] if isinstance(x, dict) else [x]
    assert all(type(v) is int for v in leaves(after))
    # taken off the list: closed at once, even with a valid session
    monkeypatch.setattr(A, "DEV_EMAILS", set())
    assert c.get("/stats", headers=B).status_code == 403


def test_count_blob_survives_odd_data():
    zero = {"pages": 0, "tx": 0, "done": 0, "item": 0, "car": 0, "trip": 0}
    for bad in ("[1]", "null", "nope", '{"pages": 5}'):
        assert A.count_blob(bad) == zero
    assert A.count_blob('{"pages":[{"p":{"price":"x","kind":["a"]},"tx":[{"a":1}]}]}')["pages"] == 1


class FakeGitHub:
    """Stands in for gh_get: a release with trial files that can change or go down."""
    def __init__(self):
        self.files, self.down, self.calls, self.n = {}, False, [], 0

    def put(self, name, data):
        self.n += 1
        self.files[name] = (self.n, data)

    def trial(self, tid, html, v=100, sha=None, title="T"):
        import hashlib
        self.put(f"trial-{tid}.html", html.encode())
        self.put(f"trial-{tid}.json", json.dumps({"v": v, "api": 2, "title": title, "note": "n",
                 "sha256": sha or hashlib.sha256(html.encode()).hexdigest()}).encode())

    def __call__(self, url, accept, limit):
        self.calls.append(url)
        if self.down:
            raise A.requests.ConnectionError("down")
        if url.endswith("/releases/tags/trials"):
            return json.dumps({"assets": [{"id": i, "name": n, "url": "asset:" + n}
                                          for n, (i, _) in self.files.items()]}).encode()
        return self.files[url[6:]][1]


def test_trials(user, monkeypatch, tmp_path):
    gh = FakeGitHub()
    monkeypatch.setattr(A, "gh_get", gh)
    monkeypatch.setattr(A, "TRIALS_DIR", tmp_path / "t")
    monkeypatch.setattr(A, "TRIALS", {"at": 0.0, "stale": False})
    gh.trial("new-look", "<b>أهلا</b>")
    gh.trial("broken", "x", sha="0" * 64)          # half uploaded: must not be offered
    gh.put("trial-../../evil.json", b"{}")
    gh.put("trial-../../evil.html", b"x")

    assert c.get("/trials").status_code == 401
    monkeypatch.setattr(A, "DEV_EMAILS", set())
    assert c.get("/trials", headers=user).status_code == 403
    assert c.get("/trials/new-look/100", headers=user).status_code == 403
    assert gh.calls == []                          # an ordinary account never makes the server fetch anything

    monkeypatch.setattr(A, "DEV_EMAILS", {c.get("/me", headers=user).json()["email"]})
    r = c.get("/trials", headers=user).json()
    assert [t["id"] for t in r["trials"]] == ["new-look"] and r["stale"] is True
    assert c.get("/trials/new-look/100", headers=user).json() == {"html": "<b>أهلا</b>"}
    assert c.get("/trials/new-look/99", headers=user).status_code == 404
    assert c.get("/trials/broken/100", headers=user).status_code == 404

    # asked again right away: no new look at GitHub
    n = len(gh.calls)
    c.get("/trials", headers=user)
    assert len(gh.calls) == n
    # later: only what changed is downloaded
    gh.trial("broken", "fixed", v=101)
    A.TRIALS["at"] = 0
    r = c.get("/trials", headers=user).json()
    assert [t["id"] for t in r["trials"]] == ["broken", "new-look"] and r["stale"] is False
    assert "asset:trial-new-look.html" not in gh.calls[n:]
    # GitHub down: the saved ones still open
    gh.down = True
    A.TRIALS["at"] = 0
    r = c.get("/trials", headers=user).json()
    assert len(r["trials"]) == 2 and r["stale"] is True
    assert c.get("/trials/broken/101", headers=user).json()["html"] == "fixed"
    # merged: gone from the list and from the disk
    gh.down = False
    del gh.files["trial-broken.json"], gh.files["trial-broken.html"]
    A.TRIALS["at"] = 0
    assert [t["id"] for t in c.get("/trials", headers=user).json()["trials"]] == ["new-look"]
    assert not (tmp_path / "t" / "broken.html").exists()


def test_gift_levels(user, monkeypatch):
    me = c.get("/me", headers=user).json()["email"]
    monkeypatch.setattr(A, "DEV_EMAILS", set())
    assert c.get("/levels").status_code == 401
    assert c.get("/levels", headers=user).status_code == 403
    assert c.post("/levels", headers=user, json={"email": me, "add": 5}).status_code == 403
    assert c.get("/sync", headers=user).json()["lv"] == 0      # an ordinary account cannot give itself levels

    monkeypatch.setattr(A, "DEV_EMAILS", {me})
    before = c.get("/sync", headers=user).json()
    r = c.post("/levels", headers=user, json={"email": f"  {me.upper()} ", "add": 3}).json()
    assert r["n"] == 3 and r["gifts"] == [{"email": me, "n": 3}]
    assert c.get("/sync", headers=user).json() == {**before, "lv": 3}   # the saved data itself is untouched
    assert c.post("/levels", headers=user, json={"email": me, "add": 99}).json()["n"] == A.GIFT_MAX
    assert c.post("/levels", headers=user, json={"email": me, "add": -100}).json() == {"email": me, "n": 0, "gifts": []}
    assert c.get("/sync", headers=user).json()["lv"] == 0
    # taking away works the same way, below zero, with the same limit
    r = c.post("/levels", headers=user, json={"email": me, "add": -4}).json()
    assert r == {"email": me, "n": -4, "gifts": [{"email": me, "n": -4}]}
    assert c.get("/sync", headers=user).json() == {**before, "lv": -4}
    assert c.post("/levels", headers=user, json={"email": me, "add": -100}).json()["n"] == -A.GIFT_MAX
    assert c.post("/levels", headers=user, json={"email": me, "add": 100}).json()["gifts"] == []
    r = c.post("/levels", headers=user, json={"email": "nobody@gmail.com", "add": 1})
    assert r.status_code == 404 and r.json()["detail"] == "no account with this email"
    for bad in ({"email": me}, {"email": me, "add": 0}, {"email": me, "add": 101}, {"email": me, "add": True},
                {"email": me, "add": "2"}, {"email": 5, "add": 1}):
        assert c.post("/levels", headers=user, json=bad).status_code == 400


def test_roles(user, monkeypatch):
    boss = c.get("/me", headers=user).json()["email"]
    monkeypatch.setattr(A, "DEV_EMAILS", {boss})
    B = {"Authorization": "Bearer " + signin("roles-b", email="helper@gmail.com").json()["token"]}
    give = lambda H, email, role: c.post("/roles", headers=H, json={"email": email, "role": role})
    can = lambda: [c.get(p, headers=B).status_code for p in ("/trials", "/stats", "/levels", "/roles")]
    monkeypatch.setattr(A, "trials_refresh", lambda: {})
    assert c.get("/me", headers=user).json()["role"] == "owner"
    assert can() == [403] * 4 and c.get("/roles").status_code == 401

    assert give(user, " Helper@Gmail.com ", "tester").status_code == 200
    assert can() == [200, 403, 403, 403]
    r = give(user, "helper@gmail.com", "admin").json()["roles"]
    assert r == [{"email": boss, "role": "owner", "joined": True}, {"email": "helper@gmail.com", "role": "admin", "joined": True}]
    assert can() == [200, 200, 200, 403]
    me = c.get("/me", headers=B).json()
    assert me["dev"] is True and me["role"] == "admin"

    # an admin cannot give roles, not even to themselves, and nobody can touch the owner
    assert give(B, "helper@gmail.com", "owner").status_code == 403
    assert give(B, boss, "").status_code == 403
    assert give(user, boss, "tester").status_code == 409
    assert give(user, "helper@gmail.com", "owner").status_code == 400
    assert give(user, "not an email", "admin").status_code == 400

    # an email that has not signed in yet can be prepared; taking a role away works at once
    assert {"email": "later@gmail.com", "role": "tester", "joined": False} in give(user, "later@gmail.com", "tester").json()["roles"]
    give(user, "later@gmail.com", "")
    assert len(give(user, "helper@gmail.com", "").json()["roles"]) == 1
    assert can() == [403] * 4
    assert c.get("/me", headers=B).json()["dev"] is False


def test_server_update_only_for_the_owner(user, monkeypatch):
    boss = c.get("/me", headers=user).json()["email"]
    ran = []
    monkeypatch.setattr(A, "update_job", lambda: ran.append(1))
    monkeypatch.setattr(A, "UPDATE", {"busy": False, "error": ""})
    monkeypatch.setattr(A, "can_restart", lambda: True)
    A.UPDATE_LIMIT.hits.clear()
    go = lambda H: c.post("/server/update", headers=H).status_code
    monkeypatch.setattr(A, "DEV_EMAILS", {"someone@gmail.com"})
    assert go(user) == 403 and c.get("/server", headers=user).status_code == 403
    assert c.post("/server/update").status_code == 401
    with A.closing(A.db()) as con:  # an admin is not enough
        con.execute("INSERT INTO roles(email,role,updated) VALUES(?,?,?)", (boss, "admin", 1))
        con.commit()
    assert c.get("/levels", headers=user).status_code == 200 and go(user) == 403
    assert not ran
    monkeypatch.setattr(A, "DEV_EMAILS", {boss})
    r = c.get("/server", headers=user).json()
    assert r["started"] == A.STARTED and r["busy"] is False
    assert go(user) == 200
    assert go(user) == 409  # one at a time
    A.UPDATE["busy"] = False
    monkeypatch.setattr(A, "can_restart", lambda: False)
    assert c.post("/server/update", headers=user).json() == {"detail": "service"}
    time.sleep(.1)
    assert ran == [1]


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A published repository and this server's own copy of it, both real."""
    import subprocess
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    pub, mine = tmp_path / "pub", tmp_path / "mine"
    git = lambda d, *a: subprocess.run(["git", *a], cwd=d, env={**os.environ, **env}, check=True, capture_output=True, text=True).stdout.strip()

    def publish(code, libs="a"):
        (pub / "server" / "app.py").write_text(code)
        (pub / "server" / "requirements.txt").write_text(libs)
        git(pub, "add", "-A")
        git(pub, "commit", "-qm", "x")
        return git(pub, "rev-parse", "HEAD")

    (pub / "server").mkdir(parents=True)
    git(pub, "init", "-q", "-b", "main")
    first = publish("x = 1")
    git(tmp_path, "clone", "-q", str(pub), str(mine))
    monkeypatch.setattr(A, "REPO", mine)
    monkeypatch.setattr(A, "BASE", mine / "server")
    monkeypatch.setattr(A, "RUNNING", {"id": first, "at": 0})
    monkeypatch.setattr(A.run_cmd, "__defaults__", (mine, None))
    libs = []
    monkeypatch.setattr(A, "install_libraries", lambda: libs.append(1))
    return publish, lambda: git(mine, "rev-parse", "HEAD"), libs, mine, git


def test_update_code(checkout):
    publish, head, libs, mine, git = checkout
    second = publish("x = 2")
    A.update_code()
    assert head() == second and not libs
    A.update_code()  # nothing new is fine: the owner may only want a restart
    third = publish("x = 3", "b")
    A.update_code()
    assert head() == third and libs == [1]


def test_update_code_puts_a_broken_version_back(checkout):
    publish, head, libs, mine, git = checkout
    old = head()
    publish("raise RuntimeError('broken')", "b")
    with pytest.raises(A.UpdateError, match="broken"):
        A.update_code()
    assert head() == old and (mine / "server" / "app.py").read_text() == "x = 1"
    assert libs == [1, 1]  # the old libraries too


def test_update_code_needs_main(checkout):
    publish, head, libs, mine, git = checkout
    git(mine, "checkout", "-q", "--detach")
    with pytest.raises(A.UpdateError, match="branch"):
        A.update_code()


def test_failed_update_is_reported_and_does_not_restart(monkeypatch):
    def bad():
        raise A.UpdateError("pull")
    monkeypatch.setattr(A, "UPDATE", {"busy": True, "error": ""})
    monkeypatch.setattr(A, "update_code", bad)
    monkeypatch.setattr(A, "restart", lambda: pytest.fail("restarted"))
    A.update_job()
    assert A.UPDATE == {"busy": False, "error": "pull"}


# ---------- saving challenges with friends ----------
@pytest.fixture
def people(monkeypatch):
    monkeypatch.setattr(A, "ALLOWED", set())
    monkeypatch.setattr(A, "MAX_USERS", 1000)
    for lim in (A.LOGIN_LIMIT, A.FRIEND_LIMIT, A.CODE_LIMIT):
        lim.hits.clear()

    def make():
        r = signin("f-" + os.urandom(4).hex())
        return {"Authorization": "Bearer " + r.json()["token"]}
    return make


def fr(H, action, **body):
    return c.post("/friends/" + action, headers=H, json=body)


def new_group(H, cid=11, n=30, back=0, name="Omar"):
    return fr(H, "new", title="Trip", name=name, n=n, d0=A.day_now() - back, cid=cid).json()["groups"][-1]


def test_friends_invite_join_and_progress(people):
    a, b, x = people(), people(), people()
    g = new_group(a, back=5)
    assert g["owner"] and len(g["code"]) == 8 and g["cid"] == 11
    assert len(fr(a, "new", title="Trip", name="Omar", n=30, d0=A.day_now(), cid=11).json()["groups"]) == 1  # a retry
    code = g["code"][:4].lower() + "-" + g["code"][4:] + " "
    p = fr(b, "peek", code=code).json()
    assert p == {"title": "Trip", "n": 30, "d0": g["d0"], "count": 1, "by": "Omar", "in": False, "full": False}
    assert c.get("/friends", headers=b).json() == {"groups": []}          # looking is not joining
    h = fr(b, "join", code=code, name="Sara", cid=22).json()["groups"][0]
    assert "code" not in h and h["cid"] == 22 and not h["owner"]
    assert len(fr(b, "join", code=code, name="Sara", cid=23).json()["groups"][0]["members"]) == 2
    fr(b, "progress", items=[{"id": g["id"], "done": 4, "last": 5}])
    sara = c.get("/friends", headers=a).json()["groups"][0]["members"][1]
    assert set(sara) == {"id", "name", "done", "last", "owner", "me"}     # no email, photo, account id or amount
    assert (sara["name"], sara["done"], sara["last"], sara["me"]) == ("Sara", 4, 5, False)
    # an outsider sees and changes nothing
    assert c.get("/friends", headers=x).json() == {"groups": []}
    fr(x, "progress", items=[{"id": g["id"], "done": 1, "last": 1}])
    assert fr(x, "remove", id=g["id"], member=sara["id"]).status_code == 403
    assert fr(x, "code", id=g["id"]).status_code == 403
    assert c.get("/friends", headers=a).json()["groups"][0]["members"][1]["done"] == 4
    assert c.get("/friends").status_code == 401 and c.post("/friends/new", json={}).status_code == 401
    assert fr(a, "nope").status_code == 404


def test_friends_never_store_an_amount(people):
    a = people()
    g = fr(a, "new", title="T", name="O", n=30, d0=A.day_now(), cid=5, a=987654, amount=987654, page="Secret").json()
    fr(a, "progress", items=[{"id": g["groups"][0]["id"], "done": 1, "last": 0, "a": 987654}])
    with A.closing(A.db()) as con:
        rows = [tuple(r) for t in ("friend_groups", "friend_members") for r in con.execute(f"SELECT * FROM {t}")]
    assert "987654" not in str(rows) and "Secret" not in str(rows)


def test_friends_leaving_and_removing(people):
    a, b, d = people(), people(), people()
    g = new_group(a)
    fr(b, "join", code=g["code"], name="Sara", cid=1)
    fr(d, "join", code=g["code"], name="Ali", cid=1)
    sara = c.get("/friends", headers=a).json()["groups"][0]["members"][1]["id"]
    left = fr(a, "remove", id=g["id"], member=sara).json()["groups"][0]
    assert len(left["members"]) == 2 and left["code"] != g["code"]
    assert fr(b, "join", code=g["code"], name="Sara", cid=1).status_code == 404   # the old code is dead
    assert fr(b, "remove", id=g["id"], member=sara).status_code == 403
    assert fr(a, "leave", id=g["id"]).json() == {"groups": []}
    h = c.get("/friends", headers=d).json()["groups"][0]
    assert h["owner"] and h["code"] != left["code"]                               # Ali took over
    fr(d, "leave", id=g["id"])
    with A.closing(A.db()) as con:
        assert not con.execute("SELECT 1 FROM friend_groups WHERE id=?", (g["id"],)).fetchone()
    assert fr(d, "leave", id=g["id"]).status_code == 200                          # leaving twice is fine


def test_friends_limits_and_odd_input(people, monkeypatch):
    a, b = people(), people()
    g = new_group(a, back=2)
    fr(a, "progress", items=[{"id": g["id"], "done": 30, "last": 29, "cid": 77}])
    me = c.get("/friends", headers=a).json()["groups"][0]
    assert me["members"][0]["done"] == 4 and me["members"][0]["last"] == 3 and me["cid"] == 77  # days yet to come
    for bad in ({"n": 31}, {"d0": 1}, {"cid": "x"}, {"name": " \u202e\n"}, {"title": 5}, {"n": True}, {"n": [30]}):
        body = dict({"title": "T", "name": "O", "n": 30, "d0": A.day_now(), "cid": 9}, **bad)
        assert fr(a, "new", **body).status_code == 400, bad
    for bad in (None, 5, [3], [{"id": g["id"], "done": -1, "last": 0}], [{"id": g["id"], "done": 1.5, "last": 0}]):
        assert fr(a, "progress", items=bad).status_code == 400, bad
    assert fr(b, "peek", code="abc").status_code == 404 and fr(b, "peek", code=None).status_code == 404
    monkeypatch.setattr(A, "FRIEND_MEMBERS", 1)
    assert fr(b, "peek", code=g["code"]).json()["full"] is True
    assert fr(b, "join", code=g["code"], name="S", cid=1).status_code == 409
    monkeypatch.setattr(A, "FRIEND_GROUPS", 1)
    assert fr(a, "new", title="T", name="O", n=30, d0=A.day_now(), cid=10).status_code == 409
    A.CODE_LIMIT.hits.clear()
    assert [fr(b, "peek", code="22222222").status_code for _ in range(16)][-1] == 429


def test_friends_old_challenges_are_deleted(people, monkeypatch):
    a = people()
    g = new_group(a)
    real = A.day_now()
    monkeypatch.setattr(A, "day_now", lambda: real + 40)
    assert fr(people(), "peek", code=g["code"]).status_code == 404          # over: nobody joins any more
    assert len(c.get("/friends", headers=a).json()["groups"]) == 1
    monkeypatch.setattr(A, "day_now", lambda: real + 30 + A.FRIEND_KEEP + 1)
    assert fr(a, "progress", items=[]).json() == {"groups": []}


# ---------- checks before launch ----------
@pytest.fixture
def pair(user, monkeypatch):
    for lim in (A.DELETE_LIMIT, A.VISIT_LIMIT, A.FRIEND_LIMIT, A.STATS_LIMIT):
        lim.hits.clear()
    out = []
    for n in ("ann", "bob"):
        sub = n + "-" + os.urandom(4).hex()
        out.append((sub, {"Authorization": "Bearer " + signin(sub).json()["token"]}))
    return out


def test_each_account_sees_only_its_own_data(pair):
    (_, a), (_, b) = pair
    assert put(a, {"pages": ["ann"]}, 100, 0).status_code == 200
    assert c.get("/sync", headers=b).json()["data"] is None
    assert put(b, {"pages": ["bob"]}, 200, 0).status_code == 200
    # naming the other account in the request changes nothing
    assert "bob" in c.get("/sync", headers=b, params={"sub": pair[0][0]}).json()["data"]
    assert "ann" in c.get("/sync", headers=a).json()["data"]


def rows(sub):
    with A.closing(A.db()) as con:
        return {t: con.execute(f"SELECT COUNT(*) FROM {t} WHERE sub=?", (sub,)).fetchone()[0]
                for t in ("users", "blobs", "ai_use", "gift_levels", "friend_members", "api_keys")}


def test_delete_account(pair):
    (sa, a), (sb, b) = pair
    for H, n in ((a, "ann"), (b, "bob")):
        assert put(H, {"pages": [n]}, 100, 0).status_code == 200
    A.give_levels(sa + "@gmail.com", 3)
    A.save_role(sa + "@gmail.com", "tester")
    A.ai_count(sa)
    key = new_key(a)
    assert c.get("/v1/goals", headers=key).status_code == 200
    g = c.post("/friends/new", headers=a, json={"title": "t", "name": "Ann", "n": 30, "d0": A.day_now(), "cid": 1}).json()
    code = g["groups"][0]["code"]
    c.post("/friends/join", headers=b, json={"code": code, "name": "Bob", "cid": 2})
    assert all(rows(sa).values())

    assert c.post("/account/delete", json={"confirm": "delete"}).status_code == 401
    assert c.post("/account/delete", headers=a, json={}).status_code == 400
    assert rows(sa)["users"] == 1
    assert c.post("/account/delete", headers=a, json={"confirm": "delete", "sub": sb}).json() == {"ok": True}
    assert not any(rows(sa).values())
    assert A.role_of(sa + "@gmail.com") == ""
    assert c.get("/v1/goals", headers=key).status_code == 401 and sa not in A.GOALS
    with A.closing(A.db()) as con:  # the question still counts toward the total of the day
        assert con.execute("SELECT COUNT(*) FROM ai_use WHERE sub LIKE 'gone-%'").fetchone()[0] >= 1
    # the old session is dead, for reading and for a write that was already on its way
    assert c.get("/sync", headers=a).status_code == 401
    with pytest.raises(A.HTTPException):
        A.save_blob(sa, "{}", 1, 0)
    with pytest.raises(A.HTTPException):
        A.friend_do(sa, "join", {"code": code, "name": "Ann", "cid": 3})
    assert not any(rows(sa).values())
    # the other account is untouched, and the challenge is now theirs
    assert "bob" in c.get("/sync", headers=b).json()["data"]
    left = c.get("/friends", headers=b).json()["groups"][0]
    assert left["owner"] and [m["name"] for m in left["members"]] == ["Bob"]
    # signing in again starts from nothing
    H = {"Authorization": "Bearer " + signin(sa).json()["token"]}
    assert c.get("/sync", headers=H).json() == {"data": None, "ts": 0, "rev": 0, "lv": 0}


def test_visits_are_only_numbers(pair, monkeypatch):
    with A.closing(A.db()) as con:
        con.execute("DELETE FROM visits")
        con.execute("INSERT INTO visits VALUES(?,?,?)", (int(time.time() // 86400) - 3, "site", 5))
        con.execute("INSERT INTO visits VALUES(?,?,?)", (int(time.time() // 86400) - 200, "site", 9))
        con.commit()
    assert c.post("/visit", content='{"k":"site"}', headers={"Content-Type": "text/plain"}).status_code == 200
    assert c.post("/visit", json={"k": "android", "email": "x@y.z"}).status_code == 200
    assert c.post("/visit", json={"k": "other"}).status_code == 400
    assert c.post("/visit", json={"k": ["site"]}).status_code == 400
    with A.closing(A.db()) as con:
        assert [d["name"] for d in con.execute("PRAGMA table_info(visits)")] == ["day", "kind", "n"]
        assert con.execute("SELECT COUNT(*) FROM visits WHERE n=9").fetchone()[0] == 0  # old days go
    sub, H = pair[0]
    assert c.get("/stats", headers=H).status_code == 403
    monkeypatch.setattr(A, "DEV_EMAILS", {sub + "@gmail.com"})
    s = c.get("/stats", headers=H).json()
    assert s["visits"]["site"] == {"day": 1, "week": 6} and s["visits"]["android"]["day"] == 1
    assert 0 <= s["up"] < 3600
    for _ in range(20):
        r = c.post("/visit", json={"k": "site"})
    assert r.status_code == 429


def test_health_tells_about_backups_and_the_database(monkeypatch, tmp_path):
    for q in A.TROUBLE.values():
        q.clear()
    monkeypatch.setattr(A, "BACKUPS", tmp_path)
    assert c.get("/health").json() == {"ok": True, "backup": False, "disk": True, "errors": True, "speed": True}
    f = tmp_path / "tajmi3-20270101-0330.db"
    f.write_text("x")
    assert c.get("/health").json() == {"ok": True, "backup": True, "disk": True, "errors": True, "speed": True}
    os.utime(f, (time.time() - 40 * 3600,) * 2)
    assert c.get("/health").json()["backup"] is False
    bad = tmp_path / "broken.db"
    bad.write_text("this is not a database " * 100)
    monkeypatch.setattr(A, "DB_PATH", str(bad))
    assert c.get("/health").status_code == 503


def test_unexpected_errors_are_counted_without_details(pair, monkeypatch):
    sub, H = pair[0]
    monkeypatch.setattr(A, "DEV_EMAILS", {sub + "@gmail.com"})
    monkeypatch.setattr(A, "friend_list", lambda *a: 1 / 0)
    n = A.ERRORS["n"]
    r = TestClient(A.app, raise_server_exceptions=False).get("/friends", headers=H)
    assert r.status_code == 500 and r.json() == {"detail": "server error"}
    e = c.get("/server", headers=H).json()["errors"]
    assert e["n"] == n + 1 and e["what"] == "ZeroDivisionError GET /friends"


def run_backup(tmp_path, **env):
    import subprocess, sys
    return subprocess.run([sys.executable, str(A.BASE / "backup.py")], capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "TAJMI3_BACKUPS": str(tmp_path / "b"), **env})


def test_backup_is_checked_and_copied(tmp_path):
    import sqlite3
    second = tmp_path / "usb"
    second.mkdir()
    r = run_backup(tmp_path, TAJMI3_DB=A.DB_PATH, BACKUP_COPY_DIR=str(second))
    assert r.returncode == 0, r.stderr
    copy, = (tmp_path / "b").iterdir()
    assert [f.name for f in second.iterdir()] == [copy.name]
    assert sqlite3.connect(copy).execute("SELECT COUNT(*) FROM users").fetchone()[0] >= 1


def test_bad_backup_is_an_error_and_leaves_no_copy(tmp_path):
    bad = tmp_path / "bad.db"
    bad.write_text("not a database " * 100)
    assert run_backup(tmp_path, TAJMI3_DB=str(bad)).returncode != 0
    assert list((tmp_path / "b").iterdir()) == []
    assert run_backup(tmp_path, TAJMI3_DB=str(tmp_path / "missing.db")).returncode != 0
    assert not (tmp_path / "missing.db").exists()
    assert run_backup(tmp_path, TAJMI3_DB=A.DB_PATH, BACKUP_COPY_DIR=str(tmp_path / "unplugged")).returncode != 0
    assert len(list((tmp_path / "b").glob("*.db"))) == 1  # the first copy is still made


def test_signing_out_ends_only_that_session(pair):
    sub, H = pair[0]
    other = {"Authorization": "Bearer " + signin(sub).json()["token"]}  # a second device, in the same second
    assert other != H
    assert c.post("/signout", headers=H).status_code == 200
    assert c.get("/me", headers=H).status_code == 401
    assert c.get("/me", headers=other).status_code == 200
    assert c.post("/signout").status_code == 401


def test_a_session_from_before_the_account_was_deleted_stays_dead(pair):
    sub, H = pair[0]
    assert c.post("/account/delete", headers=H, json={"confirm": "delete"}).status_code == 200
    now = signin(sub).json()["token"]
    with A.closing(A.db()) as con:  # the new account was made a moment later
        con.execute("UPDATE users SET created=created+5 WHERE sub=?", (sub,))
        con.commit()
    assert c.get("/me", headers=H).status_code == 401
    with A.closing(A.db()) as con:
        con.execute("UPDATE users SET created=created-5 WHERE sub=?", (sub,))
        con.commit()
    assert c.get("/me", headers={"Authorization": "Bearer " + now}).status_code == 200


def test_sessions_from_before_this_version_still_work(pair):
    sub, _ = pair[0]
    p = A._b64(json.dumps({"sub": sub, "exp": int(time.time()) + A.SESSION_DAYS * 86400}).encode())
    t = p + "." + A._b64(A.hmac.new(A.SECRET, p.encode(), A.hashlib.sha256).digest())
    assert c.get("/me", headers={"Authorization": "Bearer " + t}).status_code == 200


def test_strange_copies_do_not_break_the_totals(pair, monkeypatch):
    (sub, a), (_, b) = pair
    monkeypatch.setattr(A, "DEV_EMAILS", {sub + "@gmail.com"})
    for h, data in ((a, '{"pages":[{"p":{"price":1' + "0" * 400 + '}}]}'), (b, '{"pages":' + "[" * 900 + "]" * 900 + "}")):
        assert c.put("/sync", headers=h, json={"data": data, "ts": 1, "base": 0}).status_code == 200
    assert c.get("/stats", headers=a).status_code == 200
    assert A.count_blob("[" * 200_000)["pages"] == 0


def test_a_nearly_full_disk_keeps_room_for_everyday_changes(pair, monkeypatch):
    _, H = pair[0]
    assert put(H, {"pages": []}, 100, 0).status_code == 200
    monkeypatch.setattr(A, "MIN_FREE", 1 << 62)
    assert c.get("/health").json()["disk"] is False
    assert put(H, {"pages": ["small"]}, 200, 1).status_code == 200
    assert put(H, {"pages": ["x" * 100_000]}, 300, 2).status_code == 507
    assert signin("late-" + os.urandom(4).hex()).status_code == 507


def test_only_this_user_can_read_the_files(tmp_path):
    os.chmod(A.DB_PATH, 0o644)
    A.keep_private()
    assert os.stat(A.DB_PATH).st_mode & 0o77 == 0 and os.stat(A.SECRET_FILE).st_mode & 0o77 == 0
    assert run_backup(tmp_path, TAJMI3_DB=A.DB_PATH).returncode == 0
    copy, = (tmp_path / "b").iterdir()
    assert copy.stat().st_mode & 0o77 == 0


# ---------- many people at once (the load itself: loadtest.py) ----------
def test_a_hundred_people_behind_one_address_can_sign_in(user):
    A.LOGIN_LIMIT.hits.clear()
    assert {signin(f"crowd{i}").status_code for i in range(100)} == {200}


def test_every_request_counts_against_its_address(user, monkeypatch):
    monkeypatch.setattr(A.ANY_LIMIT, "n", 5)
    one, two = (TestClient(A.app, client=(ip, 1)) for ip in ("9.9.9.1", "9.9.9.2"))
    assert [one.get("/health").status_code for _ in range(6)] == [200] * 5 + [429]
    r = one.get("/nowhere", headers={"Origin": "null"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert r.headers["access-control-allow-origin"] == "null"   # the app can read why
    assert two.get("/health").status_code == 200                # nobody else is touched
    here = TestClient(A.app, client=("127.0.0.1", 1))
    assert {here.get("/health").status_code for _ in range(8)} == {200}


def test_an_ipv6_block_is_one_visitor():
    assert A.address("2001:db8:1:2::5") == A.address("2001:db8:1:2:ffff::9") != A.address("2001:db8:1:3::5")
    assert A.address("::ffff:1.2.3.4") == "1.2.3.4" and A.address("testclient") == "testclient"


class Keys:
    """Google's page of public keys, counted."""
    status, headers = 200, {"Cache-Control": "public, max-age=1000"}

    def __init__(self, monkeypatch):
        import google.auth.transport.requests as tr
        from cryptography.hazmat.primitives import serialization as ser
        from cryptography.hazmat.primitives.asymmetric import rsa
        self.n, self.down, self.ser = 0, False, ser
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "k1"
        monkeypatch.setattr(tr, "Request", lambda: self)
        monkeypatch.setattr(A, "GOOGLE_KEYS", A.GoogleKeys())

    def __call__(self, url, method="GET", **kw):
        from google.auth.exceptions import TransportError
        self.n += 1
        if self.down:
            raise TransportError("no")
        self.data = json.dumps({self.kid: self.key.public_key().public_bytes(
            self.ser.Encoding.PEM, self.ser.PublicFormat.SubjectPublicKeyInfo).decode()}).encode()
        return self

    def token(self, sub="g1"):
        from google.auth import crypt, jwt
        pem = self.key.private_bytes(self.ser.Encoding.PEM, self.ser.PrivateFormat.PKCS8, self.ser.NoEncryption())
        now = int(time.time())
        return jwt.encode(crypt.RSASigner.from_string(pem, self.kid), {
            "iss": "accounts.google.com", "aud": A.CLIENT_IDS[0], "sub": sub, "email": sub + "@gmail.com",
            "email_verified": True, "iat": now, "exp": now + 600}).decode()


def test_google_keys_are_fetched_once_and_renewed(user, monkeypatch):
    k = Keys(monkeypatch)
    go = lambda t: c.post("/auth/google", json={"id_token": t}).status_code
    assert [go(k.token(f"g{i}")) for i in range(5)] == [200] * 5 and k.n == 1
    assert go("junk") == 401 and k.n == 1
    t = k.token()
    assert go(t[:-8] + "AAAAAAAA") == 401                       # a wrong signature is still refused
    k.kid = "k2"                                               # Google changed its keys early
    assert go(k.token()) == 401 and k.n == 1                   # looked less than a minute ago: a bot cannot force it
    A.GOOGLE_KEYS.at -= 61
    assert go(k.token()) == 200 and k.n == 2


def test_google_down_is_not_called_a_bad_sign_in(user, monkeypatch):
    k = Keys(monkeypatch)
    k.down = True
    assert {c.post("/auth/google", json={"id_token": k.token()}).status_code for _ in range(25)} == {503}
    k.down = False
    assert c.post("/auth/google", json={"id_token": k.token()}).status_code == 200


def test_max_users_holds_when_many_come_at_once(user, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    with A.closing(A.db()) as con:
        monkeypatch.setattr(A, "MAX_USERS", con.execute("SELECT COUNT(*) FROM users").fetchone()[0] + 3)

    def one(i):
        try:
            return bool(A.sign_in({"sub": f"max{i}"}, f"max{i}@gmail.com"))
        except A.HTTPException as e:
            return e.status_code
    with ThreadPoolExecutor(20) as ex:
        l = list(ex.map(one, range(20)))
    assert l.count(True) == 3 and l.count(503) == 17


def test_health_tells_about_errors_and_slowness(user, monkeypatch):
    for q in A.TROUBLE.values():
        q.clear()
    monkeypatch.setattr(A, "SLOW", -1)
    for _ in range(5):
        c.get("/me", headers=user)
    monkeypatch.setattr(A, "SLOW", 3.0)
    h = c.get("/health").json()
    assert h["speed"] is False and h["errors"] is True
    bad = TestClient(A.app, raise_server_exceptions=False)
    monkeypatch.setattr(A, "friend_list", lambda *a: 1 / 0)
    for _ in range(3):
        bad.get("/friends", headers=user)
    assert c.get("/health").json()["errors"] is False
    for q in A.TROUBLE.values():                               # it passes by itself
        for i in range(len(q)):
            q[i] -= A.TROUBLE_KEEP
    h = c.get("/health").json()
    assert h["speed"] is True and h["errors"] is True


def test_a_body_that_never_comes_is_dropped(user, monkeypatch):
    import asyncio
    monkeypatch.setattr(A, "BODY_WAIT", 0.05)

    class Hanging:
        headers = {}

        async def stream(self):
            yield b"{"
            await asyncio.sleep(5)
    with pytest.raises(A.HTTPException) as e:
        asyncio.run(A.read_json(Hanging(), 100))
    assert e.value.status_code == 408


def test_the_server_makes_a_missing_backup_itself(user, monkeypatch, tmp_path):
    monkeypatch.setattr(A, "BACKUPS", tmp_path / "b")
    assert A.backup_at() == 0
    assert A.backup_now() and time.time() - A.backup_at() < 60
    monkeypatch.setattr(A, "DB_PATH", str(tmp_path / "none.db"))
    assert A.backup_now() is False


# ---------- public API ----------
JPG = b"\xff\xd8\xff picture"
PIC = "data:image/jpeg;base64," + A.base64.b64encode(JPG).decode()


def new_key(H, name="sign"):
    for lim in (A.KEYS_LIMIT, A.API_LIMIT, A.API_IMAGE_LIMIT):
        lim.hits.clear()
    r = c.post("/keys", headers=H, json={"name": name})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["key"]}


def goal(i, price, amounts, **p):
    return {"id": i, "p": {"name": f"goal {i}", "price": price, "kind": "item", "imgs": [], **p},
            "tx": [{"id": n, "a": a, "n": "secret note"} for n, a in enumerate(amounts)]}


def test_api_reads_goals(pair):
    (_, a), _ = pair
    key = new_key(a)
    assert c.get("/v1/goals", headers=key).json() == {"goals": [], "updated": 0}  # never synced
    put(a, {"cur": "$", "exs": {"sal": 7777}, "pages": [
        goal(1, 300, [100, 99.99], imgs=[PIC], store="secret store"), goal(2, 1000, [999.99]), goal(3, 50, [80, -10]),
        goal(4, 0, [5]), goal(5, 10, [-4], avatar="https://example.com/a.jpg", imgs=[PIC])]}, 100, 0)
    r = c.get("/v1/goals", headers=key)
    assert r.headers["cache-control"] == "private, no-cache"
    g = {x["id"]: x for x in r.json()["goals"]}
    assert abs(r.json()["updated"] - time.time()) < 60
    image = g[1].pop("image")
    assert g[1] == {"id": 1, "name": "goal 1", "kind": "item", "percent": 66.6, "saved": 199.99, "price": 300,
                    "remaining": 100.01, "done": False, "currency": "$", "image_link": None}
    assert (g[2]["percent"], g[2]["done"]) == (99.9, False)   # not 100 before it is reached
    assert (g[3]["percent"], g[3]["saved"], g[3]["remaining"], g[3]["done"]) == (100, 70, 0, True)
    assert (g[4]["percent"], g[4]["done"]) == (0, False)      # no price yet
    assert (g[5]["saved"], g[5]["image"], g[5]["image_link"]) == (0, None, "https://example.com/a.jpg")
    assert "secret" not in r.text and "7777" not in r.text and "@gmail.com" not in r.text
    p = c.get(image, headers=key)
    assert p.content == JPG and p.headers["content-type"] == "image/jpeg" and p.headers["x-content-type-options"] == "nosniff"
    for gone in (2, 5, 99):
        assert c.get(f"/v1/goals/{gone}/image", headers=key).status_code == 404
    # a new amount shows at once; the picture keeps its path, a new picture gets a new one
    put(a, {"pages": [goal(1, 300, [300], imgs=[PIC])]}, 200, 1)
    n = c.get("/v1/goals", headers=key).json()["goals"][0]
    assert n["done"] and n["image"] == image and n["currency"] == "₪"
    put(a, {"pages": [goal(1, 300, [300], imgs=[PIC + "AAAA"])]}, 300, 2)
    assert c.get("/v1/goals", headers=key).json()["goals"][0]["image"] != image


def test_api_key_opens_only_its_owners_goals(pair):
    (sa, a), (_, b) = pair
    ka, kb = new_key(a, "ann"), new_key(b, "bob")
    put(a, {"pages": [goal(1, 10, [1], name="ann", imgs=[PIC])]}, 100, 0)
    put(b, {"pages": [goal(2, 10, [1], name="bob")]}, 100, 0)
    assert [g["name"] for g in c.get("/v1/goals", headers=kb, params={"sub": sa}).json()["goals"]] == ["bob"]
    assert c.get("/v1/goals/1/image", headers=kb).status_code == 404
    # a key is not a session, and a session is not a key
    for m, path in (("GET", "/sync"), ("PUT", "/sync"), ("GET", "/me"), ("GET", "/keys"), ("POST", "/keys"),
                    ("POST", "/keys/cancel"), ("POST", "/account/delete"), ("GET", "/friends"), ("POST", "/ai"),
                    ("POST", "/ai/photo")):
        assert c.request(m, path, headers=ka, json={} if m != "GET" else None).status_code in (401,), path
    for H in (a, {}, {"Authorization": "Bearer "}, {"Authorization": "Bearer tj3_x"}):
        assert c.get("/v1/goals", headers=H).status_code == 401
    assert c.get("/v1/goals", params={"key": ka["Authorization"][7:]}).status_code == 401  # never in an address
    # only the owner can cancel it, and then it stops at once
    mine = c.get("/keys", headers=a).json()["keys"]
    assert [k["name"] for k in mine] == ["ann"] and mine[0]["used"] == 0
    c.get("/v1/goals", headers=ka)
    assert c.get("/keys", headers=a).json()["keys"][0]["used"] > 0
    c.post("/keys/cancel", headers=b, json={"id": mine[0]["id"]})
    assert c.get("/v1/goals", headers=ka).status_code == 200
    assert c.post("/keys/cancel", headers=a, json={"id": mine[0]["id"]}).json()["keys"] == []
    assert c.get("/v1/goals", headers=ka).status_code == 401
    assert c.get("/v1/goals", headers=kb).status_code == 200


def test_api_key_is_not_stored_and_is_limited(pair, monkeypatch):
    (sa, a), _ = pair
    key = new_key(a)
    k = key["Authorization"][7:]
    assert k.startswith("tj3_") and len(k) == 36
    assert k not in c.get("/keys", headers=a).text
    with A.closing(A.db()) as con:
        assert k not in "\n".join(con.iterdump())
    assert c.post("/keys", headers=a, json={"name": " "}).status_code == 400
    for _ in range(A.KEYS_MAX - 1):
        new_key(a)
    assert c.post("/keys", headers=a, json={"name": "one more"}).status_code == 409
    A.API_LIMIT.hits.clear()
    monkeypatch.setattr(A.API_LIMIT, "n", 3)
    codes = [c.get("/v1/goals", headers=key) for _ in range(4)]
    assert [r.status_code for r in codes] == [200, 200, 200, 429] and int(codes[3].headers["retry-after"]) > 0
    assert c.get("/sync", headers=a).status_code == 200     # a wild device does not stop the app
    monkeypatch.setattr(A, "ALLOWED", {"someone@else.com"})
    A.API_LIMIT.hits.clear()
    assert c.get("/v1/goals", headers=key).status_code == 403


def test_api_survives_strange_copies(pair):
    (_, a), _ = pair
    key, rev = new_key(a), 0
    bad = goal(1, "x", [None, "7", [], 1e300], imgs="no", avatar=5, name=None, kind=[])
    for data in ('[]', '{"pages":5}', '{"pages":[1,null,{"id":"1","p":{}},{"id":1}]}', '{"pages":[{"id":1,"p":{},"tx":5}]}',
                 json.dumps({"pages": [bad], "cur": 5}), '{"pages":[{"id":1,"p":{"price":NaN,"name":"\\ud83d"},"tx":[{"a":Infinity}]}]}',
                 '{"pages":[{"id":1,"p":{"price":1' + "0" * 400 + '}}]}',
                 json.dumps({"pages": [goal(1, 5, [], imgs=["data:text/html;base64,AAAA"])]}), "[" * 200_000 + "]" * 200_000):
        sub = pair[0][0]
        with A.closing(A.db()) as con:  # past the checks of /sync on purpose
            rev += 1
            con.execute("INSERT OR REPLACE INTO blobs(sub,data,ts,updated,rev) VALUES(?,?,1,1,?)", (sub, data, rev))
            con.commit()
        r = c.get("/v1/goals", headers=key)
        assert r.status_code == 200, data[:80]
        assert all(g["image"] is None for g in r.json()["goals"])
        assert c.get("/v1/goals/1/image", headers=key).status_code == 404


def test_api_opens_from_any_page_but_the_rest_does_not(pair):
    key = new_key(pair[0][1])
    pre = {"Origin": "https://my-sign.example", "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization"}
    r = c.options("/v1/goals", headers=pre)
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "*"
    r = c.get("/v1/goals", headers={**key, "Origin": "https://my-sign.example"})
    assert r.headers["access-control-allow-origin"] == "*" and "access-control-allow-credentials" not in r.headers
    for path in ("/keys", "/sync", "/v1/../keys"):
        r = c.options(path, headers=pre)
        assert "access-control-allow-origin" not in r.headers, path
