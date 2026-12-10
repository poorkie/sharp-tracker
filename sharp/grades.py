"""Grade A / Grade B for smart-money picks. Rules fixed on 2026-12-02,
before the picks they grade, so the record by grade is a fair test.

Pre-game (Live tab) Grade A needs all three:
  - 3+ different Elite bettors (people, linked wallets count once)
  - price at or below the sportsbooks' no-vig fair price (when books have it)
  - price within 3c of the Elites' average entry
In-game Grade A: price within 3c of the Elite's, and either
  - Dota 2 / LoL / tennis with 2+ Elites on the same side, or
  - any sport with 3+ Elites on the same side.
An in-game pick starts as B and is upgraded when the 2nd/3rd Elite joins;
its Grade A record uses the price at the moment of the upgrade.
Everything else is Grade B.
"""
from __future__ import annotations

RULES_SINCE = "2026-12-02T16:00:00+00:00"
GOOD_INGAME = {"dota2", "lol", "atp", "wta"}
MARGIN = 0.03


def pregame(e: dict) -> tuple[str, list[str]]:
    why = []
    people = e.get("n_people", e.get("n_wallets", 0))
    if people < 3:
        why.append(f"{people} Elite bettors (A needs 3+)")
    if e.get("book_fair") is not None and e["entry_price"] > e["book_fair"]:
        why.append("price above the sportsbooks' fair price")
    if e.get("max_prob") is not None and e["entry_price"] > e["max_prob"] + 1e-9:
        why.append("price more than 3c above the Elites' entry")
    return ("B" if why else "A"), why


PLUS_MIN = 4      # Grade A with this many Elite bettors or more is shown as A+


def is_plus(e: dict) -> bool:
    """A+ = a Grade A pre-game pick with 4+ Elite bettors (a label, not a separate rule set)."""
    return e.get("grade") == "A" and e.get("n_people", e.get("n_wallets", 0)) >= PLUS_MIN


def label(e: dict) -> str | None:
    return "A+" if is_plus(e) else e.get("grade")


def ingame_upgrade(e: dict, n_elites: int, price: float, joining_elite_price: float) -> bool:
    """Should this in-game pick become Grade A now?"""
    if e.get("grade") == "A":
        return False
    qualifies = n_elites >= 3 or (n_elites >= 2 and e["sport"] in GOOD_INGAME)
    ref = min(e["elite_price"], joining_elite_price)
    return qualifies and price - ref <= MARGIN + 1e-9


def pnl_at(price: float, result: str) -> float | None:
    if result == "WIN":
        return round(100 * (1 - price) / price, 2)
    if result == "LOSS":
        return -100.0
    if result == "VOID":
        return 0.0
    return None


def summary(rows: list, price_key: str) -> dict:
    done = [r for r in rows if r.get("result") in ("WIN", "LOSS")]
    pnl = sum(pnl_at(r[price_key] if r.get(price_key) is not None else r.get("entry_price", r.get("fill_price")),
                     r["result"]) for r in done)
    w = sum(r["result"] == "WIN" for r in done)
    return {"n": len(done), "w": w, "l": len(done) - w, "units": round(pnl / 100, 2),
            "roi": round(pnl / (100 * len(done)), 4) if done else 0.0,
            "pending": sum(r.get("result") is None for r in rows)}
