# EDChronicle — Copyright © 2026 CMDR B0B R0GERS
# Licensed under the GNU General Public License v3.0 or later (GPL-3.0-or-later).
# See the LICENSE file in the project root for full terms.

"""Colonisation tab — tracked construction sites (squadron-wide projects,
personal-visit-only since no EDDN schema exists for this event) and the
nearby-unpopulated-system candidate finder. Split out of squadron_panel.py
once colonisation stopped being a small side feature and started needing
its own room to grow (candidate system details, a future build-resource
planner).
"""
from __future__ import annotations

import logging
from html import escape
from typing import Dict, Optional

from PyQt6.QtCore import Qt, QThread, QObject, QStringListModel, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QComboBox, QCompleter,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame, QDialog, QApplication,
    QTreeWidget, QTreeWidgetItem,
)

from edc.ui.style import (
    CARD_STYLE as _CARD_STYLE, HDR_STYLE as _HDR_STYLE, PRIMARY_BUTTON_STYLE as _BTN_STYLE,
    TABLE_STYLE as _TABLE_STYLE,
    card_style as _card_style, hdr_style as _hdr_style,
    set_table_empty_message as _empty, set_table_rows as _rows,
)
from edc.core.spansh_client import SpanshClient, find_sellers
from edc.core import raven_colonial
from edc.core.colonisation_plan_status import own_systems
from edc.ui.formatting import clean_token, relative_time
from edc.core.trade_routes import commodity_key, plan_supply_stops, docked_supply
from edc.ui.style import bulk_table_fill as _bulk_fill

log = logging.getLogger(__name__)

# Update 3 colony economy override table, verbatim from Frontier's own
# patch notes (cross-checked against the ed-colonisation-planner /
# ed-colonisation-planner-solver community tools' own verbatim citation of
# the same patch notes) -- which economies a port gets from the body it's
# built on/around, stacking. Only strong links (same body, or a facility
# directly linked to that port) actually apply this; a weak link (different
# body, same system) only ever contributes a flat 5% regardless of type.
# Ordered so a more specific match (e.g. "rocky ice") is checked before a
# substring it also contains ("rocky"). Organics/geologicals aren't
# included -- those need an actual FSS/DSS scan signal, not available for
# a not-yet-visited candidate from Spansh's body list alone.
_ECONOMY_BY_BODY_ATTR: list[tuple[str, list[str]]] = [
    ("neutron", ["High Tech", "Tourism"]),
    ("white dwarf", ["High Tech", "Tourism"]),
    ("black hole", ["High Tech", "Tourism"]),
    ("earth-like", ["Agriculture", "High Tech", "Military", "Tourism"]),
    ("water world", ["Agriculture", "Tourism"]),
    ("ammonia world", ["High Tech", "Tourism"]),
    ("gas giant", ["High Tech", "Industrial"]),
    ("metal-rich", ["Extraction"]),
    ("metal content", ["Extraction"]),
    ("rocky ice", ["Industrial", "Refinery"]),
    ("icy", ["Industrial"]),
    ("rocky", ["Refinery"]),
]


# clean_token("$economy_HighTech;") -> "HighTech" (no space) -- Frontier's
# only multi-word economy label, so it's the only one that needs fixing up
# to match _HIGH_VALUE's "High Tech" spelling used for highlighting below.
def _economy_display(token: str) -> str:
    name = clean_token(token)
    return "High Tech" if name == "HighTech" else name


def _predict_economies(planet_class: str, has_rings: bool) -> list[str]:
    """Which Update 3 economy types this body would contribute as a strong
    link, based only on what Spansh's body list already tells us (planet
    class, ring presence) -- pure function, no I/O, so it's independently
    testable without a QWidget."""
    pc = (planet_class or "").lower()
    economies: list[str] = []
    for needle, adds in _ECONOMY_BY_BODY_ATTR:
        if needle in pc:
            for e in adds:
                if e not in economies:
                    economies.append(e)
            break  # first (most specific) match wins -- these are mutually exclusive body classes
    if has_rings and "Extraction" not in economies:
        economies.append("Extraction")
    return economies


def _current_system_summary(state) -> Optional[tuple[str, str, str, str]]:
    """Returns (system_name, occupied_text, occupied_color, economy_text)
    for the "Current System" card, or None if there's no current system yet
    (state.system unset). Pure function, no I/O -- independently testable.

    Occupied/Unoccupied comes from state.population (live journal data, not
    a guess). Economy: real state.system_economy when occupied (we're
    physically there, no need to predict); the same body-attribute
    prediction the candidate dialog uses when unoccupied (an uninhabited
    system has no real economy to report)."""
    system_name = getattr(state, "system", None) if state else None
    if not system_name:
        return None

    population = getattr(state, "population", None)
    if isinstance(population, int) and population > 0:
        occupied_text, occupied_color = "Occupied", "#FF8080"
        economy = _economy_display(getattr(state, "system_economy", "") or "")
        secondary = _economy_display(getattr(state, "system_economy_secondary", "") or "")
        if economy:
            economy_text = economy + (f" / {secondary}" if secondary and secondary != economy else "")
        else:
            economy_text = "—"
    elif population == 0:
        occupied_text, occupied_color = "Unoccupied", "#6BCB77"
        bodies = getattr(state, "bodies", None) or {}
        economies: list[str] = []
        for rec in bodies.values():
            if not isinstance(rec, dict):
                continue
            for e in _predict_economies(rec.get("PlanetClass") or "", False):
                if e not in economies:
                    economies.append(e)
        economy_text = f"Likely: {', '.join(economies)}" if economies else "not enough scanned yet"
    else:
        occupied_text, occupied_color = "—", "#9aa4b0"
        economy_text = "—"

    return system_name, occupied_text, occupied_color, economy_text


def _aggregate_shopping_list(depots: list[dict]) -> list[tuple[str, int, int]]:
    """Sums still-needed amounts (required - provided, floored at 0) for
    every commodity across every incomplete tracked depot. Returns
    [(commodity_name, total_amount, site_count), ...] sorted by amount
    descending. Pure function, no I/O -- independently testable."""
    totals: dict[str, int] = {}
    site_counts: dict[str, int] = {}
    for d in depots:
        if d.get("complete"):
            continue  # nothing left to buy for a finished site
        for r in (d.get("resources") or []):
            if not isinstance(r, dict):
                continue
            name = r.get("name")
            if not name:
                continue
            required = r.get("required") or 0
            provided = r.get("provided") or 0
            remaining = max(0, required - provided)
            if remaining <= 0:
                continue
            totals[name] = totals.get(name, 0) + remaining
            site_counts[name] = site_counts.get(name, 0) + 1

    return sorted(
        ((name, amount, site_counts[name]) for name, amount in totals.items()),
        key=lambda row: row[1],
        reverse=True,
    )


class _SystemDetailWorker(QObject):
    """One-shot background fetch of a candidate system's body list and ring
    list from Spansh -- name-only lookup (no system_address available for
    a not-yet-visited candidate). Rings need id64, which fetch_system_bodies
    doesn't resolve, so a separate id64 lookup chains into
    fetch_system_rings(); if that first lookup fails, rings are just
    skipped (empty list) rather than failing the whole dialog -- the body
    list is the more important half."""
    finished = pyqtSignal(list, str, list, dict, dict)  # bodies, error, rings, mining_signals, system_info

    def __init__(self, system_name: str):
        super().__init__()
        self._system_name = system_name

    def run(self):
        client = SpanshClient()
        bodies, error, system_info = client.fetch_system_bodies(self._system_name)
        rings: list = []
        mining_signals: dict = {}
        id64, id64_error = client.fetch_system_id64(self._system_name)
        if id64 is not None:
            rings, rings_error, mining_signals = client.fetch_system_rings(id64)
            if rings_error:
                log.warning("Spansh ring fetch failed for %s: %s", self._system_name, rings_error)
        elif id64_error:
            log.warning("Spansh id64 lookup failed for %s: %s", self._system_name, id64_error)
        self.finished.emit(bodies, error, rings, mining_signals, system_info)


class _RavenColonialWorker(QObject):
    """One-shot background fetch of a Raven Colonial build project --
    network I/O never runs on the UI thread. Emits the raw project dict (or
    None if not found/failed) plus an error string for the "no project"
    vs "request failed" distinction the dialog needs to word its message
    correctly."""
    finished = pyqtSignal(object, str)  # project dict or None, error

    def __init__(self, build_id: Optional[str] = None,
                 system_address: Optional[int] = None, market_id: Optional[int] = None):
        super().__init__()
        self._build_id = build_id
        self._system_address = system_address
        self._market_id = market_id

    def run(self):
        try:
            if self._build_id:
                project = raven_colonial.get_project(self._build_id)
            else:
                project = raven_colonial.get_project_for_station(self._system_address, self._market_id)
            error = "" if project is not None else "No Raven Colonial build found."
        except Exception as exc:
            project = None
            error = str(exc)
        self.finished.emit(project, error)


_RAVEN_SOURCE_RADIUS_LY = 200
_NO_RAVEN_SOURCE = f"No matching source within {_RAVEN_SOURCE_RADIUS_LY} ly."
_SPANSH_COLOUR = "#C9A0FF"
_SPANSH_TIP = "From Spansh: our own market data has no seller for this in range."


class _RavenColonialSourcesWorker(QObject):
    """One-shot background fetch of nearby buy sources for every
    still-needed commodity on a Raven Colonial build -- runs
    search_market_buy_prices per commodity (local SQLite, not network) so
    the dialog can show "nearest place to buy" without a per-row click.
    Pad-size filtering is applied client-side afterwards (see
    _RavenColonialDialog._render_table) so changing the pad selector
    doesn't need a re-fetch -- all candidate rows within radius are kept,
    not just the best one."""
    finished = pyqtSignal(dict)  # commodity symbol -> list[dict] (rows, distance_ly + pad_size already computed); {} = origin coords unknown

    def __init__(self, db_path, commodities: list, system_name: str, coords: Optional[tuple] = None,
                 radius_ly: float = _RAVEN_SOURCE_RADIUS_LY, names: Optional[dict] = None):
        super().__init__()
        self._db_path = db_path
        self._commodities = commodities
        self._system_name = system_name   # sources are measured from here: the build's system or the ship's
        self._coords = coords             # known (x, y, z) of system_name, else looked up
        self._radius_ly = radius_ly
        self._names = names or {}         # symbol -> in-game name, for the Spansh fallback

    def run(self):
        from persistence.database import Database
        from persistence.repository import Repository

        db = Database(self._db_path)
        results = {}
        try:
            repo = Repository(db)
            here = self._coords or repo.get_system_coords_for_names([self._system_name]).get(self._system_name)
            for symbol in self._commodities if here else []:
                try:
                    rows = repo.search_market_buy_prices(symbol, *here, self._radius_ly)
                except Exception:
                    log.exception("Nearest-source lookup failed for %r", symbol)
                    rows = []
                # Our data has no large-pad seller: Spansh fills the gap, so every pad choice has candidates.
                if self._names.get(symbol) and not any(r.get("pad_size") == "L" for r in rows):
                    ours = {r.get("market_id") for r in rows}
                    rows += [r for r in find_sellers(self._names[symbol], *here, self._radius_ly)
                             if r["market_id"] not in ours]
                rows.sort(key=lambda r: r.get("distance_ly", float("inf")))
                results[symbol] = rows
        finally:
            db.close()
        self.finished.emit(results)


_PAD_RANK = {"S": 1, "M": 2, "L": 3}


class _RavenColonialDialog(QDialog):
    """Non-modal, read-only view of a Raven Colonial squad build project --
    see edc/core/raven_colonial.py for why this only ever reads (never
    pushes our own data to a third-party platform). Opened either
    pre-fetched via a depot's own (system_address, market_id) -- auto-detect,
    since Raven Colonial has no project for most stations -- or with a
    pasted build link/id for viewing someone else's shared build.

    Commodity table mirrors the website's own layout as closely as the
    data allows -- category-grouped (EDCD/FDevIDs commodity.csv's own
    category field, see commodity_categories.py), Need + Assigned columns
    (the latter inverted from the project's own commander->commodities
    map). NOT replicated: the site's delivery-rate chart and "system
    effects" block, neither reachable from any documented Raven Colonial
    endpoint (confirmed via njthomson/SrvSurvey's own client, the only
    reference available) -- not guessing at undocumented API surface.

    Once a build loads, also finds the nearest place to buy each still-
    needed commodity, filtered to stations the selected ship can actually
    land at -- defaults to the commander's currently-flown ship
    (state.ship, via ShipPadSizeTable) with a dropdown to check a
    different ship/pad size. This lookup is EDChronicle's own addition,
    not something the website itself offers."""

    def __init__(self, panel: "ColonisationPanel"):
        super().__init__(None)
        self.setStyleSheet("QDialog { background:#080f18; color:#c8c8c8; }")
        self._panel = panel
        self._thread: Optional[QThread] = None
        self._worker: Optional[_RavenColonialWorker] = None
        self._sources_thread: Optional[QThread] = None
        self._sources_worker: Optional[_RavenColonialSourcesWorker] = None
        self._project: Optional[dict] = None
        self._sources_by_commodity: Dict[str, list] = {}
        self.setWindowTitle("Raven Colonial — Squad Build")
        self.resize(820, 560)

        layout = QVBoxLayout(self)

        paste_row = QHBoxLayout()
        self._paste_edit = QLineEdit()
        self._paste_edit.setPlaceholderText("Paste a ravencolonial.com build link or id…")
        self._paste_edit.setStyleSheet("background:#0a1520; color:#c8c8c8; border:1px solid #1e3a5a;")
        self._paste_edit.returnPressed.connect(self._on_load_clicked)
        load_btn = QPushButton("Load")
        load_btn.setStyleSheet(_BTN_STYLE)
        load_btn.clicked.connect(self._on_load_clicked)
        paste_row.addWidget(self._paste_edit, 1)
        paste_row.addWidget(load_btn)
        layout.addLayout(paste_row)

        site_link = QLabel('<a href="https://ravencolonial.com" style="color:#8CC8FF;">https://ravencolonial.com</a>')
        site_link.setOpenExternalLinks(True)
        site_link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        site_link.setStyleSheet("font-size:11px; background:transparent; border:none;")
        layout.addWidget(site_link)

        pin_row = QHBoxLayout()
        self._pin_label = QLabel("")
        self._pin_label.setStyleSheet("color:#888888; font-size:11px; background:transparent; border:none;")
        pin_row.addWidget(self._pin_label, 1)
        refresh_btn = QPushButton("⟳ Refresh")
        refresh_btn.setStyleSheet(_BTN_STYLE)
        refresh_btn.setToolTip("Re-fetch the currently loaded build's latest progress.")
        refresh_btn.clicked.connect(self._on_refresh_clicked)
        pin_row.addWidget(refresh_btn)
        self._unpin_btn = QPushButton("Unpin")
        self._unpin_btn.setStyleSheet(_BTN_STYLE)
        self._unpin_btn.setToolTip("Stop remembering this build -- it won't reopen automatically next time.")
        self._unpin_btn.setEnabled(False)
        self._unpin_btn.clicked.connect(self._on_unpin_clicked)
        pin_row.addWidget(self._unpin_btn)
        layout.addLayout(pin_row)

        # Auto-refreshes whatever's currently loaded every 2 minutes while
        # this dialog exists, on top of the refresh-on-open (see
        # showEvent) and manual Refresh button -- a squad build's numbers
        # move as often as anyone docks and delivers, not something a
        # one-shot load stays accurate for very long.
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(2 * 60 * 1000)
        self._refresh_timer.timeout.connect(self._on_auto_refresh_tick)

        pad_row = QHBoxLayout()
        pad_label = QLabel("Landing pad:")
        pad_label.setStyleSheet("color:#9aa4b0; background:transparent; border:none;")
        pad_row.addWidget(pad_label)
        self._pad_combo = QComboBox()
        self._pad_combo.addItem("Auto (current ship)", None)
        self._pad_combo.addItem("Small", "S")
        self._pad_combo.addItem("Medium", "M")
        self._pad_combo.addItem("Large", "L")
        self._pad_combo.setStyleSheet("background:#0a1520; color:#c8c8c8; border:1px solid #1e3a5a;")
        self._pad_combo.currentIndexChanged.connect(self._render_table)
        pad_row.addWidget(self._pad_combo)
        self._pad_auto_label = QLabel("")
        self._pad_auto_label.setStyleSheet("color:#888888; font-size:11px; background:transparent; border:none;")
        pad_row.addWidget(self._pad_auto_label)
        near_label = QLabel("Buy near:")
        near_label.setStyleSheet("color:#9aa4b0; background:transparent; border:none;")
        pad_row.addWidget(near_label)
        # My location: e.g. filling a fleet carrier somewhere else before it jumps to the build
        self._near_combo = QComboBox()
        self._near_combo.addItem("Build system", "build")
        self._near_combo.addItem("My current location", "me")
        self._near_combo.setStyleSheet("background:#0a1520; color:#c8c8c8; border:1px solid #1e3a5a;")
        self._near_combo.currentIndexChanged.connect(self._start_sources_fetch)
        pad_row.addWidget(self._near_combo)
        pad_row.addStretch(1)
        layout.addLayout(pad_row)

        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        self._status_label.setStyleSheet("color:#888888; font-size:11px; background:transparent; border:none;")
        layout.addWidget(self._status_label)

        self._header_label = QLabel("")
        self._header_label.setWordWrap(True)
        self._header_label.setStyleSheet("color:#FFB347; font-size:14px; font-weight:bold; background:transparent; border:none;")
        layout.addWidget(self._header_label)

        self._info_label = QLabel("")
        self._info_label.setWordWrap(True)
        self._info_label.setStyleSheet("color:#9aa4b0; font-size:11px; background:transparent; border:none;")
        layout.addWidget(self._info_label)

        self._table = QTableWidget()
        self._table.setColumnCount(8)
        self._table.setHorizontalHeaderLabels(
            ["Commodity", "Need", "Assigned", "Source Station", "Pad", "Source System", "Dist (ly)", "Stock"]
        )
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setStyleSheet(_TABLE_STYLE)
        self._table.setToolTip("Click a Source Station or Source System cell to copy its name to the clipboard.")
        self._table.cellClicked.connect(self._on_table_cell_clicked)
        th = self._table.horizontalHeader()
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self._table, 1)

        note = QLabel(
            "Build progress is read live from Raven Colonial's public API (community platform, "
            "not EDDN). This window never sends anything; your dock and delivery updates go there "
            "only if \"Send build progress and my deliveries to Raven Colonial\" is on in Settings. "
            "Nearest-source lookups "
            f"are this app's own EDDN-derived market data, within {_RAVEN_SOURCE_RADIUS_LY} ly of the system "
            "chosen under Buy near."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color:#9aa4b0; font-size:11px; background:transparent; border:none;")
        layout.addWidget(note)

        self._load_pinned_build()

    def showEvent(self, event) -> None:
        """Refresh-on-open: whatever's already loaded (pinned or not) gets
        a fresh fetch every time this dialog is reopened, on top of the
        interval timer and the manual Refresh button."""
        super().showEvent(event)
        if self._project:
            self._on_refresh_clicked()
        elif not (self._thread and self._thread.isRunning()):
            self._load_pinned_build()

    def _load_pinned_build(self) -> None:
        store = self._panel._raven_pin_store
        build_id = store.load() if store else None
        if not build_id:
            return
        self._status_label.setText("Loading your pinned build…")
        self._start_fetch(_RavenColonialWorker(build_id=build_id))

    def load_for_station(self, system_address: int, market_id: int) -> None:
        self._paste_edit.clear()
        self._status_label.setText("Looking up Raven Colonial build for this station…")
        self._start_fetch(_RavenColonialWorker(system_address=system_address, market_id=market_id))

    def _on_refresh_clicked(self) -> None:
        build_id = (self._project or {}).get("buildId")
        if not build_id:
            self._load_pinned_build()
            return
        self._status_label.setText("Refreshing…")
        self._start_fetch(_RavenColonialWorker(build_id=build_id))

    def _on_auto_refresh_tick(self) -> None:
        build_id = (self._project or {}).get("buildId")
        if build_id:
            self._start_fetch(_RavenColonialWorker(build_id=build_id))

    def _on_unpin_clicked(self) -> None:
        store = self._panel._raven_pin_store
        if store:
            store.clear()
        self._refresh_timer.stop()
        self._project = None
        self._sources_by_commodity = {}
        self._unpin_btn.setEnabled(False)
        self._pin_label.setText("")
        self._header_label.setText("")
        self._info_label.setText("")
        self._status_label.setText("Unpinned.")
        _empty(self._table, "")

    def _on_load_clicked(self) -> None:
        build_id = raven_colonial.parse_build_id(self._paste_edit.text())
        if not build_id:
            self._status_label.setText("Could not find a build id in that text.")
            return
        self._status_label.setText("Loading…")
        self._start_fetch(_RavenColonialWorker(build_id=build_id))

    def _start_fetch(self, worker: "_RavenColonialWorker") -> None:
        if self._thread and self._thread.isRunning():
            return
        self._worker = worker
        if self._thread is not None:
            self._thread.wait()  # old-thread teardown race -- see main_window.py's _start_spansh_enrich docstring
        self._thread = QThread()
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_fetched)
        self._worker.finished.connect(self._thread.quit, Qt.ConnectionType.DirectConnection)
        self._thread.start()

    def _current_ship_pad(self) -> Optional[str]:
        state = self._panel._last_state
        table = self._panel._ship_pad_table
        if table is None or state is None:
            return None
        return table.pad_size_for(getattr(state, "ship", None))

    def _effective_pad_filter(self) -> Optional[str]:
        override = self._pad_combo.currentData()
        if override:
            return override
        return self._current_ship_pad()

    def _on_fetched(self, project, error: str) -> None:
        self._project = project
        self._sources_by_commodity = {}
        if project is None:
            self._status_label.setText(error or "No Raven Colonial build found.")
            self._header_label.setText("")
            self._info_label.setText("")
            _empty(self._table, "")
            return

        self._status_label.setText("")
        build_name = project.get("buildName") or "—"
        system_name = project.get("systemName") or "—"
        build_type = project.get("buildType") or "—"
        complete = "Complete" if project.get("complete") else "In progress"
        self._header_label.setText(f"{build_name} — {system_name} ({build_type}) — {complete}")

        sum_need = project.get("sumNeed")
        max_need = project.get("maxNeed")
        progress_text = "progress unknown"
        if isinstance(sum_need, (int, float)) and isinstance(max_need, (int, float)) and max_need > 0:
            pct = max(0.0, min(100.0, (1 - sum_need / max_need) * 100))
            progress_text = f"{pct:.0f}% delivered"

        architect = project.get("architectName") or "unknown"
        ready_count = len(project.get("ready") or [])
        fc_count = len(project.get("linkedFC") or [])
        commanders = project.get("commanders") or {}
        cmdr_text = f"{len(commanders)} commander{'s' if len(commanders) != 1 else ''}" if commanders else "no commanders listed"

        self._info_label.setText(
            f"Architect: {architect}  •  {progress_text}  •  Ready on Fleet Carriers: {ready_count}  "
            f"•  Linked Fleet Carriers: {fc_count}  •  {cmdr_text}"
        )

        build_id = project.get("buildId")
        store = self._panel._raven_pin_store
        if build_id and store:
            store.save(build_id)
        self._unpin_btn.setEnabled(True)
        from datetime import datetime
        self._pin_label.setText(f"Pinned — auto-refreshes every 2 min. Last refreshed {datetime.now().strftime('%H:%M:%S')}.")
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

        self._render_table()
        self._start_sources_fetch()

    def _remaining_commodities(self) -> Dict[str, float]:
        if not self._project:
            return {}
        commodities = self._project.get("commodities") or {}
        return {sym: qty for sym, qty in commodities.items() if isinstance(qty, (int, float)) and qty > 0}

    def _assigned_commanders(self) -> Dict[str, list]:
        """commodity symbol -> sorted list of commander names assigned to
        deliver it -- inverted from the project's own commander->[commodities]
        map (the shape Raven Colonial's API actually returns)."""
        commanders = (self._project or {}).get("commanders") or {}
        assigned: Dict[str, list] = {}
        for cmdr, symbols in commanders.items():
            if not isinstance(symbols, list):
                continue
            for sym in symbols:
                assigned.setdefault(sym, []).append(cmdr)
        for names in assigned.values():
            names.sort()
        return assigned

    def _start_sources_fetch(self) -> None:
        remaining = self._remaining_commodities()
        coords = None
        if self._near_combo.currentData() == "me":
            state = self._panel._last_state
            system_name = getattr(state, "system", None)
            xyz = (getattr(state, "system_x", None), getattr(state, "system_y", None), getattr(state, "system_z", None))
            coords = None if None in xyz else xyz
        else:
            system_name = (self._project or {}).get("systemName")
        if not remaining or not system_name:
            return
        if self._sources_thread and self._sources_thread.isRunning():
            return   # _on_sources_fetched re-runs this if the choice changed meanwhile
        self._sources_origin = self._near_combo.currentData()
        self._status_label.setText("")
        self._sources_by_commodity = {}
        self._render_table()   # "Looking up…" while the new origin is searched
        cats = self._panel._commodity_categories
        names = {sym: cats.display_name_for(sym) for sym in remaining} if cats else {}
        self._sources_worker = _RavenColonialSourcesWorker(self._panel._repo.db.db_path, list(remaining.keys()),
                                                           system_name, coords, names=names)
        if self._sources_thread is not None:
            self._sources_thread.wait()  # old-thread teardown race -- see main_window.py's _start_spansh_enrich docstring
        self._sources_thread = QThread()
        self._sources_worker.moveToThread(self._sources_thread)
        self._sources_thread.started.connect(self._sources_worker.run)
        self._sources_worker.finished.connect(self._on_sources_fetched)
        self._sources_worker.finished.connect(self._sources_thread.quit, Qt.ConnectionType.DirectConnection)
        self._sources_thread.start()

    def _on_sources_fetched(self, sources: dict) -> None:
        if self._sources_origin != self._near_combo.currentData():
            self._sources_thread.wait()
            self._start_sources_fetch()
            return
        if not sources:
            self._status_label.setText(f"No coordinates known for {self._sources_worker._system_name} yet "
                                       "— can't look up sources near it.")
            sources = {sym: [] for sym in self._remaining_commodities()}
        self._sources_by_commodity = sources
        self._render_table()

    def _best_source_for(self, symbol: str):
        rows = self._sources_by_commodity.get(symbol) or []
        min_pad = self._effective_pad_filter()
        if not min_pad:
            return rows[0] if rows else None
        min_rank = _PAD_RANK[min_pad]
        for r in rows:
            pad = r.get("pad_size")
            if pad in _PAD_RANK and _PAD_RANK[pad] >= min_rank:
                return r
        return None

    def _grouped_rows(self, remaining: Dict[str, float]) -> list:
        """[(category, [(symbol, display_name, qty), ...]), ...], category-
        grouped and alphabetized both ways to match the website's own
        layout -- falls back to "Other" for any symbol not in our
        category reference (a commodity too new for the pinned FDevIDs
        snapshot, omitted rather than silently miscategorized)."""
        cat_table = self._panel._commodity_categories
        by_category: Dict[str, list] = {}
        for symbol, qty in remaining.items():
            category = (cat_table.category_for(symbol) if cat_table else None) or "Other"
            display = (cat_table.display_name_for(symbol) if cat_table else None) or clean_token(symbol)
            by_category.setdefault(category, []).append((symbol, display, qty))
        for entries in by_category.values():
            entries.sort(key=lambda e: e[1])
        return sorted(by_category.items(), key=lambda kv: kv[0])

    def _render_table(self) -> None:
        remaining = self._remaining_commodities()
        grouped = self._grouped_rows(remaining)
        assigned = self._assigned_commanders()

        ship_pad = self._current_ship_pad()
        override = self._pad_combo.currentData()
        if override:
            self._pad_auto_label.setText("")
        elif ship_pad:
            self._pad_auto_label.setText(f"(current ship needs {ship_pad})")
        else:
            self._pad_auto_label.setText("(current ship's pad size unknown — showing all)")

        total_rows = sum(1 + len(entries) for _, entries in grouped)  # +1 per category header row
        self._table.setSortingEnabled(False)
        _rows(self._table, total_rows)

        row = 0
        for category, entries in grouped:
            self._table.setSpan(row, 0, 1, self._table.columnCount())
            header_item = QTableWidgetItem(category.upper())
            header_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            header_item.setBackground(QColor("#12324d"))
            header_item.setForeground(QColor("#8CC8FF"))
            font = header_item.font()
            font.setBold(True)
            header_item.setFont(font)
            self._table.setItem(row, 0, header_item)
            row += 1

            for symbol, display, qty in entries:
                name_item = QTableWidgetItem(display)
                qty_item = QTableWidgetItem(f"{qty:,.0f}")
                qty_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                assigned_item = QTableWidgetItem(", ".join(assigned.get(symbol, [])) or "—")

                best = self._best_source_for(symbol)
                if best is not None:
                    stock = best.get("stock")
                    stock_known = isinstance(stock, (int, float))
                    short = stock_known and stock < qty
                    colour = QColor("#FF6B6B") if short else None

                    station_item = QTableWidgetItem(best.get("station_name") or "—")
                    pad_item = QTableWidgetItem(best.get("pad_size") or "?")
                    pad_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    system_item = QTableWidgetItem(best.get("system_name") or "—")
                    dist_value = best.get("distance_ly")
                    dist_text = f"{dist_value:.1f}" if isinstance(dist_value, (int, float)) else "—"
                    dist_item = QTableWidgetItem(dist_text)
                    dist_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    stock_text = f"{stock:,.0f}" + (" (short)" if short else "") if stock_known else "unknown"
                    stock_item = QTableWidgetItem(stock_text)
                    stock_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if best.get("source") == "Spansh":
                        colour = colour or QColor(_SPANSH_COLOUR)
                        for it in (station_item, system_item):
                            it.setToolTip(_SPANSH_TIP)
                    if colour:
                        for it in (station_item, pad_item, system_item, dist_item, stock_item):
                            it.setForeground(colour)
                else:
                    placeholder = _NO_RAVEN_SOURCE if symbol in self._sources_by_commodity else "Looking up…"
                    station_item = QTableWidgetItem(placeholder)
                    station_item.setForeground(QColor("#888888"))
                    pad_item = QTableWidgetItem("")
                    system_item = QTableWidgetItem("")
                    dist_item = QTableWidgetItem("")
                    stock_item = QTableWidgetItem("")

                self._table.setItem(row, 0, name_item)
                self._table.setItem(row, 1, qty_item)
                self._table.setItem(row, 2, assigned_item)
                self._table.setItem(row, 3, station_item)
                self._table.setItem(row, 4, pad_item)
                self._table.setItem(row, 5, system_item)
                self._table.setItem(row, 6, dist_item)
                self._table.setItem(row, 7, stock_item)
                row += 1
        # Sorting stays off -- category header rows use setSpan(), and
        # user-driven column sort would scramble those spanned rows in
        # among the data rows instead of respecting the grouping.
        if not grouped:
            complete = self._project.get("complete") if self._project else False
            _empty(self._table, "Nothing still needed — build complete." if complete else "No shortfall data.")

    def _on_table_cell_clicked(self, row: int, column: int) -> None:
        if column not in (3, 5):  # Source Station, Source System
            return
        item = self._table.item(row, column)
        if item and item.text() and item.text() not in ("—", _NO_RAVEN_SOURCE, "Looking up…"):
            QApplication.clipboard().setText(item.text())


_SOURCE_RADIUS_LY = 150
_PAD_WORD = {"S": "small", "M": "medium", "L": "large"}


class _DepotSourcesWorker(QObject):
    """Background lookup for one construction site: every market within
    _SOURCE_RADIUS_LY of the construction system (local database, no network)
    and the nearest Trailblazer ship. The Trailblazer query froze the window
    for 2.7 s when it ran on the UI thread (log 2026-11-14 20:59)."""
    finished = pyqtSignal(object, object)  # stations (None if the system has no coordinates), trailblazer

    def __init__(self, db_path, system_name: str):
        super().__init__()
        self._db_path = db_path
        self._system_name = system_name

    def run(self):
        from persistence.database import Database
        from persistence.repository import Repository

        stations, trailblazer = None, None
        try:
            db = Database(self._db_path)
            try:
                repo = Repository(db)
                here = repo.get_system_coords_for_names([self._system_name]).get(self._system_name)
                if here:
                    trailblazer = repo.find_closest_trailblazer(here[0], here[1], here[2])
                    stations = repo.get_market_snapshot_in_radius(here[0], here[1], here[2], _SOURCE_RADIUS_LY)
            finally:
                db.close()
        except Exception:
            log.exception("Source lookup failed for %s", self._system_name)
        self.finished.emit(stations, trailblazer)


class _DepotSpanshWorker(QObject):
    """Spansh fallback for the commodities our own market data has no seller for
    within _SOURCE_RADIUS_LY of the construction system (network, worker thread)."""
    finished = pyqtSignal(dict)  # commodity key -> find_sellers() rows

    def __init__(self, db_path, system_name: str, names: dict):
        super().__init__()
        self._db_path = db_path
        self._system_name = system_name
        self._names = names          # commodity key -> in-game name

    def run(self):
        from persistence.database import Database
        from persistence.repository import Repository

        results = {key: [] for key in self._names}
        try:
            db = Database(self._db_path)
            try:
                here = Repository(db).get_system_coords_for_names([self._system_name]).get(self._system_name)
            finally:
                db.close()
            for key, name in self._names.items() if here else ():
                results[key] = find_sellers(name, *here, _SOURCE_RADIUS_LY)
        except Exception:
            log.exception("Spansh source lookup failed for %s", self._system_name)
        self.finished.emit(results)


class _ColonisationDetailDialog(QDialog):
    """Non-modal detail window for one construction site — full resource
    breakdown, with a per-commodity button to jump to Market tab and search
    for the nearest place to buy whatever's still needed, and a "where to
    buy" list: the fewest stations that cover what is still needed, measured
    from the construction system, for the pad size of the ship being flown."""

    def __init__(self, panel: "ColonisationPanel", depot: dict, dist_text: str = "—"):
        super().__init__(None)
        self.setStyleSheet("QDialog { background:#080f18; color:#c8c8c8; }")
        self._panel = panel
        title = f"{depot.get('station_name')} — {depot.get('system_name')}"
        self.setWindowTitle(f"Colonisation Construction — {title}")
        self.resize(760, 680)
        self._depot = depot
        self._stations: Optional[dict] = None   # None until the background lookup returns
        self._sources_done = False
        self._sources_shown = None               # what the where-to-buy list was last drawn from
        self._spansh: Dict[str, list] = {}       # commodity key -> Spansh sellers, for what our data lacks
        self._spansh_asked: set = set()

        layout = QVBoxLayout(self)
        hdr_row = QHBoxLayout()
        hdr = QLabel(title)
        hdr.setStyleSheet("color:#FFB347; font-size:14px; font-weight:bold; background:transparent; border:none;")
        hdr_row.addWidget(hdr, 1)
        copy_system_btn = QPushButton("Copy System")
        copy_system_btn.setStyleSheet(_BTN_STYLE)
        copy_system_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(depot.get("system_name") or "")
        )
        hdr_row.addWidget(copy_system_btn)
        copy_station_btn = QPushButton("Copy Station")
        copy_station_btn.setStyleSheet(_BTN_STYLE)
        copy_station_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(depot.get("station_name") or "")
        )
        hdr_row.addWidget(copy_station_btn)
        if depot.get("system_address") and depot.get("market_id"):
            raven_btn = QPushButton("Raven Colonial")
            raven_btn.setStyleSheet(_BTN_STYLE)
            raven_btn.setToolTip("Look up this station's squad build on Raven Colonial (read-only).")
            raven_btn.clicked.connect(
                lambda: self._open_raven_for_station(depot["system_address"], depot["market_id"])
            )
            hdr_row.addWidget(raven_btn)
        layout.addLayout(hdr_row)

        self._dist_suffix = f" — {dist_text} ly from your current location" if dist_text and dist_text != "—" else ""
        self._status_label = QLabel()
        self._status_label.setStyleSheet("color:#888888; background:transparent; border:none;")
        layout.addWidget(self._status_label)

        trailblazer_row = QHBoxLayout()
        self._trailblazer_system = ""
        trailblazer_label = self._trailblazer_label = QLabel("Nearest Trailblazer supply ship: looking…")
        trailblazer_label.setWordWrap(True)
        trailblazer_label.setToolTip(
            "Brewer Corporation's colonisation-materials supply ships — best-effort only. "
            "They reportedly relocate occasionally and EDDN coverage of them is patchy, "
            "so this is whatever we happen to have on file, not guaranteed current."
        )
        trailblazer_label.setStyleSheet("color:#4D96FF; background:transparent; border:none;")
        trailblazer_row.addWidget(trailblazer_label, 1)
        copy_trailblazer_btn = self._copy_trailblazer_btn = QPushButton("Copy System")
        copy_trailblazer_btn.setStyleSheet(_BTN_STYLE)
        copy_trailblazer_btn.setEnabled(False)
        copy_trailblazer_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(self._trailblazer_system)
        )
        trailblazer_row.addWidget(copy_trailblazer_btn)
        layout.addLayout(trailblazer_row)

        table = self._table = QTableWidget()
        table.setColumnCount(7)
        table.setHorizontalHeaderLabels(
            ["Commodity", "Required", "Provided", "Still Needed", "In Cargo", "To Buy", ""])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setStyleSheet(
            "QTableWidget { background:#080f18; alternate-background-color:#0a1520;"
            " gridline-color:#1e3a5a; border:1px solid #1e3a5a; }"
            "QHeaderView::section { background:#0d1a2a; color:#888888; border:none;"
            " padding:3px; font-size:12px; font-weight:bold; letter-spacing:1px; }"
        )
        h = table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3, 4, 5, 6):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)

        layout.addWidget(table, 1)

        self._sources_label = QLabel()
        self._sources_label.setStyleSheet("color:#FFB347; font-weight:bold; background:transparent; border:none;")
        layout.addWidget(self._sources_label)
        tree = self._sources_tree = QTreeWidget()
        tree.setHeaderLabels(["Station / Commodity", "Buy (t)", "Stock", "Pad", "Dist (ly)", "Updated"])
        tree.setRootIsDecorated(False)
        tree.setIndentation(0)
        tree.setAlternatingRowColors(True)
        tree.setToolTip("Double-click a station to copy its system name.")
        tree.setStyleSheet(
            "QTreeWidget { background:#080f18; alternate-background-color:#0a1520; border:1px solid #1e3a5a; outline:0; }"
            "QTreeWidget::item { padding:5px 4px; border-right:1px solid #1e3a5a; border-bottom:1px solid #1e3a5a; }"
            "QTreeWidget::item:selected { background:#FF8C00; color:#000000; }"
            "QHeaderView::section { background:#0d1a2a; color:#888888; border:none;"
            " padding:3px; font-size:12px; font-weight:bold; letter-spacing:1px; }"
        )
        th = tree.header()
        th.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        th.setStretchLastSection(False)
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3, 4, 5):
            th.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        tree.itemDoubleClicked.connect(
            lambda item, _col: QApplication.clipboard().setText((item.parent() or item).data(0, Qt.ItemDataRole.UserRole) or "")
        )
        layout.addWidget(tree, 1)

        self.update_depot(depot)
        self._start_sources_fetch()

    def _start_sources_fetch(self) -> None:
        system_name = self._depot.get("system_name")
        if not system_name:
            self._on_sources(None, None)
            return
        worker = _DepotSourcesWorker(self._panel._repo.db.db_path, system_name)
        thread = QThread()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_sources)
        worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)
        # Held by the panel, not this window: the window can be closed and dropped
        # while the lookup is still running, and a QThread must outlive its run.
        jobs = self._panel._depot_source_jobs
        jobs[:] = [j for j in jobs if j[0].isRunning()]
        jobs.append((thread, worker))
        thread.start()

    def _on_sources(self, stations, trailblazer) -> None:
        self._stations, self._sources_done = stations, True
        if trailblazer:
            self._trailblazer_system = trailblazer["system_name"]
            self._trailblazer_label.setText(
                f"Nearest Trailblazer supply ship: {trailblazer['station_name']} "
                f"({trailblazer['system_name']}) — {trailblazer['distance_ly']:.1f} ly"
            )
        else:
            self._trailblazer_label.setText("Nearest Trailblazer supply ship: none known yet.")
        self._copy_trailblazer_btn.setEnabled(bool(self._trailblazer_system))
        self._render_sources()

    def _key(self, name: str) -> str:
        """Market symbol for a resource's in-game name ('Muon Imager' -> 'mutomimager')."""
        cats = self._panel._commodity_categories
        return (cats.symbol_for_name(name) if cats else None) or commodity_key(name)

    def _in_cargo(self) -> Dict[str, int]:
        """Tonnes of each commodity in the ship's hold, by market symbol."""
        held: Dict[str, int] = {}
        for c in getattr(self._panel._last_state, "cargo_inventory", None) or []:
            if isinstance(c, dict) and isinstance(c.get("Count"), int):
                key = commodity_key(c.get("Name") or "")
                held[key] = held.get(key, 0) + c["Count"]
        return held

    def _render_sources(self) -> None:
        tree = self._sources_tree
        held = self._in_cargo()
        outstanding, needs, names = False, {}, {}
        for r in (self._depot.get("resources") or []):
            left = (r.get("required") or 0) - (r.get("provided") or 0)
            name = r.get("name") or ""
            if left > 0 and name:
                outstanding = True
                key = self._key(name)
                if left > held.get(key, 0):     # what is in the hold does not need buying
                    needs[key], names[key] = left - held.get(key, 0), name

        state = self._panel._last_state
        pads = self._panel._ship_pad_table
        min_pad = pads.pad_size_for(getattr(state, "ship", None)) if pads else None
        docked_id = getattr(state, "current_market_id", None) if getattr(state, "station_name", None) else None
        here = docked_supply(needs, getattr(state, "current_market_items", None) or []) if docked_id else []
        # refresh() fires often; redrawing an unchanged list would drop the selected row.
        shown = (needs, min_pad, docked_id, here, self._sources_done, id(self._stations))
        if shown == self._sources_shown:
            return
        self._sources_shown = shown
        tree.clear()
        if not needs:
            self._sources_label.setText("WHERE TO BUY — " + (
                "everything still needed is in the cargo hold" if outstanding else "nothing left to deliver"))
            return
        where = f"WHERE TO BUY — from {self._depot.get('system_name')}, " + (
            f"{_PAD_WORD[min_pad]} pad or bigger (current ship)" if min_pad
            else "any pad (current ship's pad size unknown)")

        def add(title, items, color, system="", pad="", dist="", updated=""):
            top = QTreeWidgetItem([title, "", "", pad, dist, updated])
            top.setData(0, Qt.ItemDataRole.UserRole, system)
            bold = top.font(0)
            bold.setBold(True)
            for c in range(6):
                top.setForeground(c, QColor(color))
                top.setBackground(c, QColor("#0d1a2a"))
                top.setFont(c, bold)
                if c:
                    top.setTextAlignment(c, Qt.AlignmentFlag.AlignCenter)
            for key, qty, stock in items:
                child = QTreeWidgetItem(["      " + names[key], f"{qty:,}", "" if stock is None else f"{stock:,}"])
                child.setForeground(0, QColor("#ffffff"))
                child.setTextAlignment(1, Qt.AlignmentFlag.AlignCenter)
                child.setTextAlignment(2, Qt.AlignmentFlag.AlignCenter)
                if stock is not None and stock < needs[key]:
                    child.setForeground(2, QColor("#FF6B6B"))
                    child.setToolTip(2, f"Stock does not cover the {needs[key]:,} t still needed.")
                top.addChild(child)
            tree.addTopLevelItem(top)
            top.setExpanded(True)

        # Docked: the live market file beats the cached data, and the stops below
        # then cover only what this station cannot supply.
        stations = self._stations
        if here:
            add(f"DOCKED HERE — {state.station_name}: buy now", here, "#6BCB77",
                system=getattr(state, "current_market_system", None) or "")

        if not self._sources_done:
            self._sources_label.setText(where + " — looking…")
            return
        if self._stations is None:
            self._sources_label.setText("WHERE TO BUY — no coordinates known for this system yet")
            return
        self._sources_label.setText(where)
        rest = dict(needs)
        for key, qty, _stock in here:
            rest[key] -= qty
        rest = {k: q for k, q in rest.items() if q > 0}
        stops, unmet = plan_supply_stops(
            rest, {mid: s for mid, s in stations.items() if mid != docked_id}, min_pad)
        for n, s in enumerate(stops, 1):
            wanted = {key for key, _qty, _stock in s["items"]}
            oldest = min((u for name, (_p, _q, u) in s["buys"].items()
                          if commodity_key(name) in wanted and u), default="")
            add(f"Stop {n}: {s['station_name']} — {s['system_name']}", s["items"], "#4D96FF",
                system=s["system_name"], pad=s.get("pad_size") or "?",
                dist=f"{s['distance_ly']:.1f}", updated=relative_time(oldest)[0] if oldest else "")
        system_name = self._depot.get("system_name")
        if unmet and system_name:
            ask = {k: names[k] for k in unmet if k not in self._spansh_asked}
            if ask:
                self._start_spansh_fetch(system_name, ask)
            spansh_stations: Dict = {}
            for key in unmet:
                for r in self._spansh.get(key, []):
                    if r["market_id"] in stations:
                        continue   # our own data already judged this station
                    s = spansh_stations.setdefault(r["market_id"], {**r, "buys": {}})
                    s["buys"][key] = (r["buy_price"], r["stock"], r["last_updated"])
            sp_stops, unmet = plan_supply_stops(unmet, spansh_stations, min_pad, radii=(_SOURCE_RADIUS_LY,))
            for s in sp_stops:
                add(f"Spansh: {s['station_name']} — {s['system_name']}", s["items"], _SPANSH_COLOUR,
                    system=s["system_name"], pad=s.get("pad_size") or "?", dist=f"{s['distance_ly']:.1f}",
                    updated=relative_time(s["last_updated"])[0] if s.get("last_updated") else "")
        if unmet:
            checking = system_name and any(k not in self._spansh for k in unmet)
            title = f"No seller within {_SOURCE_RADIUS_LY} ly" + (
                " — checking Spansh…" if checking else " (Spansh checked too)" if system_name else "")
            add(title, [(k, q, None) for k, q in sorted(unmet.items())], "#FF6B6B")

    def _start_spansh_fetch(self, system_name: str, names: dict) -> None:
        self._spansh_asked |= set(names)
        worker = _DepotSpanshWorker(self._panel._repo.db.db_path, system_name, names)
        thread = QThread()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_spansh)
        worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)
        jobs = self._panel._depot_source_jobs   # held by the panel: see _start_sources_fetch
        jobs[:] = [j for j in jobs if j[0].isRunning()]
        jobs.append((thread, worker))
        thread.start()

    def _on_spansh(self, results: dict) -> None:
        self._spansh = {**self._spansh, **results}
        self._sources_shown = None   # new answers: redraw even if the needs are unchanged
        self._render_sources()

    def update_depot(self, depot: dict) -> None:
        """Re-fills status + resources; the panel calls this on every depot refresh so deliveries show live."""
        self._depot = depot
        self._render_sources()
        progress = depot.get("progress")
        status = "Complete" if depot.get("complete") else (
            f"{progress * 100:.1f}% complete" if isinstance(progress, (int, float)) else "Not yet visited"
        )
        self._status_label.setText(status + self._dist_suffix)
        table = self._table
        table.clearContents()
        held = self._in_cargo()
        # Only what's still outstanding; fully delivered commodities drop off.
        resources = [r for r in (depot.get("resources") or [])
                     if (r.get("required") or 0) > (r.get("provided") or 0)]
        table.setRowCount(len(resources))
        for row, r in enumerate(resources):
            required = r.get("required") or 0
            provided = r.get("provided") or 0
            remaining = required - provided

            name_item = QTableWidgetItem(r.get("name") or "—")
            req_item = QTableWidgetItem(f"{required:,}")
            prov_item = QTableWidgetItem(f"{provided:,}")
            rem_item = QTableWidgetItem(f"{remaining:,}")
            in_cargo = held.get(self._key(r.get("name") or ""), 0)
            to_buy = max(0, remaining - in_cargo)
            cargo_item = QTableWidgetItem(f"{in_cargo:,}")
            buy_item = QTableWidgetItem(f"{to_buy:,}")
            for it in (req_item, prov_item, rem_item, cargo_item, buy_item):
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            rem_item.setForeground(QColor("#FF6B6B"))
            cargo_item.setForeground(QColor("#6BCB77" if in_cargo else "#888888"))
            buy_item.setForeground(QColor("#FF6B6B" if to_buy else "#6BCB77"))
            table.setItem(row, 4, cargo_item)
            table.setItem(row, 5, buy_item)

            table.setItem(row, 0, name_item)
            table.setItem(row, 1, req_item)
            table.setItem(row, 2, prov_item)
            table.setItem(row, 3, rem_item)

            btn = QPushButton("Find Source")
            btn.setStyleSheet(_BTN_STYLE)
            name = r.get("name") or ""
            btn.clicked.connect(lambda _checked=False, n=name: self._panel.buy_search_requested.emit(n))
            table.setCellWidget(row, 6, btn)

    def _open_raven_for_station(self, system_address: int, market_id: int) -> None:
        self._panel._open_raven_dialog()
        self._panel._raven_dialog.load_for_station(system_address, market_id)


class _SystemDetailDialog(QDialog):
    """Non-modal window showing a candidate system's body and ring list from
    Spansh -- planet types, water worlds/ELWs, landable flags, distance,
    ring presence/hotspots -- the things a player normally checks before
    deciding whether a system is worth building in. Fetches in the
    background so opening it never blocks the UI; shown immediately in a
    loading state."""

    def __init__(self, system_name: str, repo=None):
        super().__init__(None)
        self.setStyleSheet("QDialog { background:#080f18; color:#c8c8c8; }")
        self.setWindowTitle(f"System Detail — {system_name}")
        self.resize(760, 460)
        self._system_name = system_name
        self._repo = repo
        self._confirmed_economy_text = ""
        if repo is not None:
            try:
                profile = repo.get_system_profile_by_name(system_name)
            except Exception:
                profile = None
            if profile and profile["economy"]:
                economy = _economy_display(profile["economy"])
                second = _economy_display(profile["second_economy"]) if profile["second_economy"] else ""
                self._confirmed_economy_text = (
                    f"Confirmed economy (EDDN sighting): {economy}" + (f" / {second}" if second else "")
                )

        layout = QVBoxLayout(self)
        hdr_row = QHBoxLayout()
        hdr = QLabel(system_name)
        hdr.setStyleSheet("color:#FFB347; font-size:14px; font-weight:bold; background:transparent; border:none;")
        hdr_row.addWidget(hdr, 1)
        copy_btn = QPushButton("Copy System")
        copy_btn.setStyleSheet(_BTN_STYLE)
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(system_name))
        hdr_row.addWidget(copy_btn)
        layout.addLayout(hdr_row)

        self._status_label = QLabel("Loading from Spansh…")
        self._status_label.setStyleSheet("color:#9aa4b0; background:transparent; border:none;")
        layout.addWidget(self._status_label)

        self._claim_label = QLabel("")
        self._claim_label.setWordWrap(True)
        self._claim_label.setStyleSheet("color:#FF6B6B; font-weight:bold; background:transparent; border:none;")
        self._claim_label.setVisible(False)
        layout.addWidget(self._claim_label)

        self._economy_summary_label = QLabel("")
        self._economy_summary_label.setWordWrap(True)
        self._economy_summary_label.setStyleSheet("color:#7CFC98; font-weight:bold; background:transparent; border:none;")
        layout.addWidget(self._economy_summary_label)

        self._table = QTableWidget()
        self._table.setColumnCount(8)
        self._table.setHorizontalHeaderLabels(
            ["Body", "Type", "Landable", "Dist (ls)", "Mass (Em)", "Gravity (G)", "Temp (K)", "Likely Economy"]
        )
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setStyleSheet(_TABLE_STYLE)
        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        for c in (2, 3, 4, 5, 6):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self._table, 1)

        rings_hdr = QLabel("RINGS")
        rings_hdr.setStyleSheet(_HDR_STYLE)
        layout.addWidget(rings_hdr)
        self._rings_label = QLabel("Loading…")
        self._rings_label.setWordWrap(True)
        self._rings_label.setTextFormat(Qt.TextFormat.RichText)
        self._rings_label.setStyleSheet("background:transparent; border:none;")
        layout.addWidget(self._rings_label)

        caveat = QLabel(
            "Community-sourced via Spansh — reflects whoever last scanned each body/ring, not "
            "necessarily current. Likely Economy is a prediction from Update 3's body-attribute "
            "table (strong link only — same body as your port); doesn't account for organics/"
            "geologicals, which need an actual scan. High-value economies (Agriculture/Tourism/"
            "High Tech/Military) highlighted green, Extraction/Industrial/Refinery-only teal."
        )
        caveat.setWordWrap(True)
        caveat.setStyleSheet("color:#9aa4b0; font-size:11px; background:transparent; border:none;")
        layout.addWidget(caveat)

        self._thread = QThread()
        self._worker = _SystemDetailWorker(system_name)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_loaded)
        self._worker.finished.connect(self._thread.quit, Qt.ConnectionType.DirectConnection)
        self._thread.start()

    def _on_loaded(self, bodies: list, error: str, rings: list, mining_signals: dict, system_info: dict) -> None:
        self._render_rings(rings)
        if system_info.get("is_being_colonised") or system_info.get("is_colonised"):
            state = "already colonised" if system_info.get("is_colonised") else "already being colonised"
            self._claim_label.setText(f"⚠ Spansh reports this system is {state} by someone.")
            self._claim_label.setVisible(True)
        if error:
            self._status_label.setText(f"Lookup failed — {error}")
            return
        if not bodies:
            self._status_label.setText(f"No body data on Spansh yet for {self._system_name}.")
            return
        self._status_label.setText(f"{len(bodies)} bodies known:")

        ringed_bodies = {r.get("parent_body") for r in rings if r.get("parent_body")}

        # High-value economies (Agriculture/Tourism/High Tech/Military come
        # from Earth-like/water/ammonia worlds or stellar remnants) get the
        # same green as the rest of the app's "notable" convention;
        # Extraction/Industrial/Refinery-only bodies (rings, gas giants,
        # metal-rich, icy, rocky) get teal -- matches the resources/mining
        # semantic color already used elsewhere (style.py's CARD_VARIANTS).
        _HIGH_VALUE = {"Agriculture", "Tourism", "High Tech", "Military"}

        self._table.setRowCount(len(bodies))
        system_economies: list[str] = []
        for row, b in enumerate(bodies):
            planet_class = b.get("planet_class") or "—"
            name = b.get("name") or "—"
            is_ringed = name in ringed_bodies
            economies = _predict_economies(planet_class, is_ringed)
            for e in economies:
                if e not in system_economies:
                    system_economies.append(e)

            mining_count = mining_signals.get(name)
            suffix = (" 💍" if is_ringed else "") + (f" ⛏️{mining_count}" if mining_count else "")
            name_item = QTableWidgetItem(name + suffix)
            type_item = QTableWidgetItem(planet_class)
            landable = b.get("landable")
            landable_item = QTableWidgetItem("Yes" if landable else ("No" if landable is not None else "—"))
            dist_item = QTableWidgetItem(f"{b.get('distance_ls', 0):,.0f}")
            mass = b.get("mass_em")
            mass_item = QTableWidgetItem(f"{mass:.2f}" if isinstance(mass, (int, float)) else "—")
            gravity = b.get("surface_gravity")
            gravity_item = QTableWidgetItem(f"{gravity / 9.80665:.2f}" if isinstance(gravity, (int, float)) else "—")
            temp = b.get("surface_temperature")
            temp_item = QTableWidgetItem(f"{temp:.0f}" if isinstance(temp, (int, float)) else "—")
            economy_item = QTableWidgetItem(", ".join(economies) if economies else "—")

            for it in (landable_item, dist_item, mass_item, gravity_item, temp_item):
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            color = None
            if any(e in _HIGH_VALUE for e in economies):
                color = "#6BCB77"
            elif economies:
                color = "#6BE6D9"
            if color:
                all_items = (name_item, type_item, landable_item, dist_item, mass_item, gravity_item, temp_item, economy_item)
                for it in all_items:
                    it.setForeground(QColor(color))

            self._table.setItem(row, 0, name_item)
            self._table.setItem(row, 1, type_item)
            self._table.setItem(row, 2, landable_item)
            self._table.setItem(row, 3, dist_item)
            self._table.setItem(row, 4, mass_item)
            self._table.setItem(row, 5, gravity_item)
            self._table.setItem(row, 6, temp_item)
            self._table.setItem(row, 7, economy_item)

        self._economy_summary_label.setText(
            self._confirmed_economy_text if self._confirmed_economy_text
            else f"Likely economy here: {', '.join(system_economies)}" if system_economies
            else "No strong economy signal from known bodies (no ELW/water/ammonia/gas giant/rings/etc. yet)."
        )

    def _render_rings(self, rings: list) -> None:
        if not rings:
            self._rings_label.setText("No rings known on Spansh for this system.")
            return
        # Ring/signal names are Spansh community data, not trusted input --
        # escape before interpolating into RichText (security review finding).
        lines = []
        for r in rings:
            signals = r.get("signals") or []
            sig_txt = ", ".join(
                f"{escape(str(s.get('name')))} x{s.get('count')}" for s in signals if s.get("name")
            )
            ring_name = escape(str(r.get("ring_name") or "—"))
            ring_type = escape(str(r.get("ring_type") or "—"))
            parent_body = escape(str(r.get("parent_body") or "—"))
            reserve_level = escape(str(r.get("reserve_level") or ""))
            line = f"<b>{ring_name}</b> ({ring_type}) — {parent_body}"
            if reserve_level:
                line += f" — {reserve_level} reserves"
            if sig_txt:
                line += f" — hotspots: {sig_txt}"
            lines.append(line)
        self._rings_label.setText("<br>".join(lines))


class ColonisationPanel(QWidget):
    buy_search_requested = pyqtSignal(str)
    eligibility_check_requested = pyqtSignal(str)  # system name to check

    def __init__(self, repo, ship_pad_table=None, commodity_categories=None, raven_pin_store=None, parent=None):
        super().__init__(parent)
        self._repo = repo
        self._ship_pad_table = ship_pad_table
        self._commodity_categories = commodity_categories
        self._raven_pin_store = raven_pin_store
        self._depots: list = []
        self._depot_dialogs: dict = {}
        self._depot_source_jobs: list = []   # (QThread, worker) of open construction windows' lookups
        self._last_state = None
        self._colonisation_candidates: list = []
        self._colonisation_candidates_system: Optional[str] = None
        self._detail_dialogs: dict = {}
        self._raven_dialog: Optional["_RavenColonialDialog"] = None
        self._finder_dialog = None
        self._design_dialog = None
        self._eddatahub_url = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 8)
        root.setSpacing(6)

        # ── Current system — one-line at-a-glance ────────────────────────────
        # Purple accent (see edc/ui/style.py's CARD_VARIANTS) to stand out from
        # the neutral-blue cards below -- this is "where you are", not a
        # candidate/tracked-site row. Occupied/economy come straight from live
        # journal state (state.population/system_economy), no lookup needed.
        current_card = QFrame()
        current_card.setStyleSheet(_card_style("purple"))
        current_l = QVBoxLayout(current_card)
        current_l.setContentsMargins(8, 5, 8, 5)
        self._current_system_label = QLabel("Waiting for current system…")
        self._current_system_label.setTextFormat(Qt.TextFormat.RichText)
        self._current_system_label.setStyleSheet("background:transparent; border:none; font-size:12px;")
        current_l.addWidget(self._current_system_label)
        root.addWidget(current_card)

        # ── Colonisation construction — tracked sites ───────────────────────
        # Only ever populated from our own personal visits (no EDDN schema
        # exists for this event) — manually adding a site here lets you keep
        # a checklist of squadron construction projects before you've been.
        colon_card = QFrame()
        colon_card.setStyleSheet(_CARD_STYLE)
        self._colon_card = colon_card
        colon_l = QVBoxLayout(colon_card)
        colon_l.setContentsMargins(8, 6, 8, 6)
        colon_l.setSpacing(4)

        colon_hdr = QLabel("COLONISATION CONSTRUCTION — TRACKED SITES")
        colon_hdr.setStyleSheet(_HDR_STYLE)
        self._colon_hdr = colon_hdr
        colon_l.addWidget(colon_hdr)

        colon_note = QLabel(
            "Docking at a site tracks it automatically, real name and progress included — no "
            "need to add it yourself. Adding one below is only for a checklist before you've "
            "visited; it must match the real station name EXACTLY (pick from Known Sites below, "
            "once you've docked there at least once) or your dock won't be recognised as the "
            "same site and a second, correctly-named row will appear instead."
        )
        colon_note.setWordWrap(True)
        colon_note.setStyleSheet("color:#9aa4b0; font-size:11px; background:transparent; border:none;")
        colon_l.addWidget(colon_note)

        known_sites_row = QHBoxLayout()
        self._known_sites_combo = QComboBox()
        self._known_sites_combo.setStyleSheet("background:#0a1520; color:#c8c8c8; border:1px solid #1e3a5a;")
        self._known_sites_combo.setToolTip(
            "Stations you've personally docked at whose name marks them as a construction site -- "
            "picking one fills in the fields below exactly, avoiding a typo that would stop the app "
            "matching it to the real site once you dock (see the note above)."
        )
        self._known_sites_combo.activated.connect(self._on_known_site_selected)
        known_sites_refresh_btn = QPushButton("⟳")
        known_sites_refresh_btn.setToolTip("Refresh this list from your dock history.")
        known_sites_refresh_btn.setStyleSheet(_BTN_STYLE)
        known_sites_refresh_btn.setFixedWidth(28)
        known_sites_refresh_btn.clicked.connect(self._refresh_known_sites_combo)
        known_sites_row.addWidget(self._known_sites_combo, 1)
        known_sites_row.addWidget(known_sites_refresh_btn)
        colon_l.addLayout(known_sites_row)

        add_row = QHBoxLayout()
        self._depot_system_edit = QLineEdit()
        self._depot_system_edit.setPlaceholderText("System name")
        self._depot_system_edit.setStyleSheet("background:#0a1520; color:#c8c8c8; border:1px solid #1e3a5a;")
        self._depot_system_edit.textChanged.connect(self._on_depot_system_text_changed)
        self._depot_station_edit = QLineEdit()
        self._depot_station_edit.setPlaceholderText("Station/site name")
        self._depot_station_edit.setStyleSheet("background:#0a1520; color:#c8c8c8; border:1px solid #1e3a5a;")
        self._depot_station_completer = QCompleter([])
        self._depot_station_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._depot_station_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._depot_station_completer.popup().setStyleSheet(
            "QAbstractItemView { background:#0a1520; color:#c8c8c8; border:1px solid #1e3a5a;"
            " selection-background-color:#1a3a5a; selection-color:#FFB347; }"
        )
        self._depot_station_edit.setCompleter(self._depot_station_completer)
        add_btn = QPushButton("Add")
        add_btn.setStyleSheet(_BTN_STYLE)
        add_btn.clicked.connect(self._on_add_depot_clicked)
        add_row.addWidget(self._depot_system_edit, 1)
        add_row.addWidget(self._depot_station_edit, 1)
        add_row.addWidget(add_btn)
        raven_btn = QPushButton("Raven Colonial…")
        raven_btn.setStyleSheet(_BTN_STYLE)
        raven_btn.setToolTip(
            "View a squad's shared Raven Colonial build (community platform, read-only) -- "
            "paste a ravencolonial.com build link or id."
        )
        raven_btn.clicked.connect(self._open_raven_dialog)
        add_row.addWidget(raven_btn)
        self._find_btn = QPushButton("Find Systems…")
        self._find_btn.setStyleSheet(_BTN_STYLE)
        self._find_btn.clicked.connect(self._open_finder_dialog)
        add_row.addWidget(self._find_btn)
        self._my_system_btn = QPushButton("Design My System…")
        self._my_system_btn.setStyleSheet(_BTN_STYLE)
        self._my_system_btn.clicked.connect(self._open_my_system_design)
        add_row.addWidget(self._my_system_btn)
        self.eddatahub_url = ""
        colon_l.addLayout(add_row)

        self._depot_table = QTableWidget()
        self._depot_table.setColumnCount(7)
        self._depot_table.setHorizontalHeaderLabels(["System", "Station", "Dist (ly)", "Progress", "Status", "", ""])
        self._depot_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._depot_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._depot_table.verticalHeader().setVisible(False)
        self._depot_table.verticalHeader().setDefaultSectionSize(20)
        self._depot_table.setAlternatingRowColors(True)
        self._depot_table.setStyleSheet(_TABLE_STYLE)
        dh = self._depot_table.horizontalHeader()
        dh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        dh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c in (2, 3, 4, 5, 6):
            dh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self._depot_table.cellClicked.connect(self._on_depot_cell_clicked)
        self._depot_table.setMaximumHeight(160)
        colon_l.addWidget(self._depot_table)

        root.addWidget(colon_card)

        # ── Combined resource shopping list — all tracked sites at once ─────
        shop_card = QFrame()
        shop_card.setStyleSheet(_CARD_STYLE)
        shop_l = QVBoxLayout(shop_card)
        shop_l.setContentsMargins(8, 6, 8, 6)
        shop_l.setSpacing(4)

        shop_hdr = QLabel("COMBINED RESOURCE SHOPPING LIST — ALL TRACKED SITES")
        shop_hdr.setStyleSheet(_HDR_STYLE)
        shop_l.addWidget(shop_hdr)

        shop_note = QLabel(
            "Still-needed amounts summed across every tracked site above — one list instead of "
            "checking each site's own breakdown separately."
        )
        shop_note.setWordWrap(True)
        shop_note.setStyleSheet("color:#9aa4b0; font-size:11px; background:transparent; border:none;")
        shop_l.addWidget(shop_note)

        self._shopping_table = QTableWidget()
        self._shopping_table.setColumnCount(4)
        self._shopping_table.setHorizontalHeaderLabels(["Commodity", "Still Needed", "Sites", ""])
        self._shopping_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._shopping_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._shopping_table.verticalHeader().setVisible(False)
        self._shopping_table.verticalHeader().setDefaultSectionSize(20)
        self._shopping_table.setAlternatingRowColors(True)
        self._shopping_table.setStyleSheet(_TABLE_STYLE)
        sh = self._shopping_table.horizontalHeader()
        sh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3):
            sh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self._shopping_table.setMaximumHeight(160)
        shop_l.addWidget(self._shopping_table)

        root.addWidget(shop_card)

        # ── Colonisation candidates — nearby unpopulated systems ────────────
        cand_card = QFrame()
        cand_card.setStyleSheet(_CARD_STYLE)
        cand_l = QVBoxLayout(cand_card)
        cand_l.setContentsMargins(8, 6, 8, 6)
        cand_l.setSpacing(4)

        cand_hdr = QLabel("COLONISATION CANDIDATES — NEAR CURRENT SYSTEM")
        cand_hdr.setStyleSheet(_HDR_STYLE)
        cand_l.addWidget(cand_hdr)

        self._candidates_status_label = QLabel("Waiting for current system…")
        self._candidates_status_label.setWordWrap(True)
        self._candidates_status_label.setStyleSheet("color:#9aa4b0; font-size:11px; background:transparent; border:none;")
        cand_l.addWidget(self._candidates_status_label)

        self._candidates_table = QTableWidget()
        self._candidates_table.setColumnCount(4)
        self._candidates_table.setHorizontalHeaderLabels(["System", "Dist (ly)", "Via", ""])
        self._candidates_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._candidates_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self._candidates_table.verticalHeader().setVisible(False)
        self._candidates_table.setAlternatingRowColors(True)
        self._candidates_table.setStyleSheet(
            "QTableWidget { background:#080f18; alternate-background-color:#0a1520;"
            " gridline-color:#1e3a5a; border:1px solid #1e3a5a; }"
            "QHeaderView::section { background:#0d1a2a; color:#888888; border:none;"
            " padding:3px; font-size:12px; font-weight:bold; letter-spacing:1px; }"
        )
        cch = self._candidates_table.horizontalHeader()
        cch.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        cch.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        cch.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._candidates_table.setMinimumHeight(160)
        self._candidates_table.setToolTip("Click the System cell to copy its name to the clipboard.")
        self._candidates_table.cellClicked.connect(self._on_candidates_cell_clicked)
        cand_l.addWidget(self._candidates_table, 1)

        check_hdr = QLabel("CHECK ANY SYSTEM — NOT LIMITED TO YOUR CURRENT LOCATION")
        check_hdr.setStyleSheet("color:#9aa4b0; font-size:10px; font-weight:bold; letter-spacing:1px; background:transparent; border:none;")
        cand_l.addWidget(check_hdr)

        check_row = QHBoxLayout()
        self._check_system_edit = QLineEdit()
        self._check_system_edit.setPlaceholderText("System name — anywhere in the galaxy")
        self._check_system_edit.setStyleSheet("background:#0a1520; color:#c8c8c8; border:1px solid #1e3a5a;")
        check_btn = QPushButton("Check")
        check_btn.setStyleSheet(_BTN_STYLE)
        check_btn.clicked.connect(self._on_check_clicked)
        check_row.addWidget(self._check_system_edit, 1)
        check_row.addWidget(check_btn)
        cand_l.addLayout(check_row)

        self._check_result_label = QLabel("")
        self._check_result_label.setWordWrap(True)
        self._check_result_label.setStyleSheet("background:transparent; border:none;")
        cand_l.addWidget(self._check_result_label)

        cand_caveat = QLabel(
            "Advisory only — based on EDSM's crowdsourced population data, which can lag "
            "real-time changes. Confirms what's in range, not that you're currently at a "
            "valid Colonisation Contact."
        )
        cand_caveat.setWordWrap(True)
        cand_caveat.setStyleSheet("color:#9aa4b0; font-size:11px; background:transparent; border:none;")
        cand_l.addWidget(cand_caveat)

        root.addWidget(cand_card, 1)

        self._refresh_known_sites_combo()

    def refresh(self, state) -> None:
        system_name = getattr(state, "system", None)
        system_changed = system_name != getattr(self._last_state, "system", None)
        self._last_state = state
        self._refresh_current_system(state)
        self._refresh_depots(state)
        if system_changed:
            # One indexed query, only on a system change -- refresh() itself can fire often.
            self._rebuild_known_sites_combo_for_system(system_name)

    def _refresh_current_system(self, state) -> None:
        summary = _current_system_summary(state)
        if summary is None:
            self._current_system_label.setText("Waiting for current system…")
            return
        system_name, occupied_text, occupied_color, economy_text = summary
        self._current_system_label.setText(
            f'<b>CURRENT SYSTEM:</b> {escape(system_name)} &nbsp;—&nbsp; '
            f'<span style="color:{occupied_color};font-weight:bold;">{escape(occupied_text)}</span> '
            f'&nbsp;—&nbsp; {escape(economy_text)}'
        )

    # ── Colonisation construction tracking ──────────────────────────────

    def _refresh_depots(self, state=None) -> None:
        try:
            self._depots = self._repo.get_colonisation_depots()
        except Exception:
            log.exception("Failed to load colonisation depots")
            self._depots = []
        self._update_my_system_btn()
        for d in self._depots:
            dlg = self._depot_dialogs.get(d.get("id"))
            if dlg is not None and dlg.isVisible():
                dlg.update_depot(d)

        ref_x = getattr(state, "system_x", None) if state else None
        ref_y = getattr(state, "system_y", None) if state else None
        ref_z = getattr(state, "system_z", None) if state else None
        ref = (ref_x, ref_y, ref_z) if all(isinstance(v, (int, float)) for v in (ref_x, ref_y, ref_z)) else None
        coords = {}
        if ref and self._depots:
            try:
                coords = self._repo.get_system_coords_for_names(
                    [d.get("system_name") for d in self._depots if d.get("system_name")]
                )
            except Exception:
                log.exception("Failed to load system coords for colonisation depots")

        self._depot_table.setRowCount(len(self._depots))
        any_in_progress = False
        any_complete = False
        for row, d in enumerate(self._depots):
            progress = d.get("progress")
            if d.get("complete"):
                status_text, status_color = "Complete", "#6BCB77"
                any_complete = True
            elif isinstance(progress, (int, float)):
                status_text, status_color = "In Progress", "#FFD93D"
                any_in_progress = True
            else:
                status_text, status_color = "Not yet visited", "#888888"
            progress_text = f"{progress * 100:.1f}%" if isinstance(progress, (int, float)) else "—"

            dist_text = "—"
            if ref:
                c = coords.get(d.get("system_name"))
                if c:
                    dist = ((c[0] - ref[0]) ** 2 + (c[1] - ref[1]) ** 2 + (c[2] - ref[2]) ** 2) ** 0.5
                    dist_text = f"{dist:.1f}"

            sys_item = QTableWidgetItem(d.get("system_name") or "—")
            station_item = QTableWidgetItem(d.get("station_name") or "—")
            dist_item = QTableWidgetItem(dist_text)
            progress_item = QTableWidgetItem(progress_text)
            status_item = QTableWidgetItem(status_text)
            status_item.setForeground(QColor(status_color))
            remove_item = QTableWidgetItem("✕ Remove")
            remove_item.setForeground(QColor("#d06060"))
            materials_item = QTableWidgetItem("▤ Materials")
            materials_item.setForeground(QColor("#FFB347"))
            materials_item.setToolTip("Open the construction window: what is still needed and where to buy it.")
            for it in (dist_item, progress_item, status_item, materials_item, remove_item):
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self._depot_table.setItem(row, 0, sys_item)
            self._depot_table.setItem(row, 1, station_item)
            self._depot_table.setItem(row, 2, dist_item)
            self._depot_table.setItem(row, 3, progress_item)
            self._depot_table.setItem(row, 4, status_item)
            self._depot_table.setItem(row, 5, materials_item)
            self._depot_table.setItem(row, 6, remove_item)

        row_h = self._depot_table.verticalHeader().defaultSectionSize()
        content_h = self._depot_table.horizontalHeader().height() + len(self._depots) * row_h + 4
        self._depot_table.setMaximumHeight(min(content_h, 160) if self._depots else 60)

        # Card reads as "in progress" (yellow) while any site is actively
        # under construction, "done" (green) once everything tracked is
        # complete and nothing is still building, and stays the neutral
        # default when there's nothing tracked yet or every site is
        # untouched — no status to call out either way.
        if any_in_progress:
            variant = "yellow"
        elif any_complete and self._depots:
            variant = "green"
        else:
            variant = "blue"
        self._colon_card.setStyleSheet(_card_style(variant))
        self._colon_hdr.setStyleSheet(_hdr_style(variant))

        self._refresh_shopping_list()

    def _refresh_shopping_list(self) -> None:
        """Sums still-needed amounts for every commodity across every
        tracked depot (not just the current one) -- one list instead of
        opening each site's own detail dialog separately."""
        rows = _aggregate_shopping_list(self._depots)
        self._shopping_table.setRowCount(len(rows))
        for row, (name, amount, site_count) in enumerate(rows):
            name_item = QTableWidgetItem(name)
            amount_item = QTableWidgetItem(f"{amount:,}")
            amount_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            sites_item = QTableWidgetItem(str(site_count))
            sites_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._shopping_table.setItem(row, 0, name_item)
            self._shopping_table.setItem(row, 1, amount_item)
            self._shopping_table.setItem(row, 2, sites_item)

            btn = QPushButton("Find Source")
            btn.setStyleSheet(_BTN_STYLE)
            btn.clicked.connect(lambda _checked=False, n=name: self.buy_search_requested.emit(n))
            self._shopping_table.setCellWidget(row, 3, btn)

        row_h = self._shopping_table.verticalHeader().defaultSectionSize()
        content_h = self._shopping_table.horizontalHeader().height() + len(rows) * row_h + 4
        self._shopping_table.setMaximumHeight(min(content_h, 160) if rows else 60)

    def _on_add_depot_clicked(self) -> None:
        system_name = self._depot_system_edit.text().strip()
        station_name = self._depot_station_edit.text().strip()
        if not system_name or not station_name:
            return
        try:
            self._repo.add_colonisation_depot_manual(system_name, station_name)
        except Exception:
            log.exception("Failed to add colonisation depot")
            return
        self._depot_system_edit.clear()
        self._depot_station_edit.clear()
        self._refresh_depots(self._last_state)

    def _refresh_known_sites_combo(self) -> None:
        """The ⟳ button's job, and once at construction (no system yet: no DB hit)."""
        self._rebuild_known_sites_combo_for_system(getattr(self._last_state, "system", None))

    def _sites_in(self, system_name: str) -> list:
        try:
            return self._repo.get_known_construction_sites(system_name)
        except Exception:
            log.exception("Failed to load known construction sites")
            return []

    def _rebuild_known_sites_combo_for_system(self, system_name) -> None:
        """Only the current system's sites -- a squad tracking sites across many
        systems doesn't need every one of them cluttering this combo when
        only the current system's sites are ever relevant to "add a site
        here". One indexed query."""
        system_key = (system_name or "").strip()
        matches = self._sites_in(system_key) if system_key else []

        self._known_sites_combo.blockSignals(True)
        self._known_sites_combo.clear()
        label = f"Known sites in {system_name} ({len(matches)})…" if system_key else "Known sites — waiting for current system…"
        self._known_sites_combo.addItem(label, None)
        for site in matches:
            self._known_sites_combo.addItem(site["station_name"], site)
        self._known_sites_combo.setCurrentIndex(0)
        self._known_sites_combo.blockSignals(False)

    def _on_known_site_selected(self, index: int) -> None:
        site = self._known_sites_combo.itemData(index)
        if not site:
            return
        self._depot_system_edit.setText(site["system_name"])
        self._depot_station_edit.setText(site["station_name"])

    def _on_depot_system_text_changed(self, text: str) -> None:
        """Manual-add flow: once the typed system name exactly matches a
        system we have known sites for, offer their station names in the
        station field's own completer -- a system can have more than one
        construction site (multiple ports being built at once), so this
        narrows the picker instead of leaving it to a full free-text
        guess."""
        system_key = text.strip()  # exact name: the index lookup is case-sensitive
        if not system_key:
            self._depot_station_completer.setModel(None)
            return
        names = sorted({s["station_name"] for s in self._sites_in(system_key)})
        self._depot_station_completer.setModel(QStringListModel(names))

    def _on_depot_cell_clicked(self, row: int, column: int) -> None:
        if row < 0 or row >= len(self._depots):
            return
        depot = self._depots[row]
        if column == 6:  # Remove
            try:
                self._repo.remove_colonisation_depot(depot["id"])
            except Exception:
                log.exception("Failed to remove colonisation depot")
                return
            self._depot_dialogs.pop(depot["id"], None)
            self._refresh_depots(self._last_state)
            return

        depot_id = depot["id"]
        dlg = self._depot_dialogs.get(depot_id)
        if dlg is None or not dlg.isVisible():
            dist_text = self._depot_table.item(row, 2).text() if self._depot_table.item(row, 2) else "—"
            dlg = _ColonisationDetailDialog(self, depot, dist_text)
            self._depot_dialogs[depot_id] = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    @property
    def eddatahub_url(self) -> str:
        return self._eddatahub_url

    @eddatahub_url.setter
    def eddatahub_url(self, url: str) -> None:
        self._eddatahub_url = url or ""
        self._find_btn.setEnabled(bool(self._eddatahub_url))
        self._find_btn.setToolTip(
            "Find claimable systems ranked by port types and economies (EDDataHub)." if self._eddatahub_url
            else "Needs EDDataHub (Settings → EDDataHub URL)"
        )
        self._update_my_system_btn()

    def _my_system(self):
        """The current system if it's one of yours (has a construction site), else your first one; the Design
        window switches between them."""
        own = own_systems([*self._depots, *self._repo.get_colonisation_plan_systems()])
        cur = getattr(self._last_state, "system_address", None)
        return (cur, own[cur]) if cur in own else next(iter(own.items()), None)

    def _update_my_system_btn(self) -> None:
        ok = bool(self._eddatahub_url) and self._my_system() is not None
        self._my_system_btn.setEnabled(ok)
        self._my_system_btn.setToolTip(
            "Plan the build for your colonisation systems (EDDataHub)." if ok
            else "Needs EDDataHub (Settings → EDDataHub URL)" if not self._eddatahub_url
            else "No colonisation system yet: dock at your claim's construction site first"
        )

    def _open_my_system_design(self) -> None:
        target = self._my_system()
        if not self._eddatahub_url or target is None:
            return
        from edc.ui.panels import colonisation_design_dialog as design_mod
        if self._design_dialog is None:
            self._design_dialog = design_mod.ColonisationDesignDialog(self, self._eddatahub_url, *target, repo=self._repo)
        else:
            self._design_dialog.hub_url = self._eddatahub_url
            self._design_dialog.load(*target)
        self._design_dialog.show()
        self._design_dialog.raise_()
        self._design_dialog.activateWindow()

    def _open_finder_dialog(self) -> None:
        if not self._eddatahub_url:
            return
        from edc.ui.panels.colonisation_finder_dialog import ColonisationFinderDialog
        if self._finder_dialog is None:
            self._finder_dialog = ColonisationFinderDialog(self, self._eddatahub_url)
        self._finder_dialog.hub_url = self._eddatahub_url
        self._finder_dialog.show()
        self._finder_dialog.raise_()
        self._finder_dialog.activateWindow()

    def stop_finder_dialog(self) -> None:
        if self._finder_dialog is not None:
            self._finder_dialog.stop()
        if self._design_dialog is not None:
            self._design_dialog.stop()

    def _open_raven_dialog(self) -> None:
        if self._raven_dialog is None:
            self._raven_dialog = _RavenColonialDialog(self)
        self._raven_dialog.show()
        self._raven_dialog.raise_()
        self._raven_dialog.activateWindow()

    # ── Colonisation candidates ─────────────────────────────────────────

    def set_colonisation_candidates(self, system_name: str, result: dict) -> None:
        candidates = result.get("candidates") or []
        center_populated = result.get("center_populated")
        lookup_failed = bool(result.get("lookup_failed"))

        self._colonisation_candidates = candidates
        self._colonisation_candidates_system = system_name

        self._candidates_table.setRowCount(len(candidates))
        with _bulk_fill(self._candidates_table):
            for row, c in enumerate(candidates):
                name_item = QTableWidgetItem(c.get("name") or "—")
                dist_item = QTableWidgetItem(f"{c.get('distance_ly', 0):.1f}")
                dist_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                via = c.get("via")
                via_item = QTableWidgetItem(f"colony: {via}" if via else "current system")
                self._candidates_table.setItem(row, 0, name_item)
                self._candidates_table.setItem(row, 1, dist_item)
                self._candidates_table.setItem(row, 2, via_item)

                name = c.get("name") or ""
                info_btn = QPushButton("Details")
                info_btn.setStyleSheet(_BTN_STYLE)
                info_btn.clicked.connect(lambda _checked=False, n=name: self._show_system_detail(n))
                self._candidates_table.setCellWidget(row, 3, info_btn)

        if lookup_failed:
            self._candidates_status_label.setText("Lookup failed — EDSM and Spansh unreachable.")
        elif center_populated is None and not candidates:
            self._candidates_status_label.setText(f"{system_name} not found in EDSM.")
        elif not candidates:
            self._candidates_status_label.setText(
                f"No unpopulated systems found within 15 ly of {system_name}."
            )
        elif center_populated is False:
            self._candidates_status_label.setText(
                f"Your current system ({system_name}) is unpopulated — these systems are nearby "
                "but not verified eligible. Use Check below to confirm a specific one."
            )
        else:
            self._candidates_status_label.setText(f"Near {system_name}:")

    def _show_system_detail(self, system_name: str) -> None:
        if not system_name:
            return
        dlg = self._detail_dialogs.get(system_name)
        if dlg is None or not dlg.isVisible():
            dlg = _SystemDetailDialog(system_name, self._repo)
            self._detail_dialogs[system_name] = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_candidates_cell_clicked(self, row: int, column: int) -> None:
        if column != 0:  # System
            return
        item = self._candidates_table.item(row, column)
        if item and item.text():
            QApplication.clipboard().setText(item.text())

    def _on_check_clicked(self) -> None:
        system_name = self._check_system_edit.text().strip()
        if not system_name:
            return
        self._check_result_label.setText("Checking…")
        self._check_result_label.setStyleSheet("color:#888888; background:transparent; border:none;")
        self.eligibility_check_requested.emit(system_name)

    def set_eligibility_check_result(self, result: dict) -> None:
        eligible = result.get("eligible")
        reason = result.get("reason") or ""
        if eligible is True:
            color = "#6BCB77"
            prefix = "✓ Eligible — "
        elif eligible is False:
            color = "#FF6B6B"
            prefix = "✗ Not eligible — "
        else:
            color = "#FFB347"
            prefix = "⚠ "
        self._check_result_label.setStyleSheet(f"color:{color}; background:transparent; border:none;")
        self._check_result_label.setText(f"{prefix}{reason}")
