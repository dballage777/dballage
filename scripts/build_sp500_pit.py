"""Build a point-in-time (PIT) S&P 500 membership file from public Wikipedia data.

Source 1: an archived revision of "List of S&P 500 companies" that still carries
the "Selected changes" table (constituents at that date + dated add/remove log).
Source 2: the CURRENT page's constituents table (with "Date added"), used to
roll membership forward from the archived revision to today.

Reconstruction: start from the archived constituent set and walk the change log
BACKWARDS (an addition on D opens that name's window at D; a removal on D means
the name was a member until D-1). Names removed after the archived revision
(not on today's list) get end = revision date (exact date unknown - documented).

Output CSV columns: ticker,start,end (blank end = still a member), the format
v12/data/universe.py consumes. Also writes the CURRENT constituents as a static
list for the like-for-like biased comparison.

Limits (state them in every report): Wikipedia's change log is "selected" and
may miss some events; tickers are as listed (yfinance '-' for '.'); a removed
ticker may since have been RE-USED by another company (yfinance then returns the
wrong company) - the survivorship run reports price coverage per name.

    python scripts/build_sp500_pit.py --archived rev.html --current now.html --out config
"""
from __future__ import annotations

import argparse
import os

import pandas as pd


def _norm(t) -> str | None:
    if not isinstance(t, str) or not t.strip():
        return None
    return t.strip().upper().replace(".", "-")


def build(archived_html: str, current_html: str, revision_date: str):
    cons_then = pd.read_html(archived_html, attrs={"id": "constituents"})[0]
    changes = pd.read_html(archived_html, attrs={"id": "changes"})[0]
    changes.columns = ["date", "add", "add_name", "rem", "rem_name", "reason"]
    changes["date"] = pd.to_datetime(changes["date"], errors="coerce")
    changes = changes.dropna(subset=["date"]).sort_values("date", ascending=False)
    rev = pd.Timestamp(revision_date)
    changes = changes[changes["date"] <= rev]

    current = {_norm(t) for t in cons_then["Symbol"]} - {None}
    end = {}                      # ticker -> end date (None = member at revision)
    windows = []
    for _, c in changes.iterrows():
        d = c["date"]
        a, r = _norm(c["add"]), _norm(c["rem"])
        if a and a in current:
            windows.append((a, d, end.get(a)))
            current.discard(a)
        if r:
            current.add(r)
            end[r] = d - pd.Timedelta(days=1)
    earliest = changes["date"].min()
    for t in current:                                     # members since before the log
        windows.append((t, pd.NaT, end.get(t)))

    # roll forward from the revision to today using the current page
    now = pd.read_html(current_html, attrs={"id": "constituents"})[0]
    now_set = {_norm(t) for t in now["Symbol"]} - {None}
    added_on = {_norm(r["Symbol"]): pd.to_datetime(r["Date added"], errors="coerce")
                for _, r in now.iterrows()}
    then_set = {_norm(t) for t in cons_then["Symbol"]} - {None}
    out = []
    for t, s, e in windows:
        if e is None and t not in now_set:                # removed after the revision
            e = rev
        out.append((t, s, e))
    for t in sorted(now_set - then_set):                  # added after the revision
        s = added_on.get(t)
        out.append((t, s if pd.notna(s) and s > rev else rev + pd.Timedelta(days=1), None))
    df = pd.DataFrame(out, columns=["ticker", "start", "end"]).sort_values(["ticker", "start"])
    meta = {"revision_date": str(rev.date()), "log_start": str(earliest.date()),
            "n_change_events": int(len(changes)), "n_windows": int(len(df)),
            "n_tickers": int(df["ticker"].nunique()), "n_current": int(len(now_set))}
    return df, sorted(now_set), meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--archived", required=True)
    ap.add_argument("--current", required=True)
    ap.add_argument("--revision-date", default="2026-07-21")
    ap.add_argument("--out", default="config")
    a = ap.parse_args()
    df, now, meta = build(a.archived, a.current, a.revision_date)
    os.makedirs(a.out, exist_ok=True)
    fmt = lambda x: "" if pd.isna(x) else pd.Timestamp(x).strftime("%Y-%m-%d")
    p = os.path.join(a.out, "universe_sp500_pit.csv")
    with open(p, "w") as f:
        f.write("ticker,start,end\n")
        f.write(f"# S&P 500 point-in-time membership rebuilt from Wikipedia ({meta}).\n")
        for _, r in df.iterrows():
            f.write(f"{r['ticker']},{fmt(r['start'])},{fmt(r['end'])}\n")
    q = os.path.join(a.out, "universe_sp500_current.txt")
    with open(q, "w") as f:
        f.write("\n".join(now) + "\n")
    print(meta, "->", p, q)


if __name__ == "__main__":
    main()
