"""Before the push (READ-ONLY, DB connection set read-only): what prod ris_view_kpi / ris_trends_kpi already hold for the
UPCs of a list file (every phase / cycle), and for each listed survey prod vs the new gold ris_view_data.

Usage (from the repository folder, venv active):  python tools/prod_ris_check.py [upc_to_run.csv]

Nothing in prod for a survey -> the push inserts it; already there -> the push updates it. Old rows (cracking, another
date) are not removed by the push: ask before pushing such a survey.
"""
import os
import sys
import warnings

warnings.filterwarnings("ignore")
import logging

logging.disable(logging.CRITICAL)
import pandas as pd
import psycopg2

from ris_kpi import config
from ris_kpi.common.storage import read_text

for line in (config.ROOT_DIR / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 30)
pd.set_option("display.max_rows", 500)

runs = pd.read_csv(sys.argv[1] if len(sys.argv) > 1 else config.UPC_LIST_FILE, dtype=str)
upcs = sorted(runs["upc"].unique())
schema = os.environ.get("DB_SCHEMA") or "public"
conn = psycopg2.connect(host=os.environ["DB_HOST"], port=int(os.environ.get("DB_PORT") or 5432),
                        dbname=os.environ["DB_NAME"], user=os.environ["DB_USER"],
                        password=os.environ["DB_PASSWORD"], connect_timeout=15, application_name="prod_ris_check")
conn.set_session(readonly=True)
view = pd.read_sql(f"SELECT * FROM {schema}.ris_view_kpi WHERE upc = ANY(%(u)s)", conn, params={"u": upcs})
trends = pd.read_sql(f"SELECT * FROM {schema}.ris_trends_kpi WHERE upc = ANY(%(u)s)", conn, params={"u": upcs})
conn.close()
for df in (view, trends):
    for c in ("phase", "cycle"):
        if c in df.columns:
            df[c] = df[c].astype(str).str.replace(r"\.0$", "", regex=True)
    df["sid"] = df["survey_id"].astype(str).str[:8]
    df["date"] = df["defect_detected_on"].astype(str).str[:10]

latest = {(r.upc, str(r.phase), str(r.cycle)) for r in runs.itertuples()}
num = lambda s: pd.to_numeric(s, errors="coerce").fillna(0)
view["n"], view["len"] = num(view["total_defects_ca"]), num(view["affected_length_ca_m"])

print("=== 1. prod ris_view_kpi: every survey of these UPCs ===")
rows = []
for (upc, ph, cy, date, sid), g in view.groupby(["upc", "phase", "cycle", "date", "sid"], dropna=False):
    tot = g[g.defect_type == "Total"]
    rows.append({"upc": upc, "P": ph, "C": cy, "date": date, "survey_id": sid, "rows": len(g),
                 "latest": "YES" if (upc, ph, cy) in latest else "",
                 "cracking_rows": int((g.defect_type == "Cracking").sum()),
                 "open_total": int(tot.loc[tot.status == "open", "n"].sum()),
                 "close_total": int(tot.loc[tot.status == "close", "n"].sum()),
                 "open_len_m": round(tot.loc[tot.status == "open", "len"].sum(), 1),
                 "pothole_open": int(g.loc[(g.defect_type == "Pothole") & (g.status == "open"), "n"].sum()),
                 "created": str(g["created_at"].max())[:10] if "created_at" in g else ""})
v = pd.DataFrame(rows)
print(v.to_string(index=False) if len(v) else "(none)")
missing = sorted({u for u, _, _ in latest} - set(view.upc))
print(f"\nUPCs with NO ris_view_kpi rows: {missing or 'none'}")
print(f"surveys in prod: {len(v)} | latest (listed) present: {int((v.latest == 'YES').sum()) if len(v) else 0} of "
      f"{len(latest)} | other (non-latest) surveys: {int((~(v.latest == 'YES')).sum()) if len(v) else 0} "
      f"({int(v.loc[~(v.latest == 'YES'), 'rows'].sum()) if len(v) else 0} rows)")

print("\n=== 2. prod ris_trends_kpi: rows per survey ===")
t = trends.groupby(["upc", "date", "sid"], dropna=False).size().rename("rows").reset_index()
print(t.to_string(index=False) if len(t) else "(none)")

print("\n=== 3. latest survey: prod vs new gold ris_view_data (Total + Pothole + Cracking, open) ===")
out = []
for r in runs.itertuples():
    folder = f"{config.GOLD_OUTPUT_DIR}/Zone={r.zone}/Phase={r.phase}/Cycle={r.cycle}/UPC={r.upc.replace('/', '_')}"
    gold = read_text(f"{folder}/ris_view_data.csv")
    gold["n"], gold["len"] = num(gold["total_defects_ca"]), num(gold["affected_length_ca_m"])
    p = view[(view.upc == r.upc) & (view.phase == str(r.phase)) & (view.cycle == str(r.cycle))]
    gsid = str(gold["survey_id"].dropna().iloc[0])[:8] if gold["survey_id"].notna().any() else ""
    def pick(df, d, st, col="n"):
        return df.loc[(df.defect_type == d) & (df.status == st), col].sum()
    out.append({"survey": f"{r.upc} P{r.phase}C{r.cycle}", "prod_rows": len(p), "gold_rows": len(gold),
                "sid prod/gold": f"{','.join(sorted(p.sid.unique())) or '-'} / {gsid}",
                "date prod/gold": f"{','.join(sorted(p.date.unique())) or '-'} / {gold['defect_detected_on'].iloc[0]}",
                "Total open p/g": f"{int(pick(p, 'Total', 'open'))} / {int(pick(gold, 'Total', 'open'))}",
                "Total close p/g": f"{int(pick(p, 'Total', 'close'))} / {int(pick(gold, 'Total', 'close'))}",
                "Tot len open p/g": f"{pick(p, 'Total', 'open', 'len'):.0f} / {pick(gold, 'Total', 'open', 'len'):.0f}",
                "Pothole open p/g": f"{int(pick(p, 'Pothole', 'open'))} / {int(pick(gold, 'Pothole', 'open'))}",
                "Crack open prod": int(pick(p, 'Cracking', 'open'))})
print(pd.DataFrame(out).to_string(index=False))
