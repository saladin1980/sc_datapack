"""
export_json.py -- Shared JSON export utility for the SC DataPack pipeline.
========================================================================
Each report script calls write_json() after building its data list.

Output directory: reports/JSON/
  ships.json           -- ships with loadout and insurance
  components.json      -- equippable ship components
  armor.json           -- player armor pieces
  weapons.json         -- ship + FPS weapons + attachments
  ground_vehicles.json -- ground vehicles
  items.json           -- consumables, food, melee, tools, etc.
  shops.json           -- shop inventory entries (flat join table: shop x item)
  mining.json          -- elements, rock compositions, planet mineables (multi-section)
  mining_gear.json     -- ship mining lasers, active/passive modules, FPS gadgets
  crafting.json        -- crafting blueprints with materials + stat modifier ranges
  loot_tables.json     -- loot tables by location category with resolved archetypes

Schema envelope (all files):
  {
    "meta": {
      "game_version": "4.6.0-live.11319298",
      "generated_at": "2026-03-01T12:00:00Z",
      "count": <int>,
      ... (type-specific extras)
    },
    "data": [ { ... record ... }, ... ]
  }
"""
import json
import re
import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from config.settings import GAME_VERSION, REPORTS_DIR

JSON_DIR = REPORTS_DIR / "JSON"


# ── Core writer ───────────────────────────────────────────────────────────────

def write_json(records, filename, extra_meta=None, data_key="data"):
    """
    Serialize records list to JSON_DIR/filename.
    Returns the output Path.

    records     : list of dicts (already cleaned for JSON — no HTML markup)
    filename    : e.g. "ships.json"
    extra_meta  : optional dict merged into meta block (e.g. {"ship_count": 276})
    data_key    : key for the records array in the payload (default "data"; ships uses "ships")
    """
    JSON_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "meta": {
            "game_version": GAME_VERSION,
            "generated_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "count": len(records),
            **(extra_meta or {}),
        },
        data_key: records,
    }
    out = JSON_DIR / filename
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


# ── Per-type record transformers ──────────────────────────────────────────────

def _safe_float(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _rnd(v, d=2):
    """Round a float to d decimal places; return 0 if falsy/None."""
    return round(v, d) if v else 0


def _safe_int(v, default=None):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


# Normalize truncated DataCore component manufacturer codes → canonical 4-letter codes.
# DataCore Code field is truncated for many manufacturers (AEGS→AEG, BEHR→BEH, etc.).
# This ensures components.manufacturer_code aligns with ships.manufacturer_code for Postgres joins.
_COMP_MFR_CODE_NORM = {
    "AEG": "AEGS", "ANV": "ANVL", "BEH": "BEHR",
    "MIS": "MISC", "KRI": "KRIG", "CRU": "CRUS",
    "DRK": "DRAK", "KLW": "KLWE", "MNV": "MNVR",
    "VOL": "VOLT", "GRY": "GRYO", "ORI": "ORIG",
    "ARG": "ARGO", "TMB": "TMBL", "GAT": "GATS",
    "KLA": "KLWE",  # Klaus & Werner (DataCore uses KLA)
    # Pass-throughs (already canonical or unique to component data)
    "JOK": "JOK",  "VNC": "VNC",
}


# ── Badge parsing helpers ──────────────────────────────────────────────────────

def _pbv(s):
    """
    Parse a formatted badge value string to float.
    Handles: "1,200m/s"  "1,029 m/s"  "63.3"  "165 Mm/s"  "4.5M"
             "3660"  "0.3s"  "10,000m"  "4.0s"  "30m"  "1,440"
    Returns None if non-numeric (e.g. "Inf").
    """
    if not s or not isinstance(s, str):
        return None
    s = s.strip()
    if re.match(r'^-?[\d.]+M$', s):
        try:
            return float(s[:-1]) * 1_000_000
        except ValueError:
            return None
    for unit in (" Mm/s", "Mm/s", " m/s", "m/s", "/min", "deg", "/s", "s", "m"):
        if s.endswith(unit):
            s = s[: -len(unit)].strip()
            break
    s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _bv(stats, label):
    """Look up label in stats list [(label,value),...] or [{"label":..},...] and return _pbv()."""
    for item in (stats or []):
        if isinstance(item, dict):
            if item.get("label") == label:
                return _pbv(item.get("value", ""))
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            if item[0] == label:
                return _pbv(item[1])
    return None


def _bv_raw(stats, label):
    """Like _bv but returns the raw string value (not parsed to float)."""
    for item in (stats or []):
        if isinstance(item, dict):
            if item.get("label") == label:
                return item.get("value")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            if item[0] == label:
                return item[1]
    return None


# ── Per-type record transformers ─────────────────────────────────────────────
# Ships: logic lives in ships.py (ships_to_records)


def components_to_records(components):
    """
    Transform scan_all_components() dicts into clean JSON records.

    component fields used:
      class, display_name, type, sub_type, size, grade, mfr,
      stats: list of (label, value) tuples
    """
    records = []
    for c in components:
        # stats: list of (label, value) 2-tuples -> [{label, value}]
        stats = []
        for item in c.get("stats", []):
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                stats.append({"label": item[0], "value": item[1]})
        raw_code = c.get("mfr_code", "")
        records.append({
            "class":             c.get("class", ""),
            "name":              c.get("display_name", ""),
            "type":              c.get("type", ""),
            "sub_type":          c.get("sub_type", ""),
            "size":              c.get("size", ""),
            "grade":             c.get("grade", ""),
            "manufacturer":      c.get("mfr", ""),
            "manufacturer_code": _COMP_MFR_CODE_NORM.get(raw_code, raw_code),
            "stats":             stats,
        })
    return records


def armor_to_records(items):
    """
    Transform parse_armor_item() dicts into clean JSON records.

    armor fields used:
      name, file, slot, tier, mfr, micro_scu,
      dmg: {Physical, Energy, Distortion, Thermal, Biochemical, Stun, Force} (pct floats)
      temp_min, temp_max (float, Celsius or None)
      rad_cap, rad_rate (float or None)
      sigs: [{type, emission, reduc_w, reduc_a}]
      container_scu: int (microSCU * 1000 for backpacks)
    """
    records = []
    for item in items:
        if not item or item.get("slot") == "Other":
            continue
        sigs = []
        for s in item.get("sigs", []):
            sigs.append({
                "type":            s.get("type", ""),
                "emission":        s.get("emission", 0),
                "reduce_weighted": s.get("reduc_w", 0),
                "reduce_absolute": s.get("reduc_a", 0),
            })
        records.append({
            "class_name":        item.get("file", ""),
            "name":              item.get("name", "") or item.get("file", ""),
            "slot":              item.get("slot", ""),
            "tier":              item.get("tier", ""),
            "manufacturer":      item.get("mfr", ""),
            "micro_scu":         item.get("micro_scu", 0),
            "damage_resistance": item.get("dmg", {}),
            "temp_min_c":        item.get("temp_min"),
            "temp_max_c":        item.get("temp_max"),
            "rad_capacity":      item.get("rad_cap"),
            "rad_diss_rate":     item.get("rad_rate"),
            "signatures":        sigs,
            "container_scu":     item.get("container_scu", 0),
        })
    return records


def weapons_to_records(weapons):
    """
    Transform parse_ship_weapon / parse_fps_weapon / parse_attachment dicts
    into clean JSON records.

    Common fields: category, name, manufacturer, size, subtype, display_type, inventory_scu
    ship/fps adds:  fire_rate_rpm, ammo_speed_ms, dmg_*, total_damage,
                    ideal_range_m, max_range_m, mag_capacity, attachment_slots
    attachment adds: tags
    """
    records = []
    for w in weapons:
        cat = w["category"]
        rec = {
            "category":      cat,
            "name":          w.get("name", ""),
            "class_name":    w.get("class_name", ""),  # DataCore class — links to ship hardpoints
            "manufacturer":  w.get("manufacturer", ""),
            "size":          w.get("size", 0),
            "subtype":       w.get("subtype", ""),
            "display_type":  w.get("display_type", ""),
            "inventory_scu": w.get("inventory_scu", 0),
        }
        if cat in ("ship", "fps"):
            ammo = w.get("ammo", {})
            # Round floats from 32-bit game data to avoid noise (e.g. 97.19999694824219)
            rec.update({
                "fire_rate_rpm":   w.get("fire_rate", 0),
                "ammo_speed_ms":   _rnd(ammo.get("speed", 0), 1),
                "dmg_physical":    _rnd(ammo.get("dmg_physical", 0)),
                "dmg_energy":      _rnd(ammo.get("dmg_energy", 0)),
                "dmg_distortion":  _rnd(ammo.get("dmg_distortion", 0)),
                "dmg_thermal":     _rnd(ammo.get("dmg_thermal", 0)),
                "dmg_biochemical": _rnd(ammo.get("dmg_biochemical", 0)),
                "total_damage":    _rnd(w.get("total_damage", 0)),
                "ideal_range_m":   _rnd(w.get("ideal_range", 0), 1),
                "max_range_m":     _rnd(w.get("max_range", 0), 1),
                "mag_capacity":    w.get("mag_capacity", 0),
                "attachment_slots": w.get("attachment_slots", []),
            })
        elif cat == "attachment":
            pass  # no attachment-specific fields shown in HTML
        records.append(rec)
    return records


def vehicles_to_records(vehicles):
    """
    Transform parse_vehicle() dicts into clean JSON records.

    vehicle fields used:
      name, file, mfr, mfr_code, career, role,
      crew (int), hull_hp (int), movement (str), weapons (int),
      bbox_x/y/z (float, metres)
      ins_wait (float, minutes), ins_fee (int, aUEC)
    """
    records = []
    for v in vehicles:
        if not v:
            continue
        records.append({
            "name":              v.get("name", "") or v.get("file", ""),
            "manufacturer":      v.get("mfr", ""),
            "manufacturer_code": v.get("mfr_code", ""),
            "career":            v.get("career", ""),
            "role":              v.get("role", ""),
            "crew":              v.get("crew", 0),
            "hull_hp":           v.get("hull_hp", 0),
            "drive":             v.get("movement", ""),
            "weapon_ports":      v.get("weapons", 0),
            # maxBoundingBoxSize: x=width, y=length, z=height
            "width_m":           v.get("bbox_x", 0) or None,
            "length_m":          v.get("bbox_y", 0) or None,
            "height_m":          v.get("bbox_z", 0) or None,
            "ins_wait_min":      round(v.get("ins_wait", 0) or 0, 2),
            "ins_fee_auec":      v.get("ins_fee", 0),
        })
    return records


def items_to_records(items):
    """
    Transform parse_item() dicts into clean JSON records.

    item fields used:
      name, file, display_cat, type, subtype,
      mfr, mfr_code, size, grade, micro_scu, tags
    """
    records = []
    for v in items:
        if not v or not v.get("name"):
            continue
        records.append({
            "name":         v.get("name", ""),
            "category":     v.get("display_cat", ""),
            "subtype":      v.get("subtype", ""),
            "manufacturer": v.get("mfr", ""),
            "size":         v.get("size", ""),
            "grade":        v.get("grade", ""),
            "micro_scu":    v.get("micro_scu", 0),
        })
    return records


def shops_to_records(rows):
    """
    Transform build_shop_data() rows into clean JSON records.

    Input rows (from shops.py):
      shop_file, shop, location, class_name, name, category, buy_auec, sell_auec

    Output is a flat join table: one row per shop x item.
    class_name links to ships/components/armor/weapons/items tables.
    Rows with unresolved class_name (unknown items) are included with class_name=null.
    """
    records = []
    for r in rows:
        records.append({
            "shop":       r.get("shop", ""),
            "location":   r.get("location", ""),
            "class_name": r.get("class_name"),
            "name":       r.get("name", ""),
            "category":   r.get("category", ""),
            "buy_auec":   r.get("buy_auec", 0),
            "sell_auec":  r.get("sell_auec", 0),
        })
    return records
