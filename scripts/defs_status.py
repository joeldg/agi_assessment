#!/usr/bin/env python3
"""Which AGI definitions are in force for a reading, and is it the first reading under new ones? (FINAL_SPEC 8.3, 10.1)

    python3 scripts/defs_status.py [--date YYYY-MM-DD] [--root DIR]     # default date: today, Pacific

Prints one JSON object and never writes anything:
  date            the reading's date
  defsInForce     the `definitions` value of the last data/method.json changelog entry (in list order) that has
                  one and is dated before `date`; "1.0" if none. The method entry's own day stays on the old
                  definitions; the next day's reading is the first under the new ones.
  latestRunDefs   `defs` of the newest published reading dated before `date` (missing = "1.0"). Readings dated
                  `date` itself are ignored, so a same-day rerun still compares with yesterday.
  mode            "method-change" when latestRunDefs differs from defsInForce, else "steady"
  entry           the method entry in force {version, date, definitions, factors, rule}, or null
  prevPublished   {date, report, analysis?, defs} of that newest published reading, or null
  componentsFile  true when data/agi_components.json exists and parses with its eight parts
  definitionsVersion, adopted, definitionText, hypotheses
                  from data/agi_components.json (null when it is missing), for the workflow's DEFS_V2 block
  componentsError present only when the file exists but can't be used
  rederive        is a from-scratch re-derivation of the long-range numbers due? {due, why, last, since, standing}
                  Due when none is on record, when the last is REDERIVE_DAYS or more old, or when an AGI part's
                  status changed since it. `standing` is what it starts from: the previous reading's unrounded
                  ledger where it has one, else its published numbers. Null when there is no earlier reading.
  record          how our own short-range forecasts (data/forecasts.json) resolved, withdrawn ones left out:
                  {resolved, deadlinePassed}, each {n, yes, meanForecast, brier}. A "by <date>" question can
                  resolve early only as yes, so deadlinePassed is the fair set. Null when there is no such file.

A published reading is a runs.json entry with a `report` whose `comparable` isn't false (the chat baseline isn't).
Exit codes: 0 always when it can read method.json and runs.json; 2 when it can't. Stdlib only.
"""
import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REDERIVE_DAYS = 28   # the long-range numbers are re-derived from scratch at least this often


def today_pacific():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    except Exception:  # no tz database: fall back to the machine's clock (the routines run in Pacific time)
        return date.today().isoformat()


def _defs_in_force(method, day):
    """The definitions in force for a reading dated `day` (FINAL_SPEC 8.3). Same contract as sitekit.defs_in_force."""
    found = "1.0"
    for e in (method or {}).get("changelog") or []:
        if isinstance(e, dict) and e.get("definitions") and isinstance(e.get("date"), str) and e["date"] < day:
            found = str(e["definitions"])
    return found


def _entry_in_force(method, day):
    found = None
    for e in (method or {}).get("changelog") or []:
        if isinstance(e, dict) and e.get("definitions") and isinstance(e.get("date"), str) and e["date"] < day:
            found = e
    return found


def defs_in_force(method, day):
    """Use the shared helper in sitekit when it exists (one rule for the feed, check_data and this script)."""
    local = _defs_in_force(method, day)
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import sitekit  # noqa: E402
        shared = getattr(sitekit, "defs_in_force", None)
        value = shared(method, day) if callable(shared) else None
    except Exception:
        value = None
    if value is None:
        return local
    if value != local:
        print("defs_status: sitekit.defs_in_force gives %r, the local rule %r; using sitekit's" % (value, local),
              file=sys.stderr)
    return value


def published(runs):
    return [r for r in runs if isinstance(r, dict) and r.get("report") and r.get("comparable") is not False]


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def part_statuses(parts):
    """{part id: status} from data/agi_components.json's list, or from the snapshot a run carries (a dict by id)."""
    if isinstance(parts, dict):
        return {k: v.get("status") for k, v in parts.items() if isinstance(v, dict)}
    return {c.get("id"): c.get("status") for c in parts or [] if isinstance(c, dict)}


def standing(run):
    """The numbers a re-derivation starts from: the reading's unrounded ledger where it has one, else what it published."""
    ledger = run.get("ledger") or {}
    published_at = {"agi": run.get("agi") or {}, "B": (run.get("probs") or {}).get("B") or {}}
    out = {}
    for key, horizons in (("agi", ("y2030", "y2035")), ("B", ("now", "y2030", "y2035"))):
        raw = ledger.get(key) or {}
        out[key] = {h: _num(raw.get(h)) if _num(raw.get(h)) is not None else _num(published_at[key].get(h)) for h in horizons}
    return out


def rederive(before, parts, day):
    """Is a from-scratch re-derivation due? `before` is the published readings dated before `day`, oldest first."""
    if not before:
        return None
    last = next((r for r in reversed(before) if isinstance(r.get("rederivation"), dict)), None)
    if last is None:
        due, why = True, "the long-range numbers have not been re-derived from scratch since the first reading"
    else:
        days = (date.fromisoformat(day) - date.fromisoformat(last["date"])).days
        now, then = part_statuses(parts), part_statuses(last.get("components"))
        changed = sorted(k for k in now if k in then and now[k] != then[k])
        due = days >= REDERIVE_DAYS or bool(changed)
        why = "%d day(s) since the last re-derivation" % days
        if changed:
            why += "; AGI part status changed since then: " + ", ".join(changed)
    return {"due": due, "why": why, "last": last["date"] if last else None,
            "since": (last or before[0])["date"], "standing": standing(before[-1])}


def record(root, day):
    """How our own resolved short-range forecasts scored, all of them and those whose deadline has passed."""
    try:
        rows = json.loads((root / "data/forecasts.json").read_text(encoding="utf-8"))["forecasts"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    done = [f for f in rows if isinstance(f, dict) and isinstance(f.get("outcome"), bool) and _num(f.get("p")) is not None]

    def score(fs):
        if not fs:
            return {"n": 0}
        return {"n": len(fs), "yes": sum(f["outcome"] for f in fs), "meanForecast": round(sum(f["p"] for f in fs) / len(fs)),
                "brier": round(sum((f["p"] / 100 - f["outcome"]) ** 2 for f in fs) / len(fs), 3)}
    return {"resolved": score(done),
            "deadlinePassed": score([f for f in done if isinstance(f.get("deadline"), str) and f["deadline"] < day])}


def status(root, day):
    method = json.loads((root / "data/method.json").read_text(encoding="utf-8"))
    runs = json.loads((root / "data/runs.json").read_text(encoding="utf-8"))
    in_force = defs_in_force(method, day)
    entry = _entry_in_force(method, day)
    if entry is not None and str(entry.get("definitions")) != in_force:
        entry = None   # sitekit and the local rule disagree; never pair a value with the wrong entry
    before = [r for r in published(runs) if isinstance(r.get("date"), str) and r["date"] < day]
    prev = before[-1] if before else None
    latest = str(prev.get("defs") or "1.0") if prev else None
    out = {
        "date": day,
        "defsInForce": in_force,
        "latestRunDefs": latest,
        "mode": "method-change" if prev is not None and latest != in_force else "steady",
        "entry": ({k: entry.get(k) for k in ("version", "date", "definitions", "factors", "rule")} if entry else None),
        "prevPublished": ({k: v for k, v in (("date", prev.get("date")), ("report", prev.get("report")),
                                             ("analysis", prev.get("analysis")), ("defs", latest)) if v is not None}
                          if prev else None),
        "componentsFile": False,
        "definitionsVersion": None,
        "adopted": None,
        "definitionText": None,
        "hypotheses": None,
        "rederive": None,
        "record": record(root, day),
    }
    parts = []
    p = root / "data/agi_components.json"
    if p.exists():
        try:
            comp = json.loads(p.read_text(encoding="utf-8"))
            parts = comp.get("components")
            if not isinstance(parts, list) or len(parts) != 8:
                raise ValueError("it does not list the eight parts")
            out.update(componentsFile=True, definitionsVersion=comp.get("definitionsVersion"), adopted=comp.get("adopted"),
                       definitionText=(comp.get("definition") or {}).get("text"), hypotheses=comp.get("hypotheses"))
        except (ValueError, AttributeError) as exc:
            out["componentsError"] = "data/agi_components.json can't be used: %s" % exc
            parts = []
    out["rederive"] = rederive(before, parts, day)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Definitions in force for a reading (read-only).")
    ap.add_argument("--date", help="the reading's date, YYYY-MM-DD (default: today, Pacific)")
    ap.add_argument("--root", default=str(ROOT), help="repository root (default: this script's repo)")
    a = ap.parse_args(argv)
    day = a.date or today_pacific()
    try:
        day = datetime.strptime(day, "%Y-%m-%d").date().isoformat()
    except ValueError:
        ap.error("--date must be YYYY-MM-DD")
    try:
        out = status(Path(a.root).resolve(), day)
    except (OSError, ValueError) as exc:
        print("defs_status: can't read data/method.json or data/runs.json: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
