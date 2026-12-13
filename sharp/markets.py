"""Find upcoming single-game markets on Polymarket."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from . import api

log = logging.getLogger(__name__)
DATE_IN_SLUG = re.compile(r"(\d{4}-\d{2}-\d{2})")


def parse_time(v) -> datetime | None:
    if not v or not isinstance(v, str):
        return None
    s = v.strip().replace("Z", "+00:00").replace(" ", "T", 1)
    if re.search(r"[+-]\d{2}$", s):
        s += ":00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def market_type(m: dict) -> str:
    t = (m.get("sportsMarketType") or "").lower()
    if t:
        return t
    q = (m.get("question") or "").lower()
    outs = [o.lower() for o in api.parse_json_list(m.get("outcomes"))]
    if "over" in outs or "o/u" in q or "total" in q:
        return "totals"
    if "spread" in q or re.search(r"\([+-]\d", q):
        return "spreads"
    return "moneyline"


def game_start(m: dict, ev: dict) -> datetime | None:
    for v in (m.get("gameStartTime"), ev.get("startTime"), ev.get("gameStartTime"),
              m.get("eventStartTime")):
        dt = parse_time(v)
        if dt:
            return dt
    mt = DATE_IN_SLUG.search(ev.get("slug") or "")
    return parse_time(mt.group(1) + "T23:00:00+00:00") if mt else None


LINE = re.compile(r"([+-]?\d+(?:\.\d+)?)")


def pick_label(m: dict, idx: int, outcome: str | None = None) -> str:
    """Readable pick: 'Knicks', 'Knicks -4.5', 'Over 221.5'."""
    outs = m.get("outcomes") or []
    name = outcome or (outs[idx] if idx < len(outs) else "")
    q = m.get("question") or ""
    mt = m.get("market_type")
    if mt == "totals":
        ln = re.search(r"O/U\s*(\d+(?:\.\d+)?)", q, re.I) or LINE.search(q.split(":")[-1])
        return f"{name} {ln.group(1)}" if ln else name
    if mt and mt.startswith("child"):
        g = re.search(r"\b(game|map)\s*(\d+)", q, re.I)
        return f"{name} (Map {g.group(2)})" if g else name
    if mt == "spreads":
        mm = re.search(r"([^:(]+?)\s*\(([+-]?\d+(?:\.\d+)?)\)", q)
        if mm:
            team, line = mm.group(1).strip(), float(mm.group(2))
            if team.lower() not in name.lower() and name.lower() not in team.lower():
                line = -line
            return f"{name} {line:+g}"
    if name in ("Yes", "No") and q:
        # soccer 3-way markets are Yes/No questions; a bare "No" is unreadable
        w = re.search(r"^Will (.+?) win\b", q, re.I)
        if w:
            team = w.group(1).strip()
            return f"{team} to win" if name == "Yes" else f"{team} not to win"
        if re.search(r"\bdraw\b", q, re.I):
            return "Draw" if name == "Yes" else "No draw"
    return name


def upcoming_markets(cfg: dict, now: datetime, live_out: list | None = None) -> list[dict]:
    """Markets for games that haven't started. If live_out is given, markets
    for games in progress (per cfg["ingame"]) are appended to it as well."""
    horizon = now + timedelta(hours=cfg["lookahead_hours"])
    wanted = set(cfg["market_types"])
    ig = cfg.get("ingame") or {}
    ig_types = set(ig.get("market_types", []))
    ig_skip = set(ig.get("skip_sports", []))
    ig_hours = timedelta(hours=ig.get("max_hours_after_start", 6))
    out: list[dict] = []
    by_tag: dict[str, list] = {}
    for sport, scfg in cfg["sports"].items():
        tags = (scfg or {}).get("tag", sport)
        tags = tags if isinstance(tags, list) else [tags]
        events = []
        for tag in tags:  # try each tag until one has games for this league
            if tag not in by_tag:
                try:
                    by_tag[tag] = api.events_by_tag(tag)
                except Exception as e:  # one league failing shouldn't kill the run
                    log.error("events for %s failed: %s", tag, e)
                    by_tag[tag] = []
            hits = [ev for ev in by_tag[tag] if (ev.get("slug") or "").startswith(sport + "-")]
            if hits:
                events = hits
                break
        before = len(out)
        for ev in events:
            slug = ev.get("slug") or ""
            if not slug.startswith(sport + "-") or not DATE_IN_SLUG.search(slug):
                continue
            for m in ev.get("markets") or []:
                if m.get("closed") or not m.get("conditionId"):
                    continue
                start = game_start(m, ev)
                if not start:
                    continue
                mt = market_type(m)
                if (live_out is not None and ig.get("enabled") and sport not in ig_skip
                        and mt in ig_types and start <= now <= start + ig_hours):
                    live_out.append({
                        "condition_id": m["conditionId"],
                        "question": m.get("question") or ev.get("title"),
                        "event_title": ev.get("title") or m.get("question"),
                        "event_slug": slug, "sport": sport, "market_type": mt,
                        "outcomes": api.parse_json_list(m.get("outcomes")),
                        "prices": [float(p) for p in api.parse_json_list(m.get("outcomePrices"))],
                        "tokens": api.parse_json_list(m.get("clobTokenIds")),
                        "game_start": start.isoformat(),
                        "url": f"https://polymarket.com/event/{slug}",
                    })
                if mt not in wanted or not (now < start <= horizon):
                    continue
                out.append({
                    "condition_id": m["conditionId"],
                    "question": m.get("question") or ev.get("title"),
                    "event_title": ev.get("title") or m.get("question"),
                    "event_slug": slug,
                    "sport": sport,
                    "market_type": market_type(m),
                    "outcomes": api.parse_json_list(m.get("outcomes")),
                    "prices": [float(p) for p in api.parse_json_list(m.get("outcomePrices"))],
                    "game_start": start.isoformat(),
                    "url": f"https://polymarket.com/event/{slug}",
                })
        log.info("%s: %d events, %d upcoming game markets", sport, len(events), len(out) - before)
    log.info("%d upcoming markets", len(out))
    return out
