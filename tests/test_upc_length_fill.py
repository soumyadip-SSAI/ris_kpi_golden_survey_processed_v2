"""upc_length_fill.csv: a length for a UPC whose master_upc_project value is empty; a master value always wins."""
import pandas as pd
import pytest

from ris_kpi import config
from ris_kpi.ris_view.project_master import fill_lengths, load_project_master


def master():
    return pd.DataFrame({"upc": ["N/02017/04001/GJ", "N/02001/12001/GJ", "N/01001/06001/GJ"],
                         "length_km": ["76", "102.3", "23.74"],
                         "lane_length_km": ["", "613.8", "189.92"]})


def test_fills_only_empty_values(tmp_path, monkeypatch, caplog):
    f = tmp_path / "fill.csv"
    f.write_text("upc,upc_length_km,upc_lane_length_km\n"
                 "N/02017/04001/GJ,,0\n"            # lane length empty in master -> 0; length_km blank = no fill
                 "N/02001/12001/GJ,1,2\n"           # master has both: kept, logged
                 "N/09999/01001/GJ,,5\n", encoding="utf-8")   # not in master: logged
    monkeypatch.setattr(config, "UPC_LENGTH_FILL_FILE", f)
    info = load_project_master(master()).set_index("upc")
    assert info.loc["N/02017/04001/GJ", "upc_lane_length_km"] == 0
    assert info.loc["N/02017/04001/GJ", "upc_length_km"] == 76
    assert tuple(info.loc["N/02001/12001/GJ"]) == (102.3, 613.8)
    assert tuple(info.loc["N/01001/06001/GJ"]) == (23.74, 189.92)
    assert "kept (list says" in caplog.text and "not in master_upc_project" in caplog.text


def test_no_file_changes_nothing(tmp_path):
    info = load_project_master(master())
    assert info["upc_lane_length_km"].isna().sum() == 1                      # conftest: no fill file
    assert fill_lengths(info, tmp_path / "missing.csv") is info


def test_bad_file(tmp_path):
    f = tmp_path / "fill.csv"
    f.write_text("upc,lane\nN/02017/04001/GJ,0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="needs a upc column"):
        fill_lengths(load_project_master(master()), f)


def test_repository_fill_list(monkeypatch):
    """upc_length_fill.csv of this repo: N/02017/04001/GJ lane length 0 (empty in master, 2026-12-22)."""
    monkeypatch.setattr(config, "UPC_LENGTH_FILL_FILE", config.ROOT_DIR / "upc_length_fill.csv")
    info = load_project_master(master()).set_index("upc")
    assert info.loc["N/02017/04001/GJ", "upc_lane_length_km"] == 0
