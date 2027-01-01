"""What happens when many people come at once? Run it after every change to the server:

    python loadtest.py            # exits with an error when something does not hold
    python loadtest.py --dir DIR  # test another copy of the server, to compare before and after

It starts its own copy of the server with made-up accounts in a temporary folder and its own stand-in for Google's
keys, so it never touches real data. There is no option to point it at a running server, on purpose."""
import argparse
import http.client
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import crypt, jwt

CID = "loadtest.apps.googleusercontent.com"
PEOPLE = 100
APP_WAITS = 12  # seconds: after this the app gives up on signing in
GOOGLE_DELAY = 0.15  # a usual trip to Google and back

# starts the server with the address of Google's keys replaced by ours
START = """
import sys, uvicorn, google.oauth2.id_token as g
g._GOOGLE_OAUTH2_CERTS_URL = sys.argv[1]
uvicorn.run("app:app", host="127.0.0.1", port=int(sys.argv[2]), log_level="warning")
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Google:
    """Stand-in for the page with Google's public keys; counts how often the server asks for it."""

    def __init__(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.signer = crypt.RSASigner.from_string(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()), "k1")
        page = json.dumps({"k1": key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()}).encode()
        self.asked = 0
        me = self

        class Page(BaseHTTPRequestHandler):
            def do_GET(self):
                me.asked += 1
                time.sleep(GOOGLE_DELAY)
                self.send_response(200)
                self.send_header("Cache-Control", "public, max-age=20000")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

            def log_message(self, *a):
                pass

        class Web(ThreadingHTTPServer):
            request_queue_size = 256

        self.web = Web(("127.0.0.1", 0), Page)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.web.server_port}/certs"

    def token(self, who: str) -> str:
        now = int(time.time())
        return jwt.encode(self.signer, {
            "iss": "https://accounts.google.com", "aud": CID, "sub": who, "email": who + "@example.com",
            "email_verified": True, "name": who, "iat": now, "exp": now + 3600}).decode()


class Server:
    def __init__(self, folder: Path, google: Google):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.port = free_port()
        env = {"PATH": os.environ["PATH"], "HOME": t, "TAJMI3_DB": t + "/t.db", "TAJMI3_SECRET_FILE": t + "/k",
               "TAJMI3_BACKUPS": t + "/b", "TRIALS_DIR": t + "/trials", "GOOGLE_CLIENT_ID": CID, "SIGNUP": "open",
               "MIN_FREE_MB": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        self.p = subprocess.Popen([sys.executable, "-c", START, google.url, str(self.port)], cwd=folder, env=env)
        for _ in range(100):
            try:
                if self.ask("GET", "/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.1)
        raise SystemExit("the server did not start")

    def ask(self, method, path, body=None, token=None, ip="10.0.0.1", timeout=60):
        """-> (status, answer, seconds). Status 0 = no answer. ip: the visitor's address, as Tailscale passes it on."""
        h = {"X-Forwarded-For": ip, "Content-Type": "application/json"}
        if token:
            h["Authorization"] = "Bearer " + token
        t0 = time.monotonic()
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            con.request(method, path, json.dumps(body) if body is not None else None, h)
            r = con.getresponse()
            raw = r.read()
            return r.status, json.loads(raw or b"null"), time.monotonic() - t0
        except (OSError, http.client.HTTPException, ValueError):
            if path == "/health" and timeout == 60:
                raise OSError from None
            return 0, None, time.monotonic() - t0
        finally:
            con.close()

    def memory(self) -> int:
        """The most memory it has used so far, in MB."""
        for line in Path(f"/proc/{self.p.pid}/status").read_text().splitlines():
            if line.startswith("VmHWM"):
                return int(line.split()[1]) // 1024
        return 0

    def stop(self):
        self.p.terminate()
        self.p.wait(30)
        self.tmp.cleanup()


def together(n: int, job) -> list:
    """job(0) ... job(n-1), all starting in the same moment."""
    gate, out = threading.Barrier(n), [None] * n

    def one(i):
        gate.wait()
        out[i] = job(i)

    l = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    for t in l:
        t.start()
    for t in l:
        t.join()
    return out


RESULTS = []


def report(name: str, good: bool, text: str):
    RESULTS.append(good)
    print(f"{'PASS' if good else 'FAIL'}  {name}: {text}", flush=True)


def signups(google: Google, folder: Path, name: str, ip):
    s = Server(folder, google)
    try:
        asked = google.asked
        ids = [google.token(f"p{i}") for i in range(PEOPLE)]
        r = together(PEOPLE, lambda i: s.ask("POST", "/auth/google", {"id_token": ids[i]}, ip=ip(i)))
        ok = [x for x in r if x[0] == 200 and x[2] < APP_WAITS]
        slow = max(x[2] for x in r)
        report(name, len(ok) == PEOPLE, f"{len(ok)} of {PEOPLE} got in, slowest {slow:.1f} s, "
               f"asked Google {google.asked - asked} times, other answers {sorted({x[0] for x in r} - {200})}")
        if len(ok) < PEOPLE:
            return
        # then all of them save for the first time, again in the same moment, and read it back
        data = [json.dumps({"pages": [{"id": i, "pad": "x" * 200_000}]}) for i in range(PEOPLE)]
        w = together(PEOPLE, lambda i: s.ask("PUT", "/sync", {"data": data[i], "ts": 1, "base": 0}, r[i][1]["token"], ip(i)))
        g = together(PEOPLE, lambda i: s.ask("GET", "/sync", None, r[i][1]["token"], ip(i)))
        own = sum(a[0] == 200 and b[0] == 200 and b[1]["data"] == d for a, b, d in zip(w, g, data))
        report(name + ", then saving", own == PEOPLE, f"{own} of {PEOPLE} saved and got their own data back, "
               f"slowest save {max(x[2] for x in w):.1f} s")
    finally:
        s.stop()


def bot(google: Google, folder: Path, name: str, method: str, path: str, body=None):
    """One address sends as much as it can for 5 seconds. Is it stopped, and does a normal person notice?"""
    s = Server(folder, google)
    try:
        tok = s.ask("POST", "/auth/google", {"id_token": google.token("normal")}, ip="10.0.0.1")[1]["token"]
        end, codes, lock = time.monotonic() + 5, {}, threading.Lock()

        def flood(_):
            while time.monotonic() < end:
                c = s.ask(method, path, body, "bad.token", "66.6.6.6")[0]
                with lock:
                    codes[c] = codes.get(c, 0) + 1

        t = threading.Thread(target=together, args=(20, flood))
        t.start()
        person = []
        while time.monotonic() < end:
            person.append(s.ask("GET", "/sync", None, tok, "10.0.0.1"))
            time.sleep(0.1)
        t.join()
        total, stopped = sum(codes.values()), codes.get(429, 0)
        ok = all(x[0] == 200 for x in person)
        report(name, ok and total - stopped <= 1300, f"{total} requests in 5 s, {total - stopped} let through; a normal "
               f"person meanwhile: {'all fine' if ok else 'ERRORS'}, usual wait {statistics.median(x[2] for x in person) * 1000:.0f} ms")
    finally:
        s.stop()


def big_uploads(google: Google, folder: Path):
    """30 people send the largest copy allowed in the same moment. Does a small request still get an answer?"""
    s = Server(folder, google)
    try:
        toks = [s.ask("POST", "/auth/google", {"id_token": google.token(f"b{i}")}, ip=f"10.3.0.{i}")[1]["token"] for i in range(30)]
        data = json.dumps({"x": "a" * (14 * 1024 * 1024)})
        out, waits = [], []
        t = threading.Thread(target=lambda: out.extend(together(
            30, lambda i: s.ask("PUT", "/sync", {"data": data, "ts": 1, "base": 0}, toks[i], f"10.3.0.{i}", 120))))
        t.start()
        while t.is_alive():
            waits.append(s.ask("GET", "/me", None, toks[0], "10.0.0.9", 30)[2])
            time.sleep(0.05)
        ok = sum(x[0] == 200 for x in out)
        report("30 big uploads at once", ok == 30 and max(waits) < 3 and s.memory() < 1000,
               f"{ok} of 30 saved, longest wait for everyone else {max(waits):.1f} s, memory {s.memory()} MB")
    finally:
        s.stop()


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--dir", default=str(Path(__file__).resolve().parent))
    folder = Path(a.parse_args().dir).resolve()
    google = Google()
    signups(google, folder, "100 sign-ups in one second", lambda i: f"10.1.0.{i}")
    signups(google, folder, "100 sign-ups from one network", lambda i: "10.2.0.1")
    bot(google, folder, "bot on sign-in", "POST", "/auth/google", {"id_token": "junk"})
    bot(google, folder, "bot on accounts", "GET", "/me")
    bot(google, folder, "bot on health", "GET", "/health")
    big_uploads(google, folder)
    print(f"{sum(RESULTS)} of {len(RESULTS)} passed")
    sys.exit(0 if all(RESULTS) else 1)


if __name__ == "__main__":
    main()
