"""After `ris-kpi run` (READ-ONLY): checks the gold output of every survey of a list file (this copy: cracking off,
pothole = is_defect).

Usage (from the repository folder, venv active):  python tools/gold_check.py [upc_to_run.csv]

Per survey: no cracking rows; one detected_on; Total count = sum of the defect types; pothole length 0; Total length =
intermediate_10m_data (final_flag = roughness | rutting). Last line: "<n> OK of <n>".
"""
import sys
import warnings

warnings.filterwarnings("ignore")
import logging

logging.disable(logging.CRITICAL)
import pandas as pd

from ris_kpi import config
from ris_kpi.common.storage import read_text

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 30)
runs = pd.read_csv(sys.argv[1] if len(sys.argv) > 1 else config.UPC_LIST_FILE, dtype=str)
out, bad = [], []
for r in runs.itertuples(index=False):
    folder = f"{config.GOLD_OUTPUT_DIR}/Zone={r.zone}/Phase={r.phase}/Cycle={r.cycle}/UPC={r.upc.replace('/', '_')}"
    name = f"{r.upc} P{r.phase}C{r.cycle}"
    try:
        v = read_text(f"{folder}/ris_view_data.csv")
        m = read_text(f"{folder}/intermediate_10m_data.csv")
        t = read_text(f"{folder}/ris_trends_data.csv")
    except Exception as e:  # noqa: BLE001
        bad.append(f"{name}: cannot read gold ({e})")
        continue
    v["n"] = pd.to_numeric(v["total_defects_ca"]).fillna(0)
    v["len"] = pd.to_numeric(v["affected_length_ca_m"]).fillna(0)
    issues = []
    if (v["defect_type"] == "Cracking").any() or any(c.startswith("cracking_") for c in m.columns):
        issues.append("cracking present")
    if v["defect_detected_on"].isna().any() or v["defect_detected_on"].nunique() > 1:
        issues.append(f"detected_on {sorted(v['defect_detected_on'].dropna().unique())} (+empty)")
    if m["defect_detected_on"].isna().any():
        issues.append("intermediate empty detected_on")
    row = {"survey": name, "rows": len(v), "date": v["defect_detected_on"].dropna().iloc[0] if len(v) else ""}
    for status in ("open", "close"):
        s = v[v["status"] == status]
        tot = s[s["defect_type"] == "Total"]
        parts = s[~(s["defect_type"] == "Total")]
        row[f"{status}_total"] = int(tot["n"].sum())
        if not int(tot["n"].sum()) == int(parts["n"].sum()):
            issues.append(f"{status} Total count {int(tot['n'].sum())} vs sum {int(parts['n'].sum())}")
        row[f"{status}_pothole"] = int(parts.loc[parts["defect_type"] == "Pothole", "n"].sum())
        if parts.loc[parts["defect_type"] == "Pothole", "len"].sum() > 0:
            issues.append(f"{status} pothole length not 0")
        # Total length = final_flag rows by total_status; final_flag = roughness | rutting
        st = "Open" if status == "open" else "Closed"
        flag = pd.to_numeric(m["final_flag"]).fillna(0)
        exp = pd.to_numeric(m.loc[(flag == 1) & (m["total_status"] == st), "length_m"]).sum()
        row[f"{status}_len_m"] = round(float(tot["len"].sum()), 1)
        if abs(float(tot["len"].sum()) - exp) > 0.01:
            issues.append(f"{status} Total length {tot['len'].sum()} vs intermediate {exp}")
    rr = (pd.to_numeric(m["roughness_final_flag"]).fillna(0).astype(int)
          | pd.to_numeric(m["rutting_final_flag"]).fillna(0).astype(int))
    if not (rr == pd.to_numeric(m["final_flag"]).fillna(0).astype(int)).all():
        issues.append("final_flag differs from roughness|rutting")
    for d in ("Roughness", "Rutting", "Pothole", "Ravelling"):
        row[d[:4]] = int(v.loc[(v["defect_type"] == d) & (v["status"] == "open"), "n"].sum()) \
            if (v["defect_type"] == d).any() else "-"
    row["trends"] = len(t)
    row["check"] = "OK" if not issues else "; ".join(issues)
    out.append(row)
df = pd.DataFrame(out)
print(df.to_string(index=False))
print(f"\n{(df['check'] == 'OK').sum()} OK of {len(runs)}" + (f" | {len(bad)} not readable" if bad else ""))
for b in bad:
    print(b)
