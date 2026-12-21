"""Real-time in-game watcher (runs 24/7 on Railway, ~$5/month).

The 10-minute GitHub scan logs in-game picks about 3 minutes after the
Elite bet, and in-game prices move a lot in 3 minutes (live picks paid
3.9c more than the Elite on average). This worker checks live games every
few seconds, so picks are logged at the price you could buy at seconds
after the Elite bet.

Each loop (every POLL_SECONDS):
  - pull trades on games in progress (same Data API the scan uses)
  - find Elite in-game BUYs with the same rules as the scan (ingame.detect)
  - log a paper pick at the best ask right now (ingame.record), marked
    source="live", send a push alert if NTFY_TOPIC is set, and save the
    pick to state/live_picks.json in the GitHub repo. The next scan merges
    it into the in-game record.
Every REFRESH_MINUTES it reloads graded wallets, existing picks and the
list of live games.

Environment:
  GITHUB_TOKEN   fine-grained token, Contents read/write on the repo
  GITHUB_REPO    e.g. poorkie/sharp-tracker
  NTFY_TOPIC     optional, for phone alerts
  POLL_SECONDS   default 8
  DRY_RUN=1      log picks but don't write to GitHub
  RUN_MINUTES    stop after N minutes (for testing); default runs forever
"""
from __future__ import annotations

import base64
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml

from sharp import api, autobet, ingame, markets, notify

ROOT = Path(__file__).parent
log = logging.getLogger("worker")

REPO = os.environ.get("GITHUB_REPO", "poorkie/sharp-tracker")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
POLL = int(os.environ.get("POLL_SECONDS", "8"))
REFRESH_MIN = int(os.environ.get("REFRESH_MINUTES", "10"))
DRY = os.environ.get("DRY_RUN") == "1"
RUN_MIN = float(os.environ.get("RUN_MINUTES", "0"))
LIVE_FILE = "state/live_picks.json"
BET_FILE = "state/autobets.json"
SHADOW_FILE = "state/autobets_shadow.json"     # practice test: every in-game pick (Dec 20)
KEEP = 1000


# ---------------- GitHub storage ----------------

def gh_headers() -> dict:
    h = {"Accept": "application/vnd.github+json", "User-Agent": "sharp-worker"}
    if TOKEN:
        h["Authorization"] = f"Bearer {TOKEN}"
    return h


def gh_read(path: str, default):
    """Read a JSON file from the repo. Returns (data, sha)."""
    r = requests.get(f"https://api.github.com/repos/{REPO}/contents/{path}",
                     headers=gh_headers(), timeout=30)
    if r.status_code == 404:
        return default, None
    r.raise_for_status()
    body = r.json()
    if body.get("content") and body.get("encoding") == "base64":
        return json.loads(base64.b64decode(body["content"])), body["sha"]
    # files over 1 MB: fetch the raw bytes
    raw = requests.get(body["download_url"], timeout=60)
    raw.raise_for_status()
    return raw.json(), body["sha"]


def gh_raw(path: str, default):
    """Big public files: raw download (no size limit, no API quota)."""
    r = requests.get(f"https://raw.githubusercontent.com/{REPO}/main/{path}", timeout=60)
    if r.status_code == 404:
        return default
    r.raise_for_status()
    return r.json()


def gh_write(path: str, data, sha: str | None, msg: str) -> str | None:
    body = {"message": msg, "content": base64.b64encode(
        json.dumps(data, indent=1, sort_keys=True).encode()).decode()}
    if sha:
        body["sha"] = sha
    r = requests.put(f"https://api.github.com/repos/{REPO}/contents/{path}",
                     headers=gh_headers(), json=body, timeout=30)
    r.raise_for_status()
    return r.json()["content"]["sha"]


def save_bets(entries: list[dict], path: str = BET_FILE) -> None:
    """Append auto-bet log entries to state/autobets.json (keeps grading done by the scan)."""
    if DRY or not entries:
        return
    for attempt in range(4):
        try:
            cur, sha = gh_read(path, [])
            have = {e["pick_id"] for e in cur}
            add = [e for e in entries if e["pick_id"] not in have]
            if not add:
                return
            cur.extend(add)
            gh_write(path, cur[-3000:], sha, f"auto-bet {entries[-1].get('pick', '')}")
            return
        except requests.HTTPError as e:
            log.warning("save bets failed (%s), retry %d", e, attempt + 1)
            time.sleep(2 + attempt * 3)
    problem("saving auto-bets", f"could not save {len(entries)} auto-bet entries to GitHub")


def save_live(new: list[dict]) -> None:
    """Append new picks to state/live_picks.json (retry on a race)."""
    if DRY:
        log.info("DRY_RUN: not saving %d picks", len(new))
        return
    for attempt in range(4):
        try:
            cur, sha = gh_read(LIVE_FILE, [])
            by_id = {e["id"]: i for i, e in enumerate(cur)}
            changed = False
            for e in new:
                i = by_id.get(e["id"])
                if i is None:
                    cur.append(e)
                    changed = True
                elif len(e.get("elite_wallets") or []) > len(cur[i].get("elite_wallets") or []) \
                        or (e.get("grade") == "A" and cur[i].get("grade") != "A"):
                    cur[i] = e
                    changed = True
            if not changed:
                return
            gh_write(LIVE_FILE, cur[-KEEP:], sha, f"live pick {new[-1]['pick']}")
            return
        except requests.HTTPError as e:
            log.warning("save failed (%s), retry %d", e, attempt + 1)
            time.sleep(2 + attempt * 3)
    problem("saving picks", f"could not save {len(new)} live picks to GitHub")


# ---------------- problem alerts ----------------

_CHANNELS: list[str] = []
_last_problem: dict[str, float] = {}
ERR_FILE = "state/worker_errors.json"


def problem(kind: str, msg: str, cooldown: float = 3600) -> None:
    """Phone alert + error log for something that needs a look. Same kind of
    problem alerts at most once an hour."""
    log.error("PROBLEM %s: %s", kind, msg)
    if time.time() - _last_problem.get(kind, 0) < cooldown:
        return
    _last_problem[kind] = time.time()
    if _CHANNELS:
        try:
            notify.send(_CHANNELS, f"⚠️ Watcher problem: {kind}",
                        f"{msg[:400]}\n\nTell Claude: \"check the watcher errors\"", "https://sharpersharp.com/#ingame")
        except Exception:
            pass
    if DRY:
        return
    try:
        cur, sha = gh_read(ERR_FILE, [])
        cur.append({"at": datetime.now(timezone.utc).isoformat(), "kind": kind, "msg": msg[:1000]})
        gh_write(ERR_FILE, cur[-300:], sha, f"watcher problem: {kind}")
    except Exception as e:
        log.error("could not save problem log: %s", e)


# ---------------- main loop ----------------

class State:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.grades: dict = {}
        self.live: dict = {}
        self.book: list = []          # scan picks + live picks, for conflict checks
        self.loaded_at = 0.0
        self.loops = self.trades_seen = self.elite_seen = 0
        self.bets: list = []
        self.shadow: list = []
        self.kalshi = None
        self.status_at = 0.0
        self.alerted: set = set()

    def refresh(self) -> None:
        now = datetime.now(timezone.utc)
        wallets = gh_raw("state/wallets.json", {})
        self.grades = {w: v["grades"] for w, v in wallets.items()}
        scan_book = gh_raw("state/ingame.json", [])
        live_book, _ = gh_read(LIVE_FILE, [])
        seen = {(e["cid"], e["idx"]) for e in self.book}
        def better(a, b):
            ka = (a.get("grade") == "A", len(a.get("elite_wallets") or []), a.get("result") is not None)
            kb = (b.get("grade") == "A", len(b.get("elite_wallets") or []), b.get("result") is not None)
            return a if ka >= kb else b
        merged = {}
        for e in scan_book + live_book:
            merged[e["id"]] = better(merged[e["id"]], e) if e["id"] in merged else e
        # keep picks made since the last refresh that GitHub doesn't show yet
        for e in self.book:
            merged[e["id"]] = better(merged[e["id"]], e) if e["id"] in merged else e
        self.book = list(merged.values())
        self.alerted |= {e["id"] for e in self.book if e.get("grade") == "A"}
        bets, _ = gh_read(BET_FILE, [])
        have = {b["pick_id"] for b in bets}
        self.bets = bets + [b for b in self.bets if b["pick_id"] not in have]
        sh, _ = gh_read(SHADOW_FILE, [])
        have = {b["pick_id"] for b in sh}
        self.shadow = sh + [b for b in self.shadow if b["pick_id"] not in have]
        if self.kalshi is None:
            try:
                self.kalshi = autobet.Kalshi.from_env()
            except Exception as e:
                problem("Kalshi key", f"Kalshi key could not be loaded: {e}")
        a = self.cfg.get("autobet") or {}
        log.info("auto-bet: %s, mode %s, Kalshi key %s", "on" if a.get("enabled") else "off",
                 os.environ.get("AUTOBET_MODE") or a.get("mode", "practice"), "loaded" if self.kalshi else "not set")
        live_list: list = []
        markets.upcoming_markets(self.cfg, now, live_list)
        self.live = {m["condition_id"]: m for m in live_list}
        self.loaded_at = time.time()
        n_elite = sum(any(g.get("tier") == "ELITE" for g in v.values()) for v in self.grades.values())
        log.info("refreshed: %d live markets, %d Elite wallets, %d picks known (%d before)",
                 len(self.live), n_elite, len(self.book), len(seen))
        if time.time() - self.status_at > 3600 and not DRY:
            a = self.cfg.get("autobet") or {}
            bal = None
            if self.kalshi:
                try:
                    bal = self.kalshi.balance()
                    log.info("Kalshi key works: balance $%.2f", bal)
                except Exception as e:
                    bal = f"error: {str(e)[:150]}"
                    problem("Kalshi key", f"Kalshi key check failed: {e}")
            status = {"alive_at": now.isoformat(), "live_markets": len(self.live), "elite_wallets": n_elite,
                      "kalshi_balance": bal,
                      "autobet": (os.environ.get("AUTOBET_MODE") or a.get("mode", "practice")) if a.get("enabled") else "off",
                      "kalshi_key": bool(self.kalshi), "alerts": bool(os.environ.get("NTFY_TOPIC"))}
            try:
                prev, sha = gh_read("state/worker_status.json", {})
                try:
                    age = (now - datetime.fromisoformat(prev.get("alive_at"))).total_seconds()
                except Exception:
                    age = 1e9
                same = all(prev.get(k) == status.get(k) for k in ("autobet", "kalshi_key", "alerts"))
                if age < 3600 and same:
                    self.status_at = time.time() - (3600 - age)      # next check-in on schedule
                    raise StopIteration
                gh_write("state/worker_status.json", status, sha, "watcher check-in")
                self.status_at = time.time()
                log.info("GitHub save check: OK (token can save picks)")
            except StopIteration:
                pass
            except Exception as e:
                detail = ""
                if isinstance(e, requests.HTTPError) and e.response is not None:
                    try:
                        detail = e.response.json().get("message", "")
                    except Exception:
                        detail = e.response.text[:120]
                problem("GitHub token", f"GitHub save check failed: {e} | GitHub says: {detail} | token "
                        + (f"present ({len(TOKEN)} chars)" if TOKEN else "MISSING in this deployment"))


def loop_once(st: State, channels: list[str]) -> list[dict]:
    cfg = st.cfg
    ig = cfg["ingame"]
    now = datetime.now(timezone.utc)
    if not st.live:
        return []
    since = int((now - timedelta(minutes=ig["max_delay_minutes"] + 5)).timestamp())
    trades = api.trades_for_conditions(list(st.live), ig["min_usd"] / 4, since, max_rows=5000)
    sigs = ingame.detect(trades, st.live, st.grades, {}, st.book, now, cfg)
    # only act on fresh bets: older ones were (or will be) handled by the scan
    # Polymarket's trade feed runs ~1-2 min behind. New picks: act on bets up to
    # live_max_delay_s old (older ones are left to the 10-minute scan). Elites
    # joining a pick we already have: always count them, so the 2nd/3rd Elite
    # can upgrade the pick (and trigger an auto-bet) here, not only in the scan.
    have = {(e["cid"], e["idx"]) for e in st.book}
    fresh = [s for s in sigs if (s["cid"], s["idx"]) in have
             or int(now.timestamp()) - s["ts_last"] <= ig.get("live_max_delay_s", 300)]
    st.loops += 1
    st.trades_seen = len(trades)
    st.elite_seen += len(fresh)
    before = {e["id"]: len(e.get("elite_wallets") or []) for e in st.book}
    new = ingame.record(st.book, fresh, st.live, now, cfg)
    # auto-bet: new picks, or picks another Elite just joined
    grew = [e for e in st.book if e["id"] in before and len(e.get("elite_wallets") or []) > before[e["id"]]]
    placed, bet_of = [], {}
    for e in {x["id"]: x for x in new + grew}.values():
        b = autobet.maybe_bet(e, st.live.get(e["cid"]), cfg, st.bets, st.kalshi, now)
        if b:
            placed.append(b)
            bet_of[e["id"]] = b
            if (b.get("skipped") or "").startswith("order error"):
                problem("Kalshi order", f"{e['pick']}: {b['skipped']}", cooldown=600)
            if b.get("filled") and channels:
                verb = "Practice bet" if b["mode"] != "live" else "BET PLACED"
                notify.send(channels, f"{verb}: {e['pick']}",
                            f"{b['filled']} contracts @ {b.get('avg_price')} on Kalshi (limit {b.get('limit')}), "
                            f"{b['elites']} Elites. {e.get('event_title', '')}", e["url"])
    save_bets(placed)
    # practice test of betting every in-game pick (never sends orders)
    shadow = []
    for e in new:
        try:
            b = autobet.shadow_bet(e, st.live.get(e["cid"]), cfg, st.shadow, now)
        except Exception as ex:
            log.warning("shadow bet failed: %s", ex)
            b = None
        if b:
            shadow.append(b)
    save_bets(shadow, SHADOW_FILE)
    for e in new:
        e["source"] = "live"
        log.info("PICK %s %s @ %.2f (Elite %.2f, %ds after)", e["sport"], e["pick"],
                 e["fill_price"], e["elite_price"], e["delay_s"])
        if channels and e.get("grade", "B") in ig.get("alert_grades", ["A"]) and e["id"] not in st.alerted:
            st.alerted.add(e["id"])
            title, body = ingame.format_alert(e)
            b = bet_of.get(e["id"]) or next((x for x in st.bets if x["pick_id"] == e["id"]), None)
            if b and b.get("filled"):
                body += f"\n✅ Auto-bet: {b['filled']} @ {b.get('avg_price')} on Kalshi ({b['mode']})"
            elif b and b.get("skipped"):
                body += f"\n⏸ Auto-bet skipped: {b['skipped']}"
            else:
                why = autobet.eligible(e, cfg) if (cfg.get("autobet") or {}).get("enabled") else "auto-bet is off"
                body += f"\n⏸ No auto-bet: {why or 'checking Kalshi'}"
            notify.send(channels, title, body, e["url"])
    if new:
        save_live(new)
    return new


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    channels = ["ntfy"] if os.environ.get("NTFY_TOPIC") else []
    _CHANNELS[:] = channels
    log.info("GITHUB_TOKEN %s, GITHUB_REPO %s, NTFY_TOPIC %s", f"present ({len(TOKEN)} chars)" if TOKEN else "MISSING",
             REPO, "set" if os.environ.get("NTFY_TOPIC") else "MISSING")
    if not TOKEN and not DRY:
        log.warning("GITHUB_TOKEN not set: picks can't be saved (set DRY_RUN=1 to silence)")
    st = State(cfg)
    started = time.time()
    total = 0
    while True:
        try:
            if time.time() - st.loaded_at > REFRESH_MIN * 60:
                if st.loops:
                    log.info("alive: %d checks in the last %d min, %d recent trades on live games, "
                             "%d fresh Elite bets", st.loops, REFRESH_MIN, st.trades_seen, st.elite_seen)
                st.loops = st.elite_seen = 0
                st.refresh()
            t0 = time.time()
            total += len(loop_once(st, channels))
            took = time.time() - t0
        except Exception as e:
            log.exception("loop error: %s", e)
            st.errors_in_row = getattr(st, "errors_in_row", 0) + 1
            if st.errors_in_row >= 5:
                problem("crash loop", f"{st.errors_in_row} errors in a row; last: {type(e).__name__}: {e}")
            took = 0
            time.sleep(20)
            continue
        st.errors_in_row = 0
        if RUN_MIN and time.time() - started > RUN_MIN * 60:
            log.info("RUN_MINUTES reached; %d picks this run", total)
            return
        time.sleep(max(1.0, POLL - took))


if __name__ == "__main__":
    main()
