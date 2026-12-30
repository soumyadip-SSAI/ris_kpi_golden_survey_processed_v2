"""Pre-check (READ-ONLY): detected_on in every silver table the RIS run reads (cracking left out when CONSIDER_CRACKING
is False), per survey of a list file, as the run finds them (upc_aliases.csv, detected_on_fill.csv).

Usage (from the repository folder, venv active):  python tools/check_detected_on.py [upc_to_run.csv]

  OK              every row of every table has a date, and there is one date in the survey
  FILL LISTED     rows without a date, but detected_on_fill.csv gives the date (the run fills them)
  EMPTY ROWS      rows without a date and one date elsewhere in the survey: the run FAILS or splits the survey
                  -> add the survey to detected_on_fill.csv with that date
  NO DATE         no date in any table -> a date is needed in detected_on_fill.csv
  SEVERAL DATES   more than one date in the survey's tables -> check before running
  NO SILVER       no silver folder for the survey
"""
import sys

from ris_kpi import config
from ris_kpi.common import detected_on as dn
from ris_kpi.common import silver

SHORT = {"master_roughness_parent": "rough_par", "master_roughness_as_per_ca": "rough_ca",
         "master_roughness_child_10m": "rough_10m", "master_rutting_parent": "rut_par",
         "master_rutting_as_per_ca": "rut_ca", "master_rutting_child_10m": "rut_10m",
         "master_cracking_as_per_ca": "crack_ca", "master_cracking_10m": "crack_10m",
         "master_pothole": "pothole", "master_ravelling": "ravelling"}


def table_dates(location):
    """(rows, rows without a date, set of dates); rows None when the file has no detected_on column."""
    try:
        col = silver._read(location, ["detected_on"])["detected_on"]
    except (KeyError, ValueError):
        return None, 0, set()
    empty = dn._empty(col)
    return len(col), int(empty.sum()), set(col[~empty].astype(str).str.strip().str[:10])


def main(path):
    skip = config.left_out_tables()
    tables = [t for t in config.SURVEY_DATE_TABLES if t not in skip]
    given_all = dn._given(str(config.DETECTED_ON_FILL_FILE))
    counts = {}
    print(f"tables checked: {', '.join(SHORT.get(t, t) for t in tables)}\n")
    for scope in silver.listed_scopes(path):
        name = f"{scope['UPC']} P{scope['Phase']}C{scope['Cycle']} {scope['Zone']}"
        folder = "/".join([str(config.SILVER_INPUT_DIR).rstrip("/"), *silver.silver_scope_folders(scope)])
        files = dn._files(folder)
        if not files:
            print(f"{name:<32} NO SILVER")
            counts["NO SILVER"] = counts.get("NO SILVER", 0) + 1
            continue
        dates, empty_parts = set(), []
        for t in tables:
            if t not in files:
                continue
            rows, empty, found = table_dates(files[t])
            dates |= found
            if rows is None:
                empty_parts.append(f"{SHORT.get(t, t)} no column")
            elif empty:
                empty_parts.append(f"{SHORT.get(t, t)} {empty:,}/{rows:,}")
        given = given_all.get((scope["Zone"], scope["Phase"], scope["Cycle"], scope["UPC"].upper()))
        if len(dates) > 1:
            status = "SEVERAL DATES"
        elif empty_parts and given and (not dates or given in dates):
            status = "FILL LISTED"
        elif empty_parts and given:
            status = "SEVERAL DATES"            # fill file date differs from the silver date: the run stops
        elif empty_parts and dates:
            status = "EMPTY ROWS"
        elif empty_parts or not dates:
            status = "NO DATE"
        else:
            status = "OK"
        counts[status] = counts.get(status, 0) + 1
        extra = f"  empty: {'; '.join(empty_parts)}" if empty_parts else ""
        fill = f"  fill file: {given}" if given else ""
        print(f"{name:<32} {status:<14} {', '.join(sorted(dates)) or '-'}{fill}{extra}")
    print("\n" + ", ".join(f"{k} {v}" for k, v in counts.items()))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(config.UPC_LIST_FILE))
