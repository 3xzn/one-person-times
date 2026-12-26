"""Audit an exported calls CSV or open a local SQLite database read-only."""
import argparse
import csv
import json
import sqlite3
from collections import Counter
from pathlib import Path


def read_rows(path, since, until):
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            return [r for r in csv.DictReader(f) if since <= r["at"] < until]
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in db.execute(
            "SELECT * FROM calls WHERE at>=? AND at<? ORDER BY id", (since, until))]
    finally:
        db.close()


def report(label, rows, rate):
    def total(key):
        return sum(int(r[key]) for r in rows)
    yuan = sum(float(r["cents"]) for r in rows) * rate / 100
    print(f"{label}: n={len(rows)} in={total('tokens_in')} cached={total('tokens_cached')} "
          f"out={total('tokens_out')} CNY={yuan:.4f} ok={total('ok')}")
    attempts, results = [], Counter()
    for r in rows:
        try:
            note = json.loads(r.get("note") or "{}")
        except ValueError:
            continue
        if isinstance(note, dict) and note.get("attempts"):
            attempts.extend(note["attempts"])
            results[note.get("result", "-")] += 1
    if attempts:
        known = [a["reasoning"] for a in attempts if a.get("reasoning") is not None]
        print("  attempts", len(attempts), "length", sum(a.get("finish") == "length" for a in attempts),
              "empty", sum(a["status"] == "empty" for a in attempts),
              "reasoning", sum(known) if known else "unknown", "reported", len(known),
              "results", dict(results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--since", default="")
    parser.add_argument("--until", default="9999")
    parser.add_argument("--rate", type=float, default=7.2)
    parser.add_argument("--limit", type=int, default=900, help="historical judge output cap")
    args = parser.parse_args()
    rows = read_rows(args.path, args.since, args.until)
    if not rows:
        parser.error("empty window")
    print(rows[0]["at"], "..", rows[-1]["at"])
    report("calls", rows, args.rate)
    for purpose in sorted({r["purpose"] for r in rows}):
        report(purpose, [r for r in rows if r["purpose"] == purpose], args.rate)
    # Match nearest preceding initial call within this window. Never infer attempts as facts.
    previous, paired = {}, []
    for r in rows:
        if r["purpose"] == "judge":
            previous[r["item_id"]] = r
        elif r["purpose"] == "judge.retry" and r["item_id"] in previous:
            paired.append(previous.pop(r["item_id"]))
    report("judge before retry", paired, args.rate)
    print("exact multiples", dict(Counter(int(r["tokens_out"]) for r in paired
                                         if int(r["tokens_out"]) in [args.limit*i for i in (1, 2, 3)])))
    report("judge + retry", [r for r in rows if r["purpose"] in ("judge", "judge.retry")], args.rate)
    report("vision failed", [r for r in rows if r["purpose"] == "vision" and not int(r["ok"])], args.rate)


if __name__ == "__main__":
    main()
