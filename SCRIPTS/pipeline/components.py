"""
Component reference page generator.
Scans ships/ component XMLs, extracts stats for every equippable item,
outputs a searchable/filterable self-contained HTML page.
"""

import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).parent.parent))
from config.settings import OUTPUT_DIR, REPORTS_DIR, GAME_VERSION
from pipeline.shop_lookup import load_shop_lookup, SHOP_CSS

# Reuse index builders + helpers from ships
from pipeline.ships import (
    build_uuid_index,
    build_classname_index,
    build_localization_index,
    build_manufacturer_index,
    parse_component_stats,
    _get_attach_def,
    _get_display_name,
    _fmt,
    _stats_badge,
    _safe_int,
    _bv,
    _bv_raw,
)

RECORDS_DIR    = OUTPUT_DIR / "Data" / "Libs" / "foundry" / "records"
SCITEM_DIR     = RECORDS_DIR / "entities" / "scitem"
SHIPS_COMP_DIR = SCITEM_DIR / "ships"

MFR_NAMES = {
    # Full 4-letter canonical codes
    "AEGS": "Aegis",   "ANVL": "Anvil",    "BEHR": "Behring",
    "BASL": "Basilisk","CGPO": "CIG",       "JUST": "JUST",
    "ACOM": "Acom",    "AMRS": "Amrs",      "GATS": "Gatso",
    "KRIG": "Kruger",  "MISC": "MISC",      "ORIG": "Origin",
    "RSI":  "RSI",     "DRAK": "Drake",     "CRUS": "Crusader",
    "CNOU": "C. Outland","XNAA": "Xenotech","TALN": "Talon",
    "TMBL": "Tumbril", "ARGO": "Argo",      "VANDUUL": "Vanduul",
    "KLWE": "Klaus&Werner","MNVR": "Musashi","BANU": "Banu",
    "VOLT": "Volt",    "GRYO": "Greycat",   "SBER": "Sber",
    "CRSD": "Crossfire","LNDR": "Lander",
    # Truncated 3-letter DataCore Code field values (fallback keys)
    "AEG": "Aegis",    "ANV": "Anvil",     "BEH": "Behring",
    "MIS": "MISC",     "KRI": "Kruger",    "CRU": "Crusader",
    "DRK": "Drake",    "KLW": "Klaus&Werner","MNV": "Musashi",
    "VOL": "Volt",     "GRY": "Greycat",   "ORI": "Origin",
    "ARG": "Argo",     "TMB": "Tumbril",   "GAT": "Gatso",
    # Component-manufacturer-specific short codes (already their canonical form)
    "JOK": "Joker",    "KLA": "Klaus&Werner","VNC": "Vanduul",
}

# ── Category definitions ───────────────────────────────────────────────────────

# AttachDef.Type → (icon, section label, css slug)
TYPE_META = {
    # ── Defence ───────────────────────────────────────────────────────────────
    "Shield":               ("🛡",  "Shields",                    "shield"),
    "ShieldController":     ("🛡",  "Shield Controllers",         "shield"),
    # ── Power / Thermal ───────────────────────────────────────────────────────
    "PowerPlant":           ("⚡",  "Power Plants",               "power"),
    "Cooler":               ("❄",   "Coolers",                    "cooler"),
    # ── Quantum ───────────────────────────────────────────────────────────────
    "QuantumDrive":         ("🌌",  "Quantum Drives",             "quantum"),
    "Quantum Interdiction Generator": ("🌌", "Quantum Interdiction", "qi"),
    "QuantumCalibrationComputer":     ("🌌", "QT Calibration",    "qtc"),
    # ── Fuel ──────────────────────────────────────────────────────────────────
    "FuelTank":             ("⛽",  "Hydrogen Fuel Tanks",        "fuel"),
    "QuantumFuelTank":      ("⚗",   "Quantum Fuel Tanks",        "qfuel"),
    # ── Weapons (ship) ────────────────────────────────────────────────────────
    "WeaponGun":            ("⚔",   "Weapons (Ballistic / Energy)", "weapon"),
    "WeaponMining":         ("⛏",   "Mining Lasers",              "mining"),
    "WeaponTractorBeam":    ("🤝",  "Tractor Beams",              "util"),
    "WeaponDefensive":      ("🛡",   "Countermeasures",           "cm"),
    "MissileLauncher":      ("🚀",  "Missile Launchers",          "missile"),
    "Missile":              ("🚀",  "Missiles",                   "missile"),
    "Turret":               ("⚔",   "Turrets",                   "turret"),
    "TurretBase":           ("⚔",   "Turret Bases",              "turret"),
    # ── Salvage ───────────────────────────────────────────────────────────────
    "SalvageField":         ("🔧",  "Salvage (Field)",            "salvage"),
    # ── Cargo / Storage ───────────────────────────────────────────────────────
    "CargoGrid":            ("📦",  "Cargo Grids",                "cargo"),
    "Cargo":                ("📦",  "Cargo / Storage",            "cargo"),
    # ── Ship internals ────────────────────────────────────────────────────────
    "DockingCollar":        ("🔗",  "Docking Collars",            "misc"),
    "Emp":                  ("⚡",  "EMP",                        "emp"),
    "Misc":                 ("⚙",   "Misc Ship Systems",         "misc"),
    # ── Catch-all ─────────────────────────────────────────────────────────────
    "Other":                ("⚙",   "Other",                     "other"),
}

SECTION_ORDER = [
    "Shield", "ShieldController",
    "PowerPlant", "Cooler",
    "QuantumDrive", "Quantum Interdiction Generator", "QuantumCalibrationComputer",
    "FuelTank", "QuantumFuelTank",
    "WeaponGun", "WeaponMining", "WeaponTractorBeam",
    "WeaponDefensive", "MissileLauncher", "Missile", "Turret", "TurretBase",
    "SalvageField",
    "CargoGrid", "Cargo",
    "DockingCollar", "Emp", "Misc",
    "Other",
]

# Dirs/names to skip entirely
SKIP_DIRS   = {"paints", "seataccess", "seat", "dashboard", "displays",
               "access", "airlocks", "door", "interior", "lootcrate",
               "ship_armor"}
# FPS / personal gear — not ship components
SKIP_TYPES  = {"", "Paint", "Parachute", "UNDEFINED", "FoodDrink",
               "Clothing", "Helmet", "Backpack", "Undersuit",
               "Armor", "WeaponPersonal", "WeaponAttachment",
               "Usable", "Commodity", "Gadget", "Medical",
               "GrapplingHook", "Flashlight", "AttachedPart",
               "PersonalStorage",
               # Ship systems excluded from listing (unnamed / no useful stats)
               "MainThruster", "ManneuverThruster", "VtolThruster",
               "FuelIntake",
               "Radar", "Scanner",
               "GravityGenerator",
               "SelfDestruct",
               "Relay",
               }
# All *Controller types are also skipped, except ShieldController
# (checked dynamically in scan_all_components)

# ── Scanner ────────────────────────────────────────────────────────────────────

def scan_all_components(uuid_idx, cls_idx, loc_idx, mfr_idx):
    """Walk ships/ (and weapons subdir if present), return list of component dicts."""
    components = []
    scan_dirs  = [SHIPS_COMP_DIR]
    weapons_dir = SCITEM_DIR / "weapons"
    if weapons_dir.exists():
        scan_dirs.append(weapons_dir)
    missiles_dir = SCITEM_DIR / "missiles"
    if missiles_dir.exists():
        scan_dirs.append(missiles_dir)

    total_xml = sum(len(list(d.rglob("*.xml"))) for d in scan_dirs)
    print(f"  Scanning {total_xml:,} XMLs in {len(scan_dirs)} dirs...")

    processed = 0
    for scan_dir in scan_dirs:
        for xml_file in scan_dir.rglob("*.xml"):
            # Skip by directory name
            parts_lc = {p.lower() for p in xml_file.parts}
            if parts_lc & SKIP_DIRS:
                continue
            # Skip dev/internal variants and ship-specific baked-in components
            stem_lc = xml_file.stem.lower()
            _STEM_SKIP = (
                "_template", "_test", "_placeholder", "_dummy",
                "_nodraw", "_lowpoly", "_debug", "_npc_", "_ai_", "_s42_",
            )
            if any(s in stem_lc for s in _STEM_SKIP):
                continue
            # Ship-specific components — baked into a capital ship hull, not sold standalone.
            # Identified by having a specific ship name embedded in the class identifier.
            _SHIP_SPECIFIC = (
                "_idris_", "_bengal_", "_javelin_", "_hammerhead_", "_polaris_",
                "_carrack_", "_perseus_", "_nautilus_", "_reclaimer_", "_orion_",
                "_890_", "_600i_", "_caterpillar_",
            )
            if any(s in stem_lc for s in _SHIP_SPECIFIC):
                continue

            try:
                root = ET.parse(xml_file).getroot()
            except Exception:
                processed += 1
                continue

            # Must be an EntityClassDefinition
            if not root.tag.startswith("EntityClassDefinition."):
                processed += 1
                continue

            class_name = root.tag.split(".", 1)[1]
            typ, sub_typ, size, grade = _get_attach_def(root)

            # Skip unwanted types; all *Controller except ShieldController also skipped
            if typ in SKIP_TYPES or (typ.endswith("Controller") and typ != "ShieldController"):
                processed += 1
                continue

            # Manufacturer from AttachDef.Manufacturer UUID
            mfr_code = ""
            for elem in root.iter():
                if "AttachDef" in elem.tag or elem.tag == "AttachDef":
                    mfr_uuid = elem.get("Manufacturer","")
                    if mfr_uuid:
                        mfr_code = mfr_idx.get(mfr_uuid,"")
                    break
            mfr_display = MFR_NAMES.get(mfr_code, mfr_code) if mfr_code else ""

            display_name = _get_display_name(root, loc_idx)
            if not display_name:
                processed += 1
                continue

            # Get stats using the shared parser
            cstats = parse_component_stats(xml_file, uuid_idx, loc_idx)
            stats  = cstats.get("stats", [])

            # Normalise type to one of our known buckets
            bucket = typ if typ in TYPE_META else "Other"

            components.append({
                "class":        class_name,
                "display_name": display_name or class_name,
                "type":         typ,
                "sub_type":     sub_typ,
                "size":         size,
                "grade":        grade,
                "mfr":          mfr_display,
                "mfr_code":     mfr_code,   # raw DataCore Code (may be truncated: AEG, BEH, MIS)
                "stats":        stats,
                "bucket":       bucket,
                "path":         str(xml_file.relative_to(RECORDS_DIR)),
            })
            processed += 1
            if processed % 500 == 0:
                print(f"    {processed:,}/{total_xml:,}...", flush=True)

    return components

# ── HTML generator ─────────────────────────────────────────────────────────────

def generate_html(components, shop_lookup=None):
    by_bucket = defaultdict(list)
    for c in components:
        by_bucket[c["bucket"]].append(c)

    # Sort each bucket: size asc, then grade asc, then name
    for bucket in by_bucket:
        by_bucket[bucket].sort(key=lambda c: (
            int(c["size"]) if c["size"].isdigit() else 99,
            int(c["grade"]) if c["grade"].isdigit() else 99,
            c["display_name"].lower(),
        ))

    total = len(components)

    # ── Tab nav ───────────────────────────────────────────────────────────────
    tabs_html = '<button class="tab active" onclick="showAll(this)">All</button>\n'
    for bucket in SECTION_ORDER:
        comps = by_bucket.get(bucket, [])
        if not comps:
            continue
        icon, label, css = TYPE_META.get(bucket, ("⚙", bucket, "other"))
        count = len(comps)
        tabs_html += f'<button class="tab" onclick="showCat(this,\'{bucket}\')">{icon} {label} <span class="tab-count">{count}</span></button>\n'

    # ── Sections ──────────────────────────────────────────────────────────────
    sections_html = ""
    for bucket in SECTION_ORDER:
        comps = by_bucket.get(bucket, [])
        if not comps:
            continue
        icon, label, css = TYPE_META.get(bucket, ("⚙", bucket, "other"))

        rows = ""
        for c in comps:
            sg    = f"S{c['size']}" if c.get("size") else ""
            sg   += f" G{c['grade']}" if c.get("grade") else ""
            dname = c["display_name"]
            # Search text embedded as data attr for JS filtering
            search_text = f"{dname} {c['class']} {c['mfr']} {c['sub_type']}".lower()
            # Shop availability sub-line
            cn = c["class"].lower()
            shop_entries = shop_lookup.get(cn, []) if shop_lookup else []
            seen_shops = set()
            shop_lines = []
            for e in shop_entries:
                key = (e.get("shop",""), e.get("location",""))
                if key not in seen_shops:
                    seen_shops.add(key)
                    buy = e.get("buy_auec", 0)
                    price_str = f'<span class="cs-price">{buy:,} aUEC</span>' if buy else ""
                    shop_lines.append(
                        f'<span class="cs-entry">{e.get("shop","")}, {e.get("location","")}'
                        f'{" · " + price_str if price_str else ""}</span>'
                    )
            comp_shops_html = (
                f'<div class="comp-shops">{"  ·  ".join(shop_lines)}</div>'
                if shop_lines else ""
            )
            rows += f"""<tr data-search="{search_text}">
              <td class="td-name">
                <span class="item-name">{dname}</span>
                <code class="cls cls-{css}">{c['class']}</code>
                {comp_shops_html}
              </td>
              <td class="td-mfr">{c['mfr'] or '—'}</td>
              <td class="td-sg td-center">{sg or '—'}</td>
              <td class="td-sub">{c['sub_type'] or '—'}</td>
              <td class="td-stats">{_stats_badge(c['stats'])}</td>
            </tr>"""

        sections_html += f"""
  <div class="cat-section" data-cat="{bucket}">
    <h3 class="sec-head">{icon} {label} <span class="sec-count">{len(comps)}</span></h3>
    <table class="comp-table" id="tbl-{bucket}">
      <thead>
        <tr>
          <th onclick="sortTable('tbl-{bucket}',0)" class="th-sort">Component ▲</th>
          <th onclick="sortTable('tbl-{bucket}',1)" class="th-sort">Mfr</th>
          <th onclick="sortTable('tbl-{bucket}',2)" class="th-sort">S/G</th>
          <th onclick="sortTable('tbl-{bucket}',3)" class="th-sort">Subtype</th>
          <th>Stats</th>
        </tr>
      </thead>
      <tbody>{rows}</tbody>
    </table>
  </div>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>SC DataPack - Component Reference</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700;800&family=Geist+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
* {{ box-sizing:border-box; margin:0; padding:0; }}
body {{ background:#13141A; color:#CCCCCC; font-family:'Outfit',sans-serif; font-size:13px; line-height:1.5; padding:20px 24px; }}
h1   {{ color:#8B6FE8; font-size:22px; margin-bottom:2px; }}
.subtitle {{ color:#888888; font-size:12px; margin-bottom:16px; }}

/* ── Search ── */
.search-bar {{ display:flex; gap:10px; align-items:center; margin-bottom:14px; }}
#search {{ background:#1C1F2E; border:1px solid #3A3F56; border-radius:6px; color:#FFFFFF;
           padding:6px 12px; font-size:13px; width:320px; outline:none; }}
#search:focus {{ border-color:#8B6FE8; }}
#search-count {{ color:#888888; font-size:12px; }}

/* ── Tabs ── */
.tabs {{ display:flex; flex-wrap:wrap; gap:4px; margin-bottom:16px; }}
.tab {{ background:#1C1F2E; border:1px solid #3A3F56; border-radius:20px; padding:3px 10px;
        color:#888888; font-size:11px; cursor:pointer; transition:all 0.15s; white-space:nowrap; }}
.tab:hover {{ background:#252D3E; color:#CCCCCC; }}
.tab.active {{ background:#1f3d5a; border-color:#8B6FE8; color:#8B6FE8; }}
.tab-count {{ background:#2A2F42; border-radius:10px; padding:0 5px; font-size:10px;
              color:#888888; margin-left:3px; }}

/* ── Sections ── */
.cat-section {{ margin-bottom:28px; }}
.cat-section.hidden {{ display:none; }}
.sec-head {{ color:#888888; font-size:11px; text-transform:uppercase; letter-spacing:1px;
             margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid #2A2F42; }}
.sec-count {{ background:#2A2F42; border-radius:10px; padding:1px 7px; font-size:10px;
              color:#5A5A6A; margin-left:6px; vertical-align:middle; }}

/* ── Table ── */
.comp-table {{ width:100%; border-collapse:collapse; font-size:12px; table-layout:fixed; }}
.comp-table th {{ background:#13141A; color:#888888; text-align:left; padding:5px 8px;
                  font-weight:500; border-bottom:1px solid #3A3F56; white-space:nowrap; }}
.comp-table td {{ padding:4px 8px; border-bottom:1px solid #2A2F42; vertical-align:middle; }}
.comp-table tr:last-child td {{ border-bottom:none; }}
.comp-table tr:hover td {{ background:#252D3E; }}
.comp-table tr.row-hidden {{ display:none; }}
.th-sort {{ cursor:pointer; user-select:none; }}
.th-sort:hover {{ color:#FFFFFF; }}

/* Column widths */
.td-name  {{ width:32%; }}
.td-mfr   {{ width:8%; color:#888888; }}
.td-sg    {{ width:7%; }}
.td-sub   {{ width:10%; color:#888888; font-size:11px; }}
.td-stats {{ width:43%; }}
.td-center {{ text-align:center; }}

/* ── Name / code ── */
.item-name {{ display:block; color:#FFFFFF; font-weight:600; font-size:12px; line-height:1.3; }}
code.cls {{ display:block; background:#252D3E; border:1px solid #3A3F56; border-radius:3px;
            padding:1px 4px; font-size:10px; font-family:'Geist Mono',monospace;
            margin-top:1px; word-break:break-all; }}
code.cls-shield   {{ color:#8B6FE8; }}
code.cls-power    {{ color:#f5a742; }}
code.cls-cooler   {{ color:#A389F0; }}
code.cls-quantum  {{ color:#bc8cff; }}
code.cls-fuel     {{ color:#86efb4; }}
code.cls-qfuel    {{ color:#56d364; }}
code.cls-intake   {{ color:#86efb4; }}
code.cls-thruster {{ color:#ffa198; }}
code.cls-radar    {{ color:#a5d6ff; }}
code.cls-weapon   {{ color:#ff7b72; }}
code.cls-turret   {{ color:#d2a8ff; }}
code.cls-missile  {{ color:#ffa657; }}
code.cls-mining   {{ color:#f5a742; }}
code.cls-salvage  {{ color:#f0883e; }}
code.cls-util     {{ color:#888888; }}
code.cls-cm       {{ color:#8B6FE8; }}
code.cls-misc     {{ color:#888888; }}
code.cls-qi       {{ color:#bc8cff; }}
code.cls-other    {{ color:#888888; }}
code.cls-armor    {{ color:#CCCCCC; }}
code.cls-storage  {{ color:#86efb4; }}
code.cls-emp      {{ color:#f5a742; }}
code.cls-qtc      {{ color:#bc8cff; }}

/* ── Badges ── */
.badge {{ display:inline-flex; background:#2A2F42; border:1px solid #3A3F56; border-radius:4px;
          padding:1px 0; font-size:11px; vertical-align:middle; margin:1px 2px 1px 0; }}
.badge .bl {{ padding:0 4px; color:#888888; border-right:1px solid #3A3F56; }}
.badge .bv {{ padding:0 5px; color:#FFFFFF; }}
.muted {{ color:#4A4A5A; }}
{SHOP_CSS}
</style>
</head>
<body>
<h1>&#x1F4E6; SC DataPack — Component Reference</h1>
<p class="subtitle">{total:,} equippable components extracted from game data — all sizes &amp; grades &mdash; {GAME_VERSION}</p>

<div class="search-bar">
  <input id="search" type="text" placeholder="Search name, class, manufacturer..." oninput="filterRows(this.value)">
  <span id="search-count"></span>
</div>

<div class="tabs">
{tabs_html}
</div>

{sections_html}

<script>
// ── Category filter ───────────────────────────────────────────────────────────
let activeCat = null;
function showAll(btn) {{
  activeCat = null;
  document.querySelectorAll('.cat-section').forEach(s => s.classList.remove('hidden'));
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  btn.classList.add('active');
  filterRows(document.getElementById('search').value);
}}
function showCat(btn, cat) {{
  activeCat = cat;
  document.querySelectorAll('.cat-section').forEach(s => {{
    s.classList.toggle('hidden', s.dataset.cat !== cat);
  }});
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  btn.classList.add('active');
  filterRows(document.getElementById('search').value);
}}

// ── Search filter ─────────────────────────────────────────────────────────────
function filterRows(q) {{
  q = q.trim().toLowerCase();
  let visible = 0;
  document.querySelectorAll('.cat-section').forEach(section => {{
    if (activeCat && section.dataset.cat !== activeCat) return;
    let sectionVisible = 0;
    section.querySelectorAll('tbody tr').forEach(row => {{
      const match = !q || row.dataset.search.includes(q);
      row.classList.toggle('row-hidden', !match);
      if (match) sectionVisible++;
    }});
    visible += sectionVisible;
    // Update section count badge to show filtered count
    const badge = section.querySelector('.sec-count');
    if (badge) badge.textContent = q ? sectionVisible : section.querySelectorAll('tbody tr').length;
  }});
  const el = document.getElementById('search-count');
  if (q) el.textContent = visible + ' matching';
  else el.textContent = '';
}}

// ── Column sort ───────────────────────────────────────────────────────────────
const _sortState = {{}};
function sortTable(tblId, col) {{
  const tbl  = document.getElementById(tblId);
  const tbody = tbl.tBodies[0];
  const rows = Array.from(tbody.rows);
  const asc  = !_sortState[tblId + col];
  _sortState[tblId + col] = asc;
  rows.sort((a, b) => {{
    const av = a.cells[col]?.innerText.trim() || '';
    const bv = b.cells[col]?.innerText.trim() || '';
    const an = parseFloat(av); const bn = parseFloat(bv);
    if (!isNaN(an) && !isNaN(bn)) return asc ? an - bn : bn - an;
    return asc ? av.localeCompare(bv) : bv.localeCompare(av);
  }});
  rows.forEach(r => tbody.appendChild(r));
}}
</script>
</body>
</html>"""


# ── JSON export ───────────────────────────────────────────────────────────────

# Maps every known DataCore type → category-id.
# Multiple types can share one category-id (they merge into that category).
# Types absent from this map fall through to "other".
_TYPE_TO_CAT = {
    # ── Shields ───────────────────────────────────────────────────────────────
    "Shield":                       "shield",
    "ShieldController":             "shield-controller",
    # ── Power / Thermal ───────────────────────────────────────────────────────
    "PowerPlant":                   "power-plant",
    "Cooler":                       "cooler",
    # ── Quantum / Jump ────────────────────────────────────────────────────────
    "QuantumDrive":                 "quantum-drive",
    "JumpDrive":                    "jump-drive",
    # ── Fuel ──────────────────────────────────────────────────────────────────
    "FuelTank":                     "fuel-tank",
    "QuantumFuelTank":              "quantum-fuel-tank",
    # ── Life Support ──────────────────────────────────────────────────────────
    "LifeSupportGenerator":         "life-support",
    # ── Weapons (combat guns + mining lasers folded in) ───────────────────────
    "WeaponGun":                    "weapon-gun",
    "WeaponGun_Charged":            "weapon-gun",
    "WeaponMining":                 "weapon-gun",
    # ── Countermeasures ───────────────────────────────────────────────────────
    "WeaponDefensive":              "weapon-defensive",
    # ── Missile / Bomb launchers (all rack types merged) ─────────────────────
    "MissileLauncher":              "missile-launcher",
    "BombLauncher":                 "missile-launcher",
    "Bomb":                         "missile-launcher",
    "GroundVehicleMissileLauncher": "missile-launcher",
    # ── Missiles ──────────────────────────────────────────────────────────────
    "Missile":                      "missile",
    # ── Turrets (utility turrets folded in) ───────────────────────────────────
    "Turret":                       "turret",
    "UtilityTurret":                "turret",
    # ── Turret Bases ──────────────────────────────────────────────────────────
    "TurretBase":                   "turret-base",
    # ── Cargo / Storage (grids merged) ────────────────────────────────────────
    "Cargo":                        "cargo",
    "CargoGrid":                    "cargo",
    # ── Docking ───────────────────────────────────────────────────────────────
    "DockingCollar":                "docking-collar",
    # ── Ship Modules (Retaliator, Apollo, etc.) ───────────────────────────────
    "Module":                       "module",
    # ── Mining / Industrial ───────────────────────────────────────────────────
    "Container":                    "ore-pod",      # mining pods (Cargo subtype)
    "MiningModifier":               "mining-module",
    "ToolArm":                      "mining-arm",
    # ── Salvage ───────────────────────────────────────────────────────────────
    "SalvageHead":                  "salvage-modifier",
    "SalvageModifier":              "salvage-modifier",
    "SalvageFillerStation":         "salvage-modifier",
    # ── Quantum Interdiction (dampeners + QED devices share one DataCore type) ─
    "QuantumInterdictionGenerator": "quantum-interdiction",
    # ── Tractor / Towing Beams ────────────────────────────────────────────────
    "TractorBeam":                  "tractor-beam",
    "TowingBeam":                   "tractor-beam",
    # ── External Pods (fuel pods + cargo pods share one DataCore type) ───────
    "ExternalFuelTank":             "external-pod",
    # ── EMP Devices ───────────────────────────────────────────────────────────
    "EMP":                          "emp",
    # ── Engineering (battery + fuse, both T=Misc S=Fuse) ─────────────────────
    "Misc":                         "battery-fuse",
    # Everything else (TargetSelector, ExternalFuelTank, etc.) → other
}

# Canonical category definitions in output order.
# (category-id, category-name, primary-category-type, css-class)
_CATEGORIES = [
    ("shield",           "Shields",                      "Shield",                "cls-shield"),
    ("shield-controller","Shield Controllers",           "ShieldController",      "cls-shield"),
    ("power-plant",      "Power Plants",                 "PowerPlant",            "cls-power"),
    ("cooler",           "Coolers",                      "Cooler",                "cls-cooler"),
    ("quantum-drive",    "Quantum Drives",               "QuantumDrive",          "cls-quantum"),
    ("jump-drive",       "Jump Drives",                  "JumpDrive",             "cls-quantum"),
    ("fuel-tank",        "Hydrogen Fuel Tanks",          "FuelTank",              "cls-fuel"),
    ("quantum-fuel-tank","Quantum Fuel Tanks",           "QuantumFuelTank",       "cls-qfuel"),
    ("life-support",     "Life Support",                 "LifeSupportGenerator",  "cls-other"),
    ("weapon-gun",       "Weapons (Ballistic / Energy)", "WeaponGun",             "cls-weapon"),
    ("weapon-defensive", "Countermeasures",              "WeaponDefensive",       "cls-cm"),
    ("missile-launcher", "Missile Launchers",            "MissileLauncher",       "cls-missile"),
    ("missile",          "Missiles",                     "Missile",               "cls-missile"),
    ("turret",           "Turrets",                      "Turret",                "cls-turret"),
    ("turret-base",      "Turret Bases",                 "TurretBase",            "cls-turret"),
    ("cargo",            "Cargo / Storage",              "Cargo",                 "cls-storage"),
    ("docking-collar",   "Docking Collars",              "DockingCollar",         "cls-misc"),
    ("module",           "Modules",                      "Module",                "cls-misc"),
    ("ore-pod",          "Ore Pods",                     "Container",             "cls-mining"),
    ("mining-module",    "Mining Modules",               "MiningModifier",        "cls-mining"),
    ("mining-arm",       "Mining Arms",                  "ToolArm",               "cls-mining"),
    ("salvage-modifier",    "Salvage Modifiers",           "SalvageModifier",              "cls-salvage"),
    ("external-pod",        "External Pods",              "ExternalFuelTank",             "cls-storage"),
    ("quantum-interdiction","Quantum Interdiction",       "QuantumInterdictionGenerator", "cls-quantum"),
    ("tractor-beam",        "Tractor Beams",              "TractorBeam",                  "cls-util"),
    ("emp",                 "EMP Devices",                "EMP",                          "cls-misc"),
    ("battery-fuse",        "Battery / Fuse",             "Misc",                         "cls-misc"),
    ("other",               "Other",                      "Other",                        "cls-other"),
]

# Normalize truncated DataCore manufacturer codes → canonical 4-letter codes
_COMP_MFR_CODE_NORM = {
    "AEG": "AEGS", "ANV": "ANVL", "BEH": "BEHR",
    "MIS": "MISC", "KRI": "KRIG", "CRU": "CRUS",
    "DRK": "DRAK", "KLW": "KLWE", "MNV": "MNVR",
    "VOL": "VOLT", "GRY": "GRYO", "ORI": "ORIG",
    "ARG": "ARGO", "TMB": "TMBL", "GAT": "GATS",
    "KLA": "KLWE",
    "JOK": "JOK",  "VNC": "VNC",
}


def _comp_stats(comp_type, stats):
    """
    Build a type-specific stats dict from badge tuples.
    stats: [(label, value), ...] from parse_component_stats
    Returns None for types without meaningful structured stats.
    """
    if comp_type == "Shield":
        hp    = _bv(stats, "HP")
        regen = _bv(stats, "Regen/s")
        ddown = _bv(stats, "Delay (down)")
        ddmg  = _bv(stats, "Delay (dmg)")
        decay = _bv(stats, "Decay")
        r = {}
        if hp    is not None: r["hp"]               = int(hp)
        if regen is not None: r["regen-per-sec"]    = int(regen)
        if ddown is not None: r["delay-down-sec"]   = round(ddown, 1)
        if ddmg  is not None: r["delay-damage-sec"] = round(ddmg, 1)
        if decay is not None: r["decay"]            = round(decay, 2)
        return r or None

    if comp_type == "QuantumDrive":
        spd     = _bv(stats, "Speed")
        spl     = _bv(stats, "Spool")
        cd      = _bv(stats, "Cooldown")
        fgm_raw = _bv_raw(stats, "Fuel/Gm")
        r = {}
        if spd is not None:     r["speed-mms"]    = round(spd, 1)
        if spl is not None:     r["spool-sec"]    = round(spl, 1)
        if cd  is not None:     r["cooldown-sec"] = round(cd, 1)
        if fgm_raw is not None:
            try:
                r["fuel-per-gm"] = round(float(str(fgm_raw).replace(",", "")), 2)
            except (ValueError, TypeError):
                pass
        return r or None

    if comp_type == "FuelTank":
        cap = _bv(stats, "Fuel")
        return {"fuel": int(cap)} if cap is not None else None

    if comp_type == "QuantumFuelTank":
        cap = _bv(stats, "Q-Fuel")
        return {"q-fuel": int(cap)} if cap is not None else None

    if comp_type in ("WeaponGun", "WeaponGun_Charged"):
        fr  = _bv(stats, "Fire Rate")
        am  = _bv(stats, "Ammo")
        spd = _bv(stats, "Spd")
        dmg = _bv(stats, "Dmg/shot")
        ir  = _bv(stats, "Ideal")
        mr  = _bv(stats, "Max")
        r = {}
        if fr  is not None: r["fire-rate-per-min"]    = int(fr)
        if am  is not None: r["ammo"]                 = int(am)
        if spd is not None: r["projectile-speed-mps"] = int(spd)
        if dmg is not None: r["damage-per-shot"]      = round(dmg, 1)
        if ir  is not None: r["ideal-range-m"]        = int(ir)
        if mr  is not None: r["max-range-m"]          = int(mr)
        return r or None

    if comp_type == "WeaponDefensive":
        fr  = _bv(stats, "Fire Rate")
        am  = _bv(stats, "Ammo")
        spd = _bv(stats, "Spd")
        r = {}
        if fr  is not None: r["fire-rate-per-min"]    = int(fr)
        if am  is not None: r["ammo"]                 = int(am)
        if spd is not None: r["projectile-speed-mps"] = int(spd)
        return r or None

    if comp_type == "Missile":
        spd  = _bv(stats, "Speed")
        rng  = _bv(stats, "Range")
        lock = _bv(stats, "Lock")
        dmg  = _bv(stats, "Damage")
        fov  = _bv(stats, "FOV")
        life = _bv(stats, "Life")
        trk  = _bv_raw(stats, "Track")
        r = {}
        if spd  is not None: r["speed-mps"]     = int(spd)
        if trk  is not None: r["tracking"]      = trk
        if lock is not None: r["lock-time-sec"] = round(lock, 1)
        if rng  is not None: r["range-m"]       = int(rng)
        if fov  is not None: r["fov-deg"]       = int(fov)
        if life is not None: r["lifetime-sec"]  = int(life)
        if dmg  is not None: r["damage"]        = int(dmg)
        return r or None

    if comp_type == "PowerPlant":
        pw = _bv(stats, "Power Out")
        return {"power-output": round(pw, 1)} if pw is not None else None

    if comp_type == "Cooler":
        cr = _bv(stats, "Cooling/s")
        return {"cooling-per-sec": round(cr)} if cr is not None else None

    return None


def _build_item(c, css_cls, shop_lookup):
    """Build a single item dict from a component record."""
    cls     = c.get("class", "")
    name    = c.get("display_name", "") or cls
    mfr     = c.get("mfr", "") or None
    size_v  = _safe_int(c.get("size"))
    grade_v = _safe_int(c.get("grade"))
    sub_t   = c.get("sub_type") or None
    if sub_t in ("UNDEFINED", "undefined", ""):
        sub_t = None

    size_grade = f"S{size_v} G{grade_v}" if size_v is not None and grade_v is not None else None

    parts = [name.lower(), cls.lower()]
    if mfr:   parts.append(mfr.lower())
    if sub_t: parts.append(sub_t.lower())
    search_text = " ".join(parts)

    item_stats = _comp_stats(c["type"], c.get("stats", []))

    shops_out = []
    if shop_lookup:
        shop_seen = set()
        for row in shop_lookup.get(cls.lower(), []):
            price = row.get("buy_auec", 0) or 0
            if price <= 0:
                continue
            loc    = row.get("location", "")
            vendor = row.get("shop", "")
            key    = (loc, vendor, price)
            if key not in shop_seen:
                shop_seen.add(key)
                shops_out.append({
                    "vendor":     vendor,
                    "location":   loc,
                    "price-auec": price,
                })

    return {
        "name":         name,
        "code":         cls,
        "manufacturer": mfr,
        "size":         size_v,
        "grade":        grade_v,
        "size-grade":   size_grade,
        "subtype":      sub_t,
        "class-color":  css_cls,
        "search-text":  search_text,
        "stats":        item_stats,
        "shops":        shops_out,
    }


def components_to_json(components, shop_lookup=None):
    """
    Transform scan_all_components() dicts into the grouped category JSON schema.
    Output: { "components": { "categories": [...] } }

    Uses _TYPE_TO_CAT to map DataCore types → category-id, allowing multiple
    DataCore types to merge into one category (e.g. BombLauncher → missile-launcher).
    Order follows _CATEGORIES. Unknown types fall through to 'other'.

    SoftLock_EngineeringScreen items are skipped (UI system locks, not components).
    """
    _SORT_KEY = lambda c: (
        _safe_int(c.get("size")) or 99,
        _safe_int(c.get("grade")) or 99,
        (c.get("display_name") or "").lower(),
    )

    # Group by category-id via type map; unknowns → "other"
    by_cat = defaultdict(list)
    for c in components:
        cls = c.get("class", "")
        # Skip UI/system lock elements — not real components
        if "softlock_engineeringscreen" in cls.lower():
            continue
        cat_id = _TYPE_TO_CAT.get(c["type"], "other")
        by_cat[cat_id].append(c)

    # Sort each bucket
    for items in by_cat.values():
        items.sort(key=_SORT_KEY)

    # Build output in canonical category order
    categories = []
    for cat_id, cat_name, cat_type, css_cls in _CATEGORIES:
        items_raw = by_cat.get(cat_id, [])
        items_out = [_build_item(c, css_cls, shop_lookup) for c in items_raw]
        categories.append({
            "category-id":   cat_id,
            "category-name": cat_name,
            "category-type": cat_type,
            "count":         len(items_out),
            "items":         items_out,
        })

    return {"components": {"categories": categories}}


def run():
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    print("Building indexes...")
    uuid_idx = build_uuid_index()
    cls_idx  = build_classname_index()
    mfr_idx  = build_manufacturer_index(uuid_idx)
    loc_idx  = build_localization_index()

    print("\nScanning components...")
    components = scan_all_components(uuid_idx, cls_idx, loc_idx, mfr_idx)

    by_type = defaultdict(int)
    for c in components:
        by_type[c["type"]] += 1
    print(f"\n  {len(components):,} components found:")
    for t, n in sorted(by_type.items(), key=lambda x: -x[1]):
        print(f"    {t or '(blank)':<35s} {n:4d}")

    _shop_lookup = load_shop_lookup()
    print("\nGenerating HTML...")
    html = generate_html(components, _shop_lookup)
    out  = REPORTS_DIR / "components_preview.html"
    out.write_text(html, encoding="utf-8")
    print(f"Done. Report -> {out}")

    comp_data = components_to_json(components, shop_lookup=_shop_lookup)
    json_dir = REPORTS_DIR / "JSON"
    json_dir.mkdir(parents=True, exist_ok=True)
    json_out = json_dir / "components.json"
    json_out.write_text(json.dumps(comp_data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"JSON  -> {json_out}  ({json_out.stat().st_size:,} bytes)")
    sys.stdout.flush()

    return out


if __name__ == "__main__":
    run()
