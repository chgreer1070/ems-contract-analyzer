"""Run the same integration cases that the required formal job runs."""
from pathlib import Path

def test_combined_amendment_verification(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "verification"))
    import amendment_checks
    rows = amendment_checks.run()
    assert len(rows) >= 13
    assert not [r for r in rows if r["status"] != "PASS"]


def test_combined_window_transitions(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "verification"))
    import window_checks
    rows = window_checks.run()
    assert len(rows) >= 14
    assert not [r for r in rows if r["status"] != "PASS"]


def test_mixed_notice_reopen(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "verification"))
    from window_checks import BASE, DOUBLE, prices, read
    from contracttwin.repository import SqliteReadingRepository

    path = str(tmp_path / "synthetic.sqlite")
    change = DOUBLE + '\n\nSection 1.2 is amended by substituting "Section 3.1" for "Section 2.1".'
    first = SqliteReadingRepository(path).save(read(BASE, change), "synthetic")
    store = SqliteReadingRepository(path)
    again = store.get(first.analysis_id)
    assert again == first
    assert [(e.date, e.operative) for e in prices(again)] == [
        ("2025-01-05", False), ("2026-02-04", True), ("2027-02-04", True)]
    ref, = [r for r in again.cross_references if r.operative and r.from_section == "1.2"]
    assert ref.to_section == "3.1" and ref.resolved and ref.citation == ref.citations[0]
    assert [c.document_name for c in ref.citations] == ["Change", "Base"]
    second = store.save(read(BASE, change, typed_quarter_end="2026-03-31"), "synthetic")
    assert second.version == 2 and second.analysis_id != first.analysis_id
    assert store.save(read(BASE, change), "synthetic").analysis_id == first.analysis_id
    assert store.get(first.analysis_id) == first
