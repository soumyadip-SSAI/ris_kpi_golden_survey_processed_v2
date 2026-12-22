"""CONSIDER_CRACKING / CONSIDER_POTHOLE False: the defect type is left out of the RIS view - its silver tables get no
status table, intermediate_10m_data has no cracking rows / columns (final_flag from roughness + rutting only), and
ris_view_data has no rows of it and leaves it out of the Total row (count and length)."""
import pandas as pd
import pytest

from ris_kpi import config
from ris_kpi.ris_view.intermediate_10m import build_intermediate_10m, ca_only, line_defect_10m
from ris_kpi.ris_view.view_table import build_view

from test_new_logic import line_tables, rows
from test_no_pothole import M10, UPC


def switches(monkeypatch, cracking, pothole):
    monkeypatch.setattr(config, "CONSIDER_CRACKING", cracking)
    monkeypatch.setattr(config, "CONSIDER_POTHOLE", pothole)


@pytest.mark.parametrize("cracking, pothole, out", [
    (True, True, []), (False, True, ["Cracking"]), (True, False, ["Pothole"]), (False, False, ["Cracking", "Pothole"])])
def test_left_out_defects(monkeypatch, cracking, pothole, out):
    switches(monkeypatch, cracking, pothole)
    assert config.left_out_defects() == out


def test_status_tables_without_left_out_tables(monkeypatch):
    switches(monkeypatch, False, False)
    assert set(config.status_tables()) == {"master_roughness_parent", "master_rutting_parent", "master_ravelling"}
    assert config.left_out_tables() == {"master_cracking_as_per_ca", "master_cracking_10m", "master_pothole"}
    switches(monkeypatch, True, True)
    assert config.status_tables() == config.RisView.STATUS_TABLES and config.left_out_tables() == set()


def test_defaults_of_this_copy():
    text = (config.ROOT_DIR / ".env").read_text(encoding="utf-8")
    assert "CONSIDER_CRACKING=False" in text and "CONSIDER_POTHOLE=True" in text
    assert "S3_GOLD_OUTPUT_DIR=s3://dhms-new-stgae/DHMS/NSV/Gold/Processed_surveys\n" in text


def test_intermediate_without_cracking_final_flag_from_roughness_and_rutting():
    rough = line_defect_10m(*line_tables("1", ["1", "0"], "Open")[:2],
                            ca_only(line_tables("1", ["1", "0"], "Open")[2], "As per IRC", "r"), "roughness")
    rut = line_defect_10m(*line_tables("0", ["1", "1"], "Open"), "rutting")
    m = build_intermediate_10m(rough, rut, rough.iloc[0:0])          # cracking left out: no rows
    assert (m["final_flag"] == (m["roughness_final_flag"] | m["rutting_final_flag"])).all()
    assert m["cracking_final_flag"].sum() == 0


def count_tables():
    return {
        "Roughness": rows(id=["a"], breach_flag=["1"], final_status=["Open"], pavement_type=["Asphalt"]),
        "Rutting": rows(id=["a"], breach_flag=["0"], final_status=["Open"], pavement_type=["Asphalt"]),
        "Ravelling": rows(id=["a", "b"], breach_flag=["1", "1"], final_status=["Open", "Closed"],
                          pavement_type=["Asphalt", "Asphalt"]),
    }


def test_view_without_cracking_and_pothole():
    intermediate = M10.drop(columns=[c for c in M10.columns if c.startswith("cracking_")])
    view = build_view(count_tables(), intermediate, UPC)
    assert set(view.defect_type) == {"Roughness", "Rutting", "Ravelling", "Total"}
    total = view[view.defect_type == "Total"].set_index("status")
    assert total.loc["open", "total_defects_ca"] == 2 and total.loc["close", "total_defects_ca"] == 1
    # Total length = length of the final_flag rows (roughness / rutting only once cracking is left out)
    flagged = intermediate[intermediate["final_flag"] == 1]
    for status, label in (("Open", "open"), ("Closed", "close")):
        exp = round(flagged.loc[flagged["total_status"] == status, "length_m"].sum(), 3)
        assert total.loc[label, "affected_length_ca_m"] == exp


# --- Pothole count: is_defect == 1 (POTHOLE_COUNT_COLUMN), not breach_flag; length stays 0 ---

def potholes(**extra):
    return rows(id=["p1", "p2", "p3", "p4", "p4"], breach_flag=["1", "1", "1", "0", "0"],
                final_status=["Open", "Open", "Closed", "Open", "Open"],
                pavement_type=["Asphalt", "Asphalt", "Cement Concrete", "Asphalt", "Asphalt"], **extra)


def pothole_rows(view):
    p = view[view.defect_type == "Pothole"]
    return {(r.pavement_type, r.status): (r.total_defects_ca, r.affected_length_ca_m) for r in p.itertuples()}


def test_pothole_counts_is_defect_not_breach_flag(monkeypatch):
    monkeypatch.setattr(config, "POTHOLE_COUNT_COLUMN", "is_defect")
    tables = {**count_tables(), "Pothole": potholes(is_defect=["1", "0", "1", "1", "1"])}
    view = build_view(tables, M10.drop(columns=[c for c in M10.columns if c.startswith("cracking_")]), UPC)
    # p1 (is_defect 1) + p4 (breach 0 but is_defect 1, twice -> distinct once) open Asphalt; p2 is_defect 0 not counted
    assert pothole_rows(view) == {("Asphalt", "open"): (2, 0), ("Asphalt", "close"): (0, 0),
                                  ("Cement Concrete", "open"): (0, 0), ("Cement Concrete", "close"): (1, 0)}
    total = view[view.defect_type == "Total"].set_index("status")
    assert total.loc["open", "total_defects_ca"] == 2 + 1 + 1 and total.loc["close", "total_defects_ca"] == 1 + 1
    # other defect types still count breach_flag: Rutting (breach 0) = 0
    assert view.loc[view.defect_type == "Rutting", "total_defects_ca"].sum() == 0


@pytest.mark.parametrize("value", ["1", "1.0", "True", "true", 1, 1.0, True])
def test_is_defect_values_counted(monkeypatch, value):
    monkeypatch.setattr(config, "POTHOLE_COUNT_COLUMN", "is_defect")
    tables = {"Pothole": rows(id=["p1"], is_defect=[value], final_status=["Open"], pavement_type=["Asphalt"])}
    view = build_view(tables, M10.drop(columns=[c for c in M10.columns if c.startswith("cracking_")]), UPC)
    assert pothole_rows(view)[("Asphalt", "open")] == (1, 0)


def test_pothole_without_is_defect_column_stops(monkeypatch):
    monkeypatch.setattr(config, "POTHOLE_COUNT_COLUMN", "is_defect")
    with pytest.raises(ValueError, match="is_defect"):
        build_view({**count_tables(), "Pothole": potholes()}, M10, UPC)


def test_pothole_count_column_setting(monkeypatch):
    monkeypatch.setattr(config, "POTHOLE_COUNT_COLUMN", "is_defect")
    assert config.count_column("Pothole") == "is_defect"
    assert {config.count_column(d) for d in ("Roughness", "Rutting", "Cracking", "Ravelling")} == {"breach_flag"}
    assert "POTHOLE_COUNT_COLUMN=is_defect\n" in (config.ROOT_DIR / ".env").read_text(encoding="utf-8")
