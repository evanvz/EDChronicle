from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QApplication

from persistence.repository import Repository

from edc.ui.panels import colonisation_panel as cp
from edc.ui.panels.colonisation_panel import _RavenColonialSourcesWorker


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_buy_near_selector_picks_build_or_ship(qapp, monkeypatch):
    started = []

    class FakeWorker(cp.QObject):
        finished = cp.pyqtSignal(dict)

        def __init__(self, db_path, commodities, system_name, coords=None, names=None):
            super().__init__()
            self._system_name = system_name
            started.append((system_name, coords))

        def run(self):
            self.finished.emit({})

    monkeypatch.setattr(cp, "_RavenColonialSourcesWorker", FakeWorker)
    panel = SimpleNamespace(_raven_pin_store=None, _ship_pad_table=None, _commodity_categories=None,
                            _repo=SimpleNamespace(db=SimpleNamespace(db_path="x.db")),
                            _last_state=SimpleNamespace(ship=None, system="Ship System",
                                                        system_x=1.0, system_y=2.0, system_z=3.0))
    dlg = cp._RavenColonialDialog(panel)
    dlg._project = {"systemName": "Build System", "commodities": {"steel": 5}}
    dlg._start_sources_fetch()
    dlg._sources_thread.wait()
    qapp.processEvents()
    dlg._near_combo.setCurrentIndex(1)   # My current location
    dlg._sources_thread.wait()
    qapp.processEvents()
    assert started == [("Build System", None), ("Ship System", (1.0, 2.0, 3.0))]
    assert "Ship System" in dlg._status_label.text()   # FakeWorker found no coords
    dlg._refresh_timer.stop()


def _run(monkeypatch, tmp_path, coords, ship_coords=None):
    calls = []
    monkeypatch.setattr(Repository, "get_system_coords_for_names", lambda self, names: coords)
    monkeypatch.setattr(Repository, "search_market_buy_prices",
                        lambda self, sym, x, y, z, r: calls.append((sym, x, y, z)) or [{"distance_ly": 1.0}])
    w = _RavenColonialSourcesWorker(str(tmp_path / "t.db"), ["steel"], "Build System", ship_coords)
    got = []
    w.finished.connect(got.append)
    w.run()
    return calls, got[0]


def test_sources_are_searched_from_the_build_system(monkeypatch, tmp_path):
    calls, result = _run(monkeypatch, tmp_path, {"Build System": (10.0, 20.0, 30.0)})
    assert calls == [("steel", 10.0, 20.0, 30.0)]
    assert result == {"steel": [{"distance_ly": 1.0}]}


def test_given_coords_win_over_the_lookup(monkeypatch, tmp_path):
    calls, _ = _run(monkeypatch, tmp_path, {"Build System": (10.0, 20.0, 30.0)}, ship_coords=(1.0, 2.0, 3.0))
    assert calls == [("steel", 1.0, 2.0, 3.0)]


def test_unknown_build_coords_search_nothing(monkeypatch, tmp_path):
    calls, result = _run(monkeypatch, tmp_path, {})
    assert calls == [] and result == {}
