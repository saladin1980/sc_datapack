"""
Pack duplicate check
====================
Reads the exported JSON files in REPORTS_DIR/JSON and looks for records that
share an id. One duplicate id can make a site build fail (2026-12-20: the
ground vehicle build died on `rsi-ursa` twice, and the site lost every ground
vehicle until the next run).

  python SCRIPTS/pipeline/check_pack.py        # exit 1 if a strict file has duplicates

A duplicate in a strict file makes this script (and runner.py) exit with an
error and say "Do not upload this pack". The JSON files are already written
by then, so the check does not delete them. Components are only listed: their known extra
rows are removed later by clean_component_norm_dupes() on the site side.
The record lists are flattened the same way the upload form flattens them.
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config.settings import REPORTS_DIR


def _cat_items(cats, key="items"):
    out = []
    for c in cats or []:
        out.extend(c.get(key) or [])
    return out


# file -> (how to get the records, id field, strict?)
CHECKS = {
    "ships.json":           (lambda d: d.get("ships") or [],                               "id",         True),
    "ground_vehicles.json": (lambda d: (d.get("vehicles") or {}).get("list") or [],        "id",         True),
    "armor.json":           (lambda d: _cat_items((d.get("armor") or {}).get("slots")),     "class-name", True),
    "weapons.json":         (lambda d: _cat_items((d.get("weapons") or {}).get("categories")), "class-name", True),
    "items.json":           (lambda d: _cat_items((d.get("items") or {}).get("categories")),   "class-name", True),
    "mining_gear.json":     (lambda d: _cat_items((d.get("mining-gear") or {}).get("categories")), "class-name", True),
    "components.json":      (lambda d: _cat_items((d.get("components") or {}).get("categories")), "code", False),
}


def check_file(path, get_records, id_field):
    """Return (record_count, missing_id_count, {id: [records...]} for ids seen more than once)."""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    records = get_records(data or {})
    ids = [r.get(id_field) if isinstance(r, dict) else None for r in records]
    missing = sum(1 for i in ids if i in (None, ""))
    counts = Counter(i for i in ids if i not in (None, ""))
    dupes = {i: [r for r in records if isinstance(r, dict) and r.get(id_field) == i]
             for i, n in counts.items() if n > 1}
    return len(records), missing, dupes


def run(json_dir):
    """Print the report. Return the number of problems that should stop the export."""
    print(f"\nPack check: {json_dir}")
    problems = 0
    for name, (get_records, id_field, strict) in CHECKS.items():
        path = json_dir / name
        if not path.exists():
            print(f"  {name}: MISSING")
            problems += 1
            continue
        try:
            total, missing, dupes = check_file(path, get_records, id_field)
        except json.JSONDecodeError as e:
            print(f"  {name}: NOT READABLE ({e})")
            problems += 1
            continue
        except Exception as e:  # valid JSON, but not laid out the way the upload form expects
            print(f"  {name}: UNEXPECTED SHAPE ({type(e).__name__}: {e})")
            problems += 1
            continue
        if total == 0:
            print(f"  {name}: NO RECORDS")
            problems += 1
            continue
        line = f"  {name}: {total} records, {len(dupes)} duplicate {id_field}(s)"
        if missing:
            line += f", {missing} without {id_field}"
        if dupes and not strict:
            line += "  (known, cleaned later on the site, not stopping)"
        print(line)
        if strict:
            for i, recs in sorted(dupes.items()):
                same = all(r == recs[0] for r in recs[1:])
                print(f"      {i}: {len(recs)} times, {'identical' if same else 'DIFFERENT'}")
            problems += len(dupes)
    if problems:
        print(f"\nPACK CHECK FAILED: {problems} problem(s). Do not upload this pack.")
    else:
        print("\nPack check passed.")
    sys.stdout.flush()
    return problems


if __name__ == "__main__":
    sys.exit(1 if run(REPORTS_DIR / "JSON") else 0)
