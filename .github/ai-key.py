"""Put the tajmi3 AI key into a built copy of index.html.

The key lives only in the repo secret TAJMI3_AI_KEY (Settings > Secrets and variables > Actions),
never in the code. It is stored reversed and base64-encoded so it is not plain text in the page.
Without the secret the page is left as is, and the AI asks for a personal key instead.
Usage: python3 .github/ai-key.py <path/to/index.html> [...more files]
"""
import base64, os, sys

key = os.environ.get("TAJMI3_AI_KEY", "").strip()
if not key:
    print("TAJMI3_AI_KEY is not set: tajmi3 AI stays without a built-in key")
    sys.exit(0)
enc = base64.b64encode(key[::-1].encode()).decode()
for f in sys.argv[1:]:
    s = open(f, encoding="utf-8").read()
    if s.count("const AI_K='';") != 1:
        sys.exit(f"{f}: AI_K placeholder not found")
    open(f, "w", encoding="utf-8").write(s.replace("const AI_K='';", f"const AI_K='{enc}';"))
    print(f"{f}: tajmi3 AI key added")
