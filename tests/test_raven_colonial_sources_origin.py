from persistence.repository import Repository

from edc.ui.panels.colonisation_panel import _RavenColonialSourcesWorker


def _run(monkeypatch, tmp_path, coords):
    calls = []
    monkeypatch.setattr(Repository, "get_system_coords_for_names", lambda self, names: coords)
    monkeypatch.setattr(Repository, "search_market_buy_prices",
                        lambda self, sym, x, y, z, r: calls.append((sym, x, y, z)) or [{"distance_ly": 1.0}])
    w = _RavenColonialSourcesWorker(str(tmp_path / "t.db"), ["steel"], "Build System")
    got = []
    w.finished.connect(got.append)
    w.run()
    return calls, got[0]


def test_sources_are_searched_from_the_build_system(monkeypatch, tmp_path):
    calls, result = _run(monkeypatch, tmp_path, {"Build System": (10.0, 20.0, 30.0)})
    assert calls == [("steel", 10.0, 20.0, 30.0)]
    assert result == {"steel": [{"distance_ly": 1.0}]}


def test_unknown_build_coords_search_nothing(monkeypatch, tmp_path):
    calls, result = _run(monkeypatch, tmp_path, {})
    assert calls == [] and result == {}
