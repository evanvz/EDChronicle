"""Spansh fallback for where-to-buy: the client's parsing, and both colonisation windows."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from PyQt6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

from edc.core import spansh_client  # noqa: E402
from edc.core.commodity_categories import CommodityCategoryTable  # noqa: E402
from edc.ui.panels import colonisation_panel as cp  # noqa: E402
from persistence.repository import Repository  # noqa: E402


def _spansh_station(name, market_id, dist, large, supply, commodity="Muon Imager"):
    return {"name": name, "market_id": market_id, "type": "Outpost", "system_name": "Far", "distance": dist,
            "large_pads": large, "medium_pads": 1, "small_pads": 1, "market_updated_at": "2026-12-05T06:00:00Z",
            "market": [{"commodity": "Steel", "supply": 5, "buy_price": 1},
                       {"commodity": commodity, "supply": supply, "buy_price": 5881}]}


def test_find_sellers_reads_the_asked_commodity_and_pad(monkeypatch):
    sent = {}

    def post(url, json, timeout):
        sent.update(json)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"results": [
            _spansh_station("Big", 7, 3.5, 2, 216), _spansh_station("Small", 8, 4.0, 0, 50),
            _spansh_station("Empty", 9, 5.0, 1, 0)]})

    monkeypatch.setattr(spansh_client.requests, "post", post)
    rows = spansh_client.find_sellers("Muon Imager", 1.0, 2.0, 3.0, 150)
    assert sent["reference_coords"] == {"x": 1.0, "y": 2.0, "z": 3.0}
    assert sent["filters"]["distance"]["max"] == "150"
    assert "Drake-Class Carrier" not in sent["filters"]["type"]["value"]
    assert [(r["station_name"], r["pad_size"], r["stock"], r["source"]) for r in rows] == [
        ("Big", "L", 216, "Spansh"), ("Small", "M", 50, "Spansh")]


def test_find_sellers_error_is_empty(monkeypatch):
    def post(*a, **k):
        raise spansh_client.requests.ConnectionError("down")
    monkeypatch.setattr(spansh_client.requests, "post", post)
    assert spansh_client.find_sellers("Steel", 0, 0, 0, 100) == []


def _raven(monkeypatch, tmp_path, local_rows):
    asked = []
    monkeypatch.setattr(Repository, "get_system_coords_for_names", lambda self, names: {"B": (0.0, 0.0, 0.0)})
    monkeypatch.setattr(Repository, "search_market_buy_prices", lambda self, *a: [dict(r) for r in local_rows])
    monkeypatch.setattr(cp, "find_sellers", lambda name, x, y, z, r: asked.append(name) or [
        {"market_id": 1, "distance_ly": 1.0, "pad_size": "L", "source": "Spansh"},
        {"market_id": 2, "distance_ly": 9.0, "pad_size": "L", "source": "Spansh"}])
    w = cp._RavenColonialSourcesWorker(str(tmp_path / "t.db"), ["mutomimager"], "B", names={"mutomimager": "Muon Imager"})
    got = []
    w.finished.connect(got.append)
    w.run()
    return asked, got[0]["mutomimager"]


def test_squad_build_asks_spansh_only_without_a_large_pad_seller(monkeypatch, tmp_path):
    asked, rows = _raven(monkeypatch, tmp_path, [{"market_id": 1, "distance_ly": 5.0, "pad_size": "M"}])
    assert asked == ["Muon Imager"]
    # our own row for market 1 wins; Spansh adds market 2; nearest first
    assert [(r["market_id"], r.get("source")) for r in rows] == [(1, None), (2, "Spansh")]
    asked, rows = _raven(monkeypatch, tmp_path, [{"market_id": 3, "distance_ly": 5.0, "pad_size": "L"}])
    assert asked == [] and [r["market_id"] for r in rows] == [3]


def test_construction_window_lists_spansh_stops_for_what_our_data_lacks(monkeypatch):
    started = []
    monkeypatch.setattr(cp._ColonisationDetailDialog, "_start_spansh_fetch",
                        lambda self, system, names: (self._spansh_asked.update(names), started.append(names)))
    monkeypatch.setattr(cp._ColonisationDetailDialog, "_start_sources_fetch", lambda self: None)
    repo = MagicMock()
    repo.get_colonisation_depots.return_value = []
    panel = cp.ColonisationPanel(repo, commodity_categories=CommodityCategoryTable(Path("settings")))
    depot = {"id": 9, "market_id": 1, "system_address": 2, "system_name": "HIP 109508", "station_name": "Site",
             "progress": 0.5, "complete": 0,
             "resources": [{"name": "Muon Imager", "required": 90, "provided": 0},
                           {"name": "Steel", "required": 100, "provided": 0}]}
    dlg = cp._ColonisationDetailDialog(panel, depot)
    ts = "2026-12-05T06:00:00Z"
    dlg._on_sources({5: {"station_name": "Steel Works", "system_name": "Lave", "pad_size": "L",
                         "distance_ly": 30.0, "buys": {"steel": (1, 9000, ts)}}}, None)
    tree = dlg._sources_tree
    titles = lambda: [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
    assert started == [{"mutomimager": "Muon Imager"}]
    assert titles() == ["Stop 1: Steel Works — Lave", "No seller within 150 ly — checking Spansh…"]
    dlg._on_spansh({"mutomimager": [{"market_id": 7, "station_name": "Ehrlich City", "system_name": "Sol",
                                     "pad_size": "L", "distance_ly": 40.0, "buy_price": 5881, "stock": 216,
                                     "last_updated": ts, "source": "Spansh"}]})
    assert titles() == ["Stop 1: Steel Works — Lave", "Spansh: Ehrlich City — Sol"]
    assert started == [{"mutomimager": "Muon Imager"}]   # asked once
    dlg._on_spansh({"mutomimager": []})
    assert titles()[-1] == "No seller within 150 ly (Spansh checked too)"
    dlg.close()
