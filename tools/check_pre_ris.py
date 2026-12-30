"""Pre-check before `ris-kpi run` (READ-ONLY): is every survey of a run list ready to run?

Usage (from the repository folder, venv active):
    python tools/check_pre_ris.py                  # upc_to_run.csv
    python tools/check_pre_ris.py my_list.csv      # any list with columns upc, phase, cycle, zone

Checks each survey with the same settings and helpers as the run (config, upc_aliases.csv, upc_length_fill.csv):
  silver      the survey's silver folder exists and has every table the run needs. Cracking tables are needed only
              when CONSIDER_CRACKING is on (off in this copy). master_pothole is optional when POTHOLE_OPTIONAL is on
              (default): a survey without it is READY and its Pothole rows are written as 0. master_ravelling is
              optional (new-format surveys have none).
  detected_on one date in master_roughness_parent / master_pothole
  survey_id   exactly one 'Survey Final Approved' wfm_survey_schedule id for upc + phase + cycle (WFM alias applied)
  lengths     master_upc_project length_km and lane_length_km filled (master alias and upc_length_fill.csv applied)

Prints one line per survey and writes pre_ris_ready.csv / pre_ris_not_ready.csv (REPORTS, not run lists: always run
upc_to_run.csv itself). For empty detected_on cells per table, run tools/check_detected_on.py too.
"""
import logging
import sys
import warnings

warnings.filterwarnings("ignore")
logging.disable(logging.CRITICAL)

import pandas as pd  # noqa: E402

from ris_kpi import config  # noqa: E402
from ris_kpi.common import detected_on as dn  # noqa: E402
from ris_kpi.common import silver  # noqa: E402
from ris_kpi.common.db_ids import survey_id_lookup  # noqa: E402
from ris_kpi.common.db_tables import load_db_tables  # noqa: E402
from ris_kpi.common.keys import upc_slash  # noqa: E402
from ris_kpi.ris_view.project_master import load_project_master  # noqa: E402

DATE_TABLES = [config.ROUGHNESS_TABLES["parent"], config.POTHOLE_TABLE]


def needed_tables():
    """(required tables, optional tables) of this run's settings."""
    left_out = config.left_out_tables()
    optional = set(config.OPTIONAL_SILVER_TABLES)
    if config.POTHOLE_OPTIONAL:
        optional.add(config.POTHOLE_TABLE)
    tables = [t for t in config.SURVEY_DATE_TABLES if t not in left_out]
    return [t for t in tables if t not in optional], [t for t in tables if t in optional]


def short(table):
    return table.replace("master_", "")


def dates_of(location):
    try:
        col = silver._read(location, ["detected_on"])["detected_on"]
    except (KeyError, ValueError):
        return set()
    return set(pd.to_datetime(col, errors="coerce").dropna().dt.strftime("%Y-%m-%d"))


def main(path):
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    scopes = silver.read_upc_list(path)                  # validated, duplicates dropped
    required, optional = needed_tables()
    print(f"list: {path} - {len(raw)} rows, {len(scopes)} surveys"
          + (f" ({len(raw) - len(scopes)} duplicate / empty rows dropped)" if len(raw) > len(scopes) else ""))
    print(f"required silver tables ({len(required)}): {', '.join(short(t) for t in required)}")
    print(f"optional: {', '.join(short(t) for t in optional)}"
          + (" | pothole missing -> Pothole 0 (POTHOLE_OPTIONAL)" if config.POTHOLE_TABLE in optional else ""))

    db = load_db_tables(config.DB_TABLES_DIR, ["wfm_survey_schedule", "master_upc_project"])
    print(f"DB tables from: {config.DB_TABLES_DIR}\n")
    wfm = db["wfm_survey_schedule"]
    ids = survey_id_lookup(wfm)
    wfm_keys = pd.DataFrame({"u": upc_slash(wfm["upc"].astype("string").str.strip()).str.upper(),
                             "ph": wfm["survey_phase"].astype("string").str.strip().str.replace(r"\.0$", "", regex=True),
                             "cy": wfm["survey_cycle"].astype("string").str.strip().str.replace(r"\.0$", "", regex=True),
                             "st": wfm["current_status"].astype("string").str.strip()})
    lengths = load_project_master(db["master_upc_project"])

    rows = []
    for scope in scopes:
        upc, ph, cy, zone = scope["UPC"], scope["Phase"], scope["Cycle"], scope["Zone"]
        folder = "/".join([str(config.SILVER_INPUT_DIR).rstrip("/"), *silver.silver_scope_folders(scope)])
        files = dn._files(folder)
        missing = [t for t in required if t not in files]
        dates = set()
        for t in DATE_TABLES:
            if t in files:
                dates |= dates_of(files[t])

        hit = ids[(ids["_upc"].str.upper() == upc.upper()) & (ids["_phase"] == ph) & (ids["_cycle"] == cy)]
        m = lengths[lengths["upc"].str.upper() == upc.upper()]

        reasons = []
        if not files:
            reasons.append("NO SILVER FOLDER")
        elif missing:
            reasons.append("silver missing " + ",".join(short(t) for t in missing))
        if files and not dates:
            reasons.append("no detected_on")
        if len(dates) > 1:
            reasons.append(f"{len(dates)} detected_on dates")
        if hit.empty:
            w = wfm_keys[(wfm_keys.u == upc.upper()) & (wfm_keys.ph == ph) & (wfm_keys.cy == cy)]
            approved = int((w.st.str.lower() == "survey final approved").sum())
            if approved > 1:
                reasons.append(f"NO survey_id ({approved} approved ids)")
            elif len(w):
                reasons.append(f"NO survey_id (wfm: {', '.join(sorted(w.st.dropna().unique()))})")
            else:
                reasons.append("NO survey_id (not in wfm for this phase/cycle)")
        if m.empty:
            reasons.append("NOT in master_upc_project")
        else:
            if pd.isna(m["upc_length_km"].iloc[0]):
                reasons.append("length_km empty")
            if pd.isna(m["upc_lane_length_km"].iloc[0]):
                reasons.append("lane_length_km empty")

        rows.append({
            "survey": f"{upc} P{ph}C{cy} {zone}",
            "silver tables": f"{len(required) - len(missing) if files else 0}/{len(required)}",
            "pothole": "yes" if config.POTHOLE_TABLE in files else ("-" if not files else
                                                                     ("none -> 0" if config.POTHOLE_OPTIONAL else "MISSING")),
            "ravelling": "yes" if config.RAVELLING_TABLE in files else "-",
            "detected_on": ",".join(sorted(dates)) or "-",
            "survey_id": (str(hit["survey_id"].iloc[0])[:8] + "...") if len(hit) else "-",
            "lane_km": "-" if m.empty or pd.isna(m["upc_lane_length_km"].iloc[0]) else m["upc_lane_length_km"].iloc[0],
            "status": "READY" if not reasons else "; ".join(reasons),
        })

    t = pd.DataFrame(rows)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_colwidth", 90)
    pd.set_option("display.max_rows", 2000)
    print(t.to_string(index=False))
    ok = t.status.eq("READY")
    no_pothole = int((ok & t.pothole.eq("none -> 0")).sum())
    print(f"\n{int(ok.sum())} READY, {int((~ok).sum())} NOT READY"
          + (f" | {no_pothole} READY without master_pothole (Pothole 0)" if no_pothole else ""))
    t[~ok].to_csv("pre_ris_not_ready.csv", index=False)
    t[ok].to_csv("pre_ris_ready.csv", index=False)
    print("reports: pre_ris_ready.csv, pre_ris_not_ready.csv (not run lists)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(config.UPC_LIST_FILE))
