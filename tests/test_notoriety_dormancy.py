"""Notoriety estimation."""
from edc.core.event_engine import EventEngine
from edc.core.state import GameState


def _engine():
    e = EventEngine.__new__(EventEngine)
    e.state = GameState()
    return e


def _evt(**kw):
    return {"event": "CommitCrime", "timestamp": "2026-08-26T12:00:00Z", **kw}


def test_onfoot_murder_increments_pending_notoriety():
    e = _engine()
    e.process(_evt(CrimeType="onFoot_murder", Faction="F", Bounty=1000))
    assert e.state.notoriety_est_pending_murders == 1


def test_ship_murder_increments_pending_notoriety():
    e = _engine()
    e.process(_evt(CrimeType="murder", Faction="F", Bounty=1000))
    assert e.state.notoriety_est_pending_murders == 1


def test_statistics_resets_pending():
    e = _engine()
    e.process(_evt(CrimeType="onFoot_murder", Faction="F", Bounty=1000))
    e.process({"event": "Statistics", "timestamp": "2026-08-26T12:00:00Z",
               "Crime": {"Notoriety": 0}})
    assert e.state.notoriety == 0
    assert e.state.notoriety_est_pending_murders == 0


def test_nonmurder_crime_no_notoriety_estimate():
    e = _engine()
    e.process(_evt(CrimeType="assault", Faction="F", Bounty=1000))
    assert e.state.notoriety_est_pending_murders == 0


def test_statistics_without_notoriety_clears_old_reading():
    # 4.5.0.2 journal (2026-12-23): Crime has no Notoriety key any more
    e = _engine()
    e.process({"event": "Statistics", "timestamp": "2026-12-06T12:00:00Z", "Crime": {"Notoriety": 2}})
    e.process({"event": "Statistics", "timestamp": "2026-12-23T12:00:00Z", "Crime": {"Fines": 321}})
    assert e.state.notoriety is None
    assert e.state.notoriety_timestamp is None


def test_scanner_newest_statistics_without_notoriety_wins(tmp_path):
    from edc.core.notoriety_scanner import scan_latest_notoriety
    (tmp_path / "Journal.2026-12-06T100000.01.log").write_text(
        '{"timestamp":"2026-12-06T10:00:00Z","event":"Statistics","Crime":{"Notoriety":2}}\n', encoding="utf-8")
    (tmp_path / "Journal.2026-12-23T100000.01.log").write_text(
        '{"timestamp":"2026-12-23T10:00:00Z","event":"Statistics","Crime":{"Fines":321}}\n', encoding="utf-8")
    assert scan_latest_notoriety(tmp_path) == {"notoriety": None, "timestamp": None}
    (tmp_path / "Journal.2026-12-23T100000.01.log").unlink()
    assert scan_latest_notoriety(tmp_path) == {"notoriety": 2, "timestamp": "2026-12-06T10:00:00Z"}
