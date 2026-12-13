import json
from datetime import date

import pytest

import refresh_faa as rf


def test_due_cycle():
    assert rf.due_cycle("2026-12-24", date(2026, 12, 23)) is None
    assert rf.due_cycle("2026-12-24", date(2026, 12, 24)) == date(2026, 12, 24)
    assert rf.due_cycle("2026-12-24", date(2027, 1, 22)) == date(2027, 1, 21)


def setup(tmp_path, monkeypatch, effective, airports):
    out = tmp_path / "airports"
    out.mkdir()
    (out / "cycle.json").write_text(json.dumps(
        {"next_cycle": "2026-12-24", "counts": {"airports": 100, "runways": 100, "frequencies": 100}}))

    def fake_ingest(zip_path, new_dir):
        new_dir.mkdir()
        (new_dir / "new").touch()
        return {"effective": effective, "counts": {"airports": airports, "runways": 100, "frequencies": 100}}

    monkeypatch.setattr(rf, "ingest", fake_ingest)
    return out


def test_swaps_in_good_data(tmp_path, monkeypatch):
    out = setup(tmp_path, monkeypatch, "2026-12-24", 100)
    assert rf.refresh(out, date(2026, 12, 24), fetch=lambda c, d: d)
    assert (out / "new").exists()


@pytest.mark.parametrize("effective,airports", [("2026-11-26", 100), ("2026-12-24", 50)])
def test_keeps_old_data_when_new_is_wrong(tmp_path, monkeypatch, effective, airports):
    out = setup(tmp_path, monkeypatch, effective, airports)
    with pytest.raises(SystemExit):
        rf.refresh(out, date(2026, 12, 24), fetch=lambda c, d: d)
    assert not (out / "new").exists() and (out / "cycle.json").exists()
