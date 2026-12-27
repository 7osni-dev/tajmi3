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
    for lim in (A.LOGIN_LIMIT, A.SYNC_LIMIT, A.AI_LIMIT):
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
