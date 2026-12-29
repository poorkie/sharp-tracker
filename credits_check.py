"""Free credit check: /v4/sports costs 0 credits and returns x-requests-remaining. Saves it to
state/ev_meta.json so the ladders' low-credit pause lifts as soon as new credits arrive."""
import json, os, requests
from pathlib import Path
r = requests.get("https://api.the-odds-api.com/v4/sports", params={"apiKey": os.environ["ODDS_API_KEY"]}, timeout=30)
left, used = r.headers.get("x-requests-remaining"), r.headers.get("x-requests-used")
print("status", r.status_code, "remaining", left, "used", used)
p = Path("state/ev_meta.json")
m = json.loads(p.read_text()) if p.exists() else {}
if left is not None:
    m["credits_remaining"] = int(float(left))
    p.write_text(json.dumps(m, indent=1))
Path("CREDITS.txt").write_text(f"remaining {left}\nused {used}\n")
