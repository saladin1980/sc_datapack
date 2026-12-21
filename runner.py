"""
SC DataPack Pipeline — Main Runner
====================================
Zero configuration needed. Just place Data.p4k in this folder and run:

  python runner.py

A virtual environment with all dependencies is created automatically on
first run (~1-2 min). Subsequent runs are instant.

Caching rules:
  - Extraction : skips automatically when version already matches
                 (checked inside extractor.py against Data_Extraction/.version)
  - Reports    : each report skips if its HTML file already exists
  - Version bump: if a new game patch is detected, all stale HTML reports are
                  cleared automatically so they rebuild against the fresh data
  - Use --force to rebuild reports even if HTML files are present
  - Use --only  to run a single report regardless of HTML existence

Crash recovery / resume:
  If the pipeline crashes mid-run (e.g. after extraction but before reports),
  just re-run with no flags: python runner.py
  Extraction is skipped (version already matches), and only the missing
  HTML reports are built. Nothing is ever re-done unnecessarily.

Optional flags:
  python runner.py --skip-extract      # skip extraction, run reports only
  python runner.py --force             # rebuild all reports even if they exist
  python runner.py --only ships        # run just one report (always runs it)
                                       # ships / components / armor / weapons / vehicles / items / shops
                                       # mining / mining gear / crafting / crafting calc / loot tables
"""
import os
import sys
import time
import subprocess
from pathlib import Path

ROOT    = Path(__file__).parent
SCRIPTS = ROOT / "SCRIPTS"

sys.path.insert(0, str(SCRIPTS))
from config.settings import P4K_PATH, OUTPUT_DIR, REPORTS_DIR

VENV_DIR    = ROOT / "Tools" / "venv"
VENV_PYTHON = VENV_DIR / "Scripts" / "python.exe"  # Windows

# Pipeline steps — (name, script, is_extract, output_html)
# output_html: filename written to REPORTS_DIR, or None for extraction
STEPS = [
    ("Extraction",       SCRIPTS  / "pipeline" / "extractor.py",               True,  None),
    ("Shops",            SCRIPTS  / "pipeline" / "shops.py",                    False, "shops.html"),
    ("Ships",            SCRIPTS  / "pipeline" / "ships.py",                    False, "ships_preview.html"),
    ("Components",       SCRIPTS  / "pipeline" / "components.py",               False, "components_preview.html"),
    ("Armor",            SCRIPTS  / "pipeline" / "armor.py",                    False, "armor_preview.html"),
    ("Weapons",          SCRIPTS  / "pipeline" / "weapons.py",                  False, "weapons_preview.html"),
    ("Vehicles",         SCRIPTS  / "pipeline" / "groundvehicles.py",           False, "groundvehicles.html"),
    ("Items",            SCRIPTS  / "pipeline" / "items.py",                    False, "items_preview.html"),
    ("Mining",           SCRIPTS  / "pipeline" / "mining_report.py",             False, "mining_report.html"),
    ("Mining Gear",      SCRIPTS  / "pipeline" / "mining_attachments_report.py", False, "mining_attachments_report.html"),
    ("Crafting",         SCRIPTS  / "pipeline" / "crafting_report.py",           False, "crafting_report.html"),
    ("Crafting Calc",    SCRIPTS  / "pipeline" / "crafting_calculator.py",       False, "crafting_calculator.html"),
    ("Loot Tables",      SCRIPTS  / "pipeline" / "loot_report.py",               False, "loot_report.html"),
]

# Report metadata — used by index.html generator
REPORT_FILES = [
    ("ships_preview.html",              "Ships",            "257 ships — full loadout, ports resolved, insurance times"),
    ("components_preview.html",         "Components",       "1,791 equippable ship components by type"),
    ("armor_preview.html",              "Armor",            "2,208 player armor pieces — resistances, storage, signatures"),
    ("weapons_preview.html",            "Weapons",          "166 ship + 333 FPS weapons + 102 attachments"),
    ("groundvehicles.html",             "Ground Vehicles",  "27 player ground vehicles — specs, dimensions, insurance"),
    ("items_preview.html",              "Items",            "501 consumables, food, melee, throwables, tools + chips"),
    ("shops.html",                      "Shops",            "6,300+ shop inventory entries — what sells where and at what price"),
    ("mining_report.html",              "Mining",           "Mineable elements, rock compositions, FPS minables"),
    ("mining_attachments_report.html",  "Mining Gear",      "Ship mining lasers, active/passive modules, FPS gadgets"),
    ("crafting_report.html",            "Crafting",         "Crafting blueprints — item families, parts, variants, stat modifiers"),
    ("crafting_calculator.html",        "Crafting Calc",    "Interactive calculator — enter mineral inventory, see craftable items"),
    ("loot_report.html",                "Loot Tables",      "Loot tables by location type with archetype slot breakdown"),
]


# ── Venv bootstrap ────────────────────────────────────────────────────────────

def _patch_scdatatools():
    """
    Overwrite the installed scdatatools forge/ and sc/__init__.py with the
    patched versions bundled in patches/scdatatools/.

    PyPI 1.0.4 is missing DataCore v6 support (SC 4.7+) and hardcodes
    Game.dcb instead of Game2.dcb.  The bundled files are from the GitLab
    HEAD commit that handles both; they are applied unconditionally so that
    even a previously broken venv gets fixed on the next run.
    """
    import shutil
    _site = VENV_DIR / "Lib" / "site-packages" / "scdatatools"
    _patch_src = ROOT / "patches" / "scdatatools"
    if not _site.exists() or not _patch_src.exists():
        return
    # Overwrite forge/ directory
    _forge_dst = _site / "forge"
    _forge_src = _patch_src / "forge"
    if _forge_src.exists():
        shutil.copytree(str(_forge_src), str(_forge_dst), dirs_exist_ok=True)
    # Overwrite sc/ directory (component_manager + __init__ missing/changed in PyPI)
    _sc_dst = _site / "sc"
    _sc_src = _patch_src / "sc"
    if _sc_src.exists():
        shutil.copytree(str(_sc_src), str(_sc_dst), dirs_exist_ok=True)
    # Overwrite engine/ directory (constants.py + model_utils.py missing/changed in PyPI)
    _engine_dst = _site / "engine"
    _engine_src = _patch_src / "engine"
    if _engine_src.exists():
        shutil.copytree(str(_engine_src), str(_engine_dst), dirs_exist_ok=True)
    print("  Applied scdatatools patches (forge + sc + engine)")
    sys.stdout.flush()


def _ensure_venv():
    """Create Tools/venv with scdatatools if needed, then restart inside it."""
    if sys.prefix != sys.base_prefix:
        return  # already running inside a venv

    # Always apply Game2.dcb patch on existing venvs before restarting —
    # catches venvs created before this fix was added.
    if VENV_PYTHON.exists():
        _patch_scdatatools()

    if not VENV_PYTHON.exists():
        print("First run: creating virtual environment in Tools/venv/ ...")
        sys.stdout.flush()
        VENV_DIR.parent.mkdir(parents=True, exist_ok=True)
        import venv as _venv
        _venv.create(str(VENV_DIR), with_pip=True)

        print("Installing dependencies (first run only, ~1-2 min) ...")
        sys.stdout.flush()

        # scdatatools install strategy for Python 3.12:
        #   PyPI 1.0.4 hardcodes "Data/Game.dcb" (SC now uses Game2.dcb) and uses
        #   `from distutils.util import strtobool` (removed in 3.12).
        #   GitLab HEAD has both fixes — try it first with auth prompts suppressed
        #   so it fails fast on machines without GitLab access.
        #   If GitLab is unavailable, install PyPI + patch Game.dcb -> Game2.dcb.
        #   setuptools is installed first to provide the distutils shim for PyPI path.
        subprocess.run(
            [str(VENV_PYTHON), "-m", "pip", "install", "setuptools", "--quiet"],
            check=True,
        )
        # Try GitLab archive zip first (direct HTTPS download — no git, no auth prompt).
        # Falls back to git+https (for mirrors/proxies that support it),
        # then PyPI as last resort (PyPI 1.0.4 has DCB parser issues with 4.7+
        # so it will be patched below, but may still fail on newer game formats).
        _GITLAB_ZIP = (
            "https://gitlab.com/scmodding/frameworks/scdatatools/-/archive/master/"
            "scdatatools-master.tar.gz"
        )
        _no_prompt = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "echo"}
        result = subprocess.run(
            [str(VENV_PYTHON), "-m", "pip", "install",
             _GITLAB_ZIP, "--no-deps", "--ignore-requires-python", "--quiet"],
        )
        if result.returncode != 0:
            print("  GitLab zip failed, trying git+https ...")
            sys.stdout.flush()
            result = subprocess.run(
                [str(VENV_PYTHON), "-m", "pip", "install",
                 "git+https://gitlab.com/scmodding/frameworks/scdatatools.git",
                 "--no-deps", "--ignore-requires-python", "--quiet"],
                env=_no_prompt,
            )
        if result.returncode != 0:
            print("  git+https failed, falling back to PyPI ...")
            sys.stdout.flush()
            result = subprocess.run(
                [str(VENV_PYTHON), "-m", "pip", "install",
                 "scdatatools", "--no-deps", "--ignore-requires-python", "--quiet"],
            )
        if result.returncode != 0:
            print("ERROR: Failed to install scdatatools.")
            print("Check your internet connection and try again.")
            sys.exit(1)

        _patch_scdatatools()

        subprocess.run(
            [str(VENV_PYTHON), "-m", "pip", "install",
             "fnvhash", "hexdump", "humanize", "numpy", "packaging",
             "pycryptodome", "pyquaternion", "pyrsi", "rich", "tqdm",
             "xxhash", "zstandard", "line_profiler", "Pillow",
             "python-nubia", "sentry-sdk",
             "--quiet"],
            check=True,
        )

        print("Setup complete.")
        sys.stdout.flush()

    # Restart this process with the venv Python
    result = subprocess.run([str(VENV_PYTHON)] + sys.argv)
    sys.exit(result.returncode)


# ── Setup checks ─────────────────────────────────────────────────────────────

def _check_p4k():
    if not P4K_PATH.exists():
        print("ERROR: Data.p4k not found.")
        print("")
        print("To fix, copy .env.example to .env and set your path:")
        print("  SC_P4K_PATH=C:\\Program Files\\Roberts Space Industries\\StarCitizen\\LIVE\\Data.p4k")
        print("")
        print("Or place Data.p4k in the repo root folder:")
        print(f"  {ROOT}")
        sys.exit(1)
    print(f"Data.p4k : {P4K_PATH}  ({P4K_PATH.stat().st_size / 1e9:.1f} GB)")
    sys.stdout.flush()


# ── Pipeline runner ───────────────────────────────────────────────────────────

def _banner(text):
    print(f"\n{'=' * 60}")
    print(f"  {text}")
    print(f"{'=' * 60}")
    sys.stdout.flush()


def _run_step(name, script):
    _banner(name)
    t = time.time()
    # Pass SC_DATA_BASE so EXPLORER reports use Data_Extraction/ instead of EXPLORER_Data/
    env = {**os.environ, "SC_DATA_BASE": str(OUTPUT_DIR)}
    result = subprocess.run([sys.executable, str(script)], cwd=str(ROOT), env=env)
    elapsed = time.time() - t
    if result.returncode != 0:
        print(f"\nFAILED: {name} exited with code {result.returncode}")
        print(f"Fix the error above and re-run.")
        sys.exit(1)
    print(f"\nDone: {name} ({elapsed:.0f}s)")
    sys.stdout.flush()


def _write_index():
    """Generate HTML/index.html linking to all reports."""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    links = ""
    for filename, title, desc in REPORT_FILES:
        exists = (REPORTS_DIR / filename).exists()
        if exists:
            links += f'''
        <a href="{filename}" class="card">
            <div class="title">{title}</div>
            <div class="desc">{desc}</div>
        </a>'''
        else:
            links += f'''
        <div class="card disabled">
            <div class="title">{title}</div>
            <div class="desc">{desc} <em>(not yet generated)</em></div>
        </div>'''

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SC DataPack Reports</title>
<style>
  body {{ font-family: sans-serif; background: #0f1117; color: #e0e0e0; margin: 0; padding: 40px 20px; }}
  h1 {{ color: #7eb8f7; margin-bottom: 6px; }}
  p  {{ color: #888; margin-top: 0; margin-bottom: 32px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; max-width: 900px; }}
  .card {{ display: block; background: #1a1d27; border: 1px solid #2a2d3a; border-radius: 8px;
           padding: 20px 24px; text-decoration: none; color: inherit; transition: border-color .2s; }}
  .card:hover {{ border-color: #7eb8f7; }}
  .card.disabled {{ opacity: .4; cursor: default; }}
  .title {{ font-size: 1.2em; font-weight: 600; color: #7eb8f7; margin-bottom: 6px; }}
  .card.disabled .title {{ color: #888; }}
  .desc  {{ font-size: .9em; color: #aaa; line-height: 1.4; }}
</style>
</head>
<body>
<h1>SC DataPack Reports</h1>
<p>Star Citizen game data extracted from Data.p4k &mdash; open any report below.</p>
<div class="grid">{links}
</div>
</body>
</html>"""
    (REPORTS_DIR / "index.html").write_text(html, encoding="utf-8")
    print(f"  Index    : {REPORTS_DIR / 'index.html'}")


def main():
    _ensure_venv()  # no-op if already in venv; creates + restarts if not

    args = sys.argv[1:]
    skip_extract = "--skip-extract" in args
    force        = "--force" in args
    only = None
    if "--only" in args:
        idx = args.index("--only")
        if idx + 1 < len(args):
            only = args[idx + 1].lower()

    _banner("SC DataPack Pipeline")
    _check_p4k()

    # ── Version bump check ────────────────────────────────────────────────────
    # If the game version has changed since last extraction, clear all stale
    # HTML reports so they rebuild against the fresh data after re-extraction.
    # Only applies to a normal run (not --skip-extract / --only / --force,
    # which each have their own explicit intent).
    if not skip_extract and not only and not force:
        manifest   = P4K_PATH.parent / "build_manifest.id"
        version_file = OUTPUT_DIR / ".version"
        if manifest.exists() and version_file.exists():
            if manifest.read_text(encoding="utf-8").strip() != version_file.read_text(encoding="utf-8").strip():
                cleared = []
                for fn, _, _ in REPORT_FILES:
                    html = REPORTS_DIR / fn
                    if html.exists():
                        html.unlink()
                        cleared.append(fn)
                if cleared:
                    print(f"\nNew game version detected — cleared {len(cleared)} stale report(s) for rebuild.")
                    sys.stdout.flush()
    # ─────────────────────────────────────────────────────────────────────────

    total_start = time.time()
    ran = []

    for name, script, is_extract, out_html in STEPS:
        # Extraction: skip if --skip-extract flag set
        if is_extract and skip_extract:
            print(f"\nSkipping: {name} (--skip-extract)")
            continue

        # --only: skip extraction, skip non-matching reports
        if only and is_extract:
            continue
        if only and name.lower() != only:
            continue

        # Report steps: skip if HTML already exists (version is extraction's concern)
        if not is_extract and not force and not only and out_html:
            if (REPORTS_DIR / out_html).exists():
                print(f"\nSkipping: {name} ({out_html} already exists)")
                continue

        _run_step(name, script)
        ran.append(name)

    total_elapsed = time.time() - total_start
    _write_index()
    json_dir = REPORTS_DIR / "JSON"
    _banner(f"All done in {total_elapsed/60:.1f} min")
    print(f"  Steps    : {', '.join(ran) if ran else 'none (all up to date)'}")
    print(f"  Reports  : {REPORTS_DIR}")
    if json_dir.exists():
        print(f"  JSON     : {json_dir}")
    sys.stdout.flush()

    # Always check the pack for duplicate ids, even when every report was skipped.
    # One duplicate made a site build fail on 2026-12-20.
    from pipeline.check_pack import run as check_pack
    if check_pack(json_dir):
        sys.exit(1)


if __name__ == "__main__":
    main()
