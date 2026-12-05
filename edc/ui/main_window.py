# EDChronicle — Copyright © 2026 CMDR B0B R0GERS
# Licensed under the GNU General Public License v3.0 or later (GPL-3.0-or-later).
# See the LICENSE file in the project root for full terms.

import html
import json
import logging
import sqlite3
import threading
import time
from edc.utils.dates import utc_today
from PyQt6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QMessageBox,
    QSlider,
    QHBoxLayout,
    QScrollArea,
    QLineEdit,
    QComboBox,
    QSpinBox,
    QListWidget,
    QListWidgetItem,
    QFileDialog,
    QStackedWidget,
    QFrame,
    QSizePolicy,
    QGroupBox,
)
from PyQt6.QtCore import QThread, QObject, pyqtSignal, Qt, QTimer, QSize, QEvent
from PyQt6.QtGui import QTextCursor, QIcon, QKeySequence
from pathlib import Path

from edc.core.state import GameState
from edc.core.event_engine import EventEngine, _engage_risk, _callout_reason, in_my_pp_space
from edc.core.ring_signals import RING_NAME_RE
from edc.ui.watcher_controller import WatcherController
from edc.ui.system_data_loader import SystemDataLoader
from edc.ui.style import CARD_STYLE, CG_COLOUR, POWER_COLOURS
from edc.ui.panels.combat_panel import CombatPanel
from edc.ui.panels.inventory_panel import MaterialsPanel
from edc.ui.panels.powerplay_panel import PowerplayPanel
from edc.ui.panels.overview_panel import OverviewPanel
from edc.ui.panels.exploration_panel import ExplorationPanel
from edc.ui.panels.exobiology_panel import ExobiologyPanel
from edc.ui.panels.intel_panel import IntelPanel
from edc.core.planet_values import PlanetValueTable
from edc.core.exo_predictor import high_value_line, load_rules, predict_system
from edc.core.exo_values import ExoValueTable
from edc.core.external_intel import ExternalIntel
from edc.core.item_catalog import ItemCatalog
from edc.core.farming_locations import FarmingLocations
from edc.core.powerplay_activities import PowerPlayActivityTable
from edc.core.spansh_client import SpanshClient as _SpanshClient
from edc.core.edsm_powerplay import EdsmPowerPlayCache
from edc.core.fdev_powerplay import FdevPowerPlayCache
from edc.core.guardian_ruins import GuardianRuinsCache
from edc.core.edastro_poi import EdAstroPoiCache
from edc.core.server_status import fetch_server_status
from edc.core.galnet_news import fetch_frontier_notices, fetch_latest_headlines
from edc.core.game_version import note_game_version
from edc.core.journal_shape_watch import JournalShapeWatch
from edc.core.eddn_publisher import EddnPublisher, _commodity_symbol, build_commodity_message
from edc.core.canonn_client import CanonnClient, SystemPoi
from edc.core.push_credentials import EDSM, RAVEN, load_key, save_key
from edc.core import raven_colonial_push, edsm_push
from edc.core.raven_colonial_push import RavenColonialPusher
from edc.core.edsm_push import EdsmPusher, with_transient
from edc.version import APP_VERSION
from edc.core.engineering_blueprints import EngineeringBlueprintTable
from edc.core.experimental_effects import ExperimentalEffectsTable
from edc.core.engineering_wishlist import EngineeringWishlist
from edc.core.odyssey_engineering import OdysseyEngineeringTable
from edc.core.odyssey_wishlist import OdysseyWishlist
from edc.core.market_destination import MarketDestinationStore
from edc.core.raven_colonial_pin import RavenColonialPinStore
from edc.core.faction_expansion_pin import FactionExpansionPinStore
from edc.core.megaship_tracker import MegashipTracker
from edc.core import service_health
from edc.core.mission_events import MISSION_EVENT_NAMES
from edc.core.megaship_scanner import scan_visited_megaships
from edc.core.faction_refresh_tracker import FactionRefreshTracker
from edc.core.bgs_tasks import (
    ZYADA_COALITION, allied_powers, bgs_limits, build_task_views, cargo_by_name, hud_line, is_rival_power,
    powerplay_mode, pp_watch,
)
from edc.core.bgs_tick import fetch_latest_tick, fetch_tick_history
from edc.core.expansion_forecast import alert_text, detect_new_systems, first_expansion, slot_change_text, slot_changes
from edc.ui.panels.engineering_panel import EngineeringPanel
from edc.ui.panels.powerplay_watch_panel import PowerPlayWatchPanel
from edc.audio.handlers.engineering import EngineeringPhrases
from edc.ui.panels.fleet_carrier_panel import FleetCarrierPanel
from edc.core.eddn_powerplay import EddnPowerPlayCache
from edc.core.eddn_listener import EddnPowerPlayWorker
from edc.core.eddn_market import EddnMarketCache, write_buffers
from edc.core.station_pads import extract_station_info
from edc.core.rare_commodities import RareCommodityTable
from edc.core.guardian_tech_broker_stations import GuardianTechBrokerTable
from edc.core.guardian_technology_broker import GuardianTechnologyBrokerTable
from edc.core.ship_pad_sizes import ShipPadSizeTable
from edc.core.commodity_categories import CommodityCategoryTable
from edc.core.fdevids_names import ShipNameTable
from edc.core.bounty_scanner import scan_active_bounties_with_dates
from edc.core.fine_scanner import scan_active_fines
from edc.core.bgs_conflicts import active_system_war, squadron_faction_name
from edc.core.combat_bond_scanner import scan_unredeemed_combat_total
from edc.core.materials_scanner import scan_latest_materials
from edc.core.notoriety_scanner import scan_latest_notoriety
from edc.core.rank_scanner import scan_latest_rank_progress
from edc.core.squadron_scanner import scan_squadron_status
from edc.core.powerplay_pledge_scanner import (
    scan_conflict_progress, scan_deliveries, scan_last_collects, scan_powerplay_pledge,
)
from edc.core.squadron_events import SQUADRON_EVENT_NAMES, membership_since
from persistence.repository import set_squadron_membership_since
from edc.core.carrier_scanner import scan_carrier_status
from edc.core.mission_scanner import scan_active_missions
from edc.ui.panels.colonisation_panel import ColonisationPanel
from edc.ui.panels.mining_panel import MiningPanel
from edc.ui.panels.market_panel import MarketPanel, normalize_commodity_name
from edc.ui.panels.trade_route_panel import TradeRoutePanel
from edc.ui.panels.player_faction_panel import PlayerFactionPanel
from edc.ui import formatting as fmt
from edc.audio.tts_engine import TTSEngine
from edc.audio.voice_commands import VoiceCommandListener
from edc.core.ship_command_dispatcher import ShipCommandDispatcher
from edc.ui.panels.voice_commands_panel import VoiceCommandsPanel
from edc.audio.handlers.exploration import ExplorationPhrases
from edc.audio.handlers.exobiology import ExobiologyPhrases
from edc.audio.handlers.combat import CombatPhrases
from edc.audio.handlers.status import StatusPhrases
from edc.audio.handlers.powerplay import PowerPlayPhrases
from typing import Any, Dict, List, Optional

from persistence.database import Database, interrupt_reads
from persistence.schema import SCHEMA_SQL
from persistence.repository import Repository

from edc.core.session_ledger import SessionLedger
from edc.core.engineer_progress_store import EngineerProgressStore

log = logging.getLogger("edc.ui.main")


class _SpanshEnrichWorker(QObject):
    finished = pyqtSignal(list, str, object)  # object for system_address — avoids 32-bit C++ int truncation

    def __init__(self, system_name: str, system_address: int):
        super().__init__()
        self._system_name    = system_name
        self._system_address = system_address

    def run(self):
        bodies, error, _system_info = _SpanshClient().fetch_system_bodies(self._system_name, self._system_address)
        self.finished.emit(bodies, error, self._system_address)


class _SpanshRingWorker(QObject):
    finished = pyqtSignal(list, str, object)  # rings, error, system_address

    def __init__(self, system_address: int):
        super().__init__()
        self._system_address = system_address

    def run(self):
        rings, error, _mining_signals = _SpanshClient().fetch_system_rings(self._system_address)
        self.finished.emit(rings, error, self._system_address)


class _EdsmPowerPlayRefreshWorker(QObject):
    finished = pyqtSignal(bool)

    def __init__(self, cache: EdsmPowerPlayCache):
        super().__init__()
        self._cache = cache

    def run(self):
        ok = self._cache.refresh()
        self.finished.emit(ok)


class _FdevPowerPlayRefreshWorker(QObject):
    finished = pyqtSignal(bool)

    def __init__(self, cache: FdevPowerPlayCache):
        super().__init__()
        self._cache = cache

    def run(self):
        ok = self._cache.refresh()
        self.finished.emit(ok)


class _GuardianRuinsRefreshWorker(QObject):
    finished = pyqtSignal(bool)

    def __init__(self, cache: GuardianRuinsCache):
        super().__init__()
        self._cache = cache

    def run(self):
        ok = self._cache.refresh()
        self.finished.emit(ok)


class _EdAstroPoiRefreshWorker(QObject):
    finished = pyqtSignal(bool)

    def __init__(self, cache: EdAstroPoiCache):
        super().__init__()
        self._cache = cache

    def run(self):
        ok = self._cache.refresh()
        self.finished.emit(ok)


class _ServerStatusWorker(QObject):
    finished = pyqtSignal(object, object)  # (status, message), both Optional[str]

    def run(self):
        status, message = fetch_server_status()
        self.finished.emit(status, message)


class _GalnetNewsWorker(QObject):
    finished = pyqtSignal(object)  # list[tuple[str, Optional[str]]] -- (title, article_url) pairs, newest first

    def run(self):
        # Frontier's own patch notes / dev logs first: game changes may affect the app
        self.finished.emit(fetch_frontier_notices() + fetch_latest_headlines())


class _MarketPruneWorker(QObject):
    """
    Deletes stale market_prices rows (>21d), stale fleet_carrier_materials
    rows (>7d), and stale system_bgs_status/system_res_sites rows (>21d) —
    potentially slow at galaxy-wide scale (millions of rows),
    so this must never run on the UI thread. Opens its own connection per
    the project's cross-thread SQLite rule.

    Also reclaims space freed by the deletes above via incremental_vacuum()
    -- cheap and safe to run here unlike a full VACUUM (see app.py's
    vacuum_runner docstring for that one-time switch, done separately at
    startup before this worker's thread exists): once a database is in
    incremental auto-vacuum mode, incremental_vacuum() only walks already-
    freed pages in small batches and is a no-op if the mode switch hasn't
    happened yet, so calling it unconditionally on every daily prune is
    always safe. This is what makes ongoing space reclaiming fully
    automatic -- Settings' "Compact Database Now" button
    (_MarketVacuumWorker) still exists for an on-demand run, but nothing
    requires clicking it anymore.
    """
    finished = pyqtSignal(int)  # deleted_count (market_prices + fleet_carrier_materials combined)

    def __init__(self, db_path):
        super().__init__()
        self._db_path = db_path

    def run(self):
        from persistence.database import Database
        from persistence.repository import Repository

        db = Database(self._db_path)
        deleted_market_prices = 0
        deleted_fleet_carrier_materials = 0
        deleted_bgs_status = 0
        deleted_res_sites = 0
        try:
            repo = Repository(db)
            try:
                deleted_market_prices = repo.prune_stale_market_prices()
                log.info("Pruned %d stale market_prices rows", deleted_market_prices)
            except Exception:
                log.exception("Market prices prune failed")
            try:
                deleted_fleet_carrier_materials = repo.prune_stale_fleet_carrier_materials()
                log.info("Pruned %d stale fleet_carrier_materials rows", deleted_fleet_carrier_materials)
            except Exception:
                log.exception("Fleet carrier materials prune failed")
            try:
                deleted_bgs_status = repo.prune_stale_system_bgs_status()
                log.info("Pruned %d stale system_bgs_status rows", deleted_bgs_status)
            except Exception:
                log.exception("System BGS status prune failed")
            try:
                deleted_res_sites = repo.prune_stale_system_res_sites()
                log.info("Pruned %d stale system_res_sites rows", deleted_res_sites)
            except Exception:
                log.exception("System RES sites prune failed")
            try:
                for schema in ("main", "net"):
                    db.incremental_vacuum(schema=schema)
                log.info("Incremental vacuum complete")
            except Exception:
                log.exception("Incremental vacuum failed")
        finally:
            db.close()
        self.finished.emit(
            deleted_market_prices + deleted_fleet_carrier_materials
            + deleted_bgs_status + deleted_res_sites
        )


class _SearchIndexWorker(QObject):
    """
    One-shot: builds the market_prices/system_coords search indexes that
    speed up Market/Trade Route Loop Planner radius queries -- confirmed
    live as a 48.7s full table scan at 13.4M rows dropping to 6.2s once
    indexed (see Database.ensure_market_prices_indexes' docstring).
    Previously these only ever got built via Settings' manual "Compact
    Database Now" button (_MarketVacuumWorker) -- most installs never
    click that, leaving every search on an unindexed table indefinitely.
    CREATE INDEX IF NOT EXISTS makes every run after the first an instant
    no-op, but the first build takes ~2+ minutes at this scale, so this
    still must never run on the UI thread. Opens its own connection per
    the project's cross-thread SQLite rule.
    """
    finished = pyqtSignal()

    def __init__(self, db_path):
        super().__init__()
        self._db_path = db_path

    def run(self):
        from persistence.database import Database

        db = Database(self._db_path)
        try:
            db.ensure_market_prices_indexes()
            db.ensure_system_coords_indexes()
        except Exception:
            log.exception("Search index build failed")
        finally:
            db.close()
        self.finished.emit()


class _MarketVacuumWorker(QObject):
    """
    Settings' "Compact Database Now" button — an on-demand version of the
    same reclaim _MarketPruneWorker now already does automatically every
    day (see its docstring). Kept for whenever the user wants it done
    right now rather than waiting for the next daily prune, and as the
    one-time incremental-auto-vacuum-mode switch's manual fallback if
    app.py's startup vacuum_runner didn't get a chance to run it yet
    (e.g. the app was force-closed during that one-time switch).
    """
    finished = pyqtSignal(bool, str)  # (ok, message)

    def __init__(self, db_path):
        super().__init__()
        self._db_path = db_path

    def run(self):
        from persistence.database import Database

        db = Database(self._db_path)
        try:
            ran_full_vacuum = False
            for schema in ("main", "net"):
                if db.enable_incremental_auto_vacuum(schema=schema):
                    ran_full_vacuum = True
                db.incremental_vacuum(schema=schema)
            db.ensure_market_prices_indexes()
            db.ensure_system_coords_indexes()
            note = " (first run — also switched to incremental auto-vacuum)" if ran_full_vacuum else ""
            self.finished.emit(True, f"Database compacted{note}.")
        except Exception as exc:
            log.exception("Database compaction failed")
            self.finished.emit(False, f"Compaction failed: {exc}")
        finally:
            db.close()


class _StartupHistoryScanWorker(QObject):
    """
    Runs the slow full-journal-history scanners (active bounties, unredeemed
    combat bonds, squadron status, carrier status, active missions, visited
    megaships) off the main thread — confirmed live these alone took ~16s
    combined against a long-lived commander's journal history (837 files),
    all running synchronously before the window even appeared. Notoriety/
    rank/materials scan a single periodic snapshot event and stay on the
    main thread (confirmed live: under 10ms each against a 899-file
    journal); these instead replay full event history with no snapshot to
    jump to (megaships confirmed live: ~1.9s), which is what makes them
    slow at this journal size.
    Pure file reads, no DB — safe to construct straight from the main thread
    and just move to a QThread, unlike the DB workers elsewhere in this file.
    """
    finished = pyqtSignal(dict)

    def __init__(self, journal_dir):
        super().__init__()
        self._journal_dir = journal_dir

    def run(self):
        result = {
            "active_bounties": {}, "active_fines": {}, "combat_unsold_total": None,
            "active_combat_bonds": {},
            "squadron_rec": None, "carrier_rec": None, "active_missions": {}, "pp_pledge": None,
            "conflict_progress": {}, "pp_last_collect": {}, "pp_deliveries": {},
            "bounty_last_commit": {}, "visited_megaships": {},
        }
        if not self._journal_dir:
            self.finished.emit(result)
            return

        path = Path(self._journal_dir)
        try:
            result["active_bounties"], result["bounty_last_commit"] = scan_active_bounties_with_dates(path)
        except Exception:
            log.exception("Failed to scan journal history for active bounties")
        try:
            result["active_fines"] = scan_active_fines(path)
        except Exception:
            log.exception("Failed to scan journal history for active fines")
        try:
            result["combat_unsold_total"], result["active_combat_bonds"] = scan_unredeemed_combat_total(path)
        except Exception:
            log.exception("Failed to scan journal history for unredeemed combat bonds")
        try:
            result["squadron_rec"] = scan_squadron_status(path)
        except Exception:
            log.exception("Failed to scan journal history for squadron status")
        try:
            result["pp_deliveries"] = scan_deliveries(path)
        except Exception:
            log.exception("Failed to scan journals for PowerPlay deliveries")
        try:
            result["pp_collect_system"] = {}
            result["pp_collect_batch"] = {}
            result["pp_last_collect"] = scan_last_collects(path, where=result["pp_collect_system"],
                                                           batches=result["pp_collect_batch"])
        except Exception:
            log.exception("Failed to scan journals for PowerPlay collections")
        try:
            result["conflict_history"] = []
            result["control_history"] = []
            result["conflict_progress"] = scan_conflict_progress(path, history=result["conflict_history"],
                                                                 control_history=result["control_history"])
        except Exception:
            log.exception("Failed to scan journal history for acquisition progress")
        try:
            result["pp_pledge"] = scan_powerplay_pledge(path)
        except Exception:
            log.exception("Failed to scan journal history for PowerPlay pledge")
        try:
            result["carrier_rec"] = scan_carrier_status(path)
        except Exception:
            log.exception("Failed to scan journal history for carrier status")
        try:
            result["active_missions"] = scan_active_missions(path)
        except Exception:
            log.exception("Failed to scan journal history for active missions")
        try:
            result["visited_megaships"] = scan_visited_megaships(path)
        except Exception:
            log.exception("Failed to scan journal history for visited megaships")

        self.finished.emit(result)


class _FacilitatorCandidatesWorker(QObject):
    """Interstellar Factors candidate stations for the outstanding bounties'
    factions, off the UI thread (own DB connection)."""
    finished = pyqtSignal(object, object)  # key (frozenset of factions), candidates

    def __init__(self, db_path, factions_key):
        super().__init__()
        self._db_path = db_path
        self._key = factions_key

    def run(self):
        from persistence.database import Database
        from persistence.repository import Repository

        candidates = []
        db = Database(self._db_path)
        try:
            candidates = Repository(db).get_facilitator_candidates(list(self._key))
        except Exception:
            log.exception("Failed to load Interstellar Factors candidates")
        finally:
            db.close()
        self.finished.emit(self._key, candidates)


class _IntelDataWorker(QObject):
    """Loads the Intel tab's two slow queries (~2.5s each) off the UI thread,
    with its own DB connection per the cross-thread rule."""
    finished = pyqtSignal(object, object, object)  # candidates, live_rows, {name_lower: coords}

    def __init__(self, db_path, static_names):
        super().__init__()
        self._db_path = db_path
        self._static_names = static_names

    def run(self):
        from persistence.database import Database
        from persistence.repository import Repository

        candidates, live_rows, coords = [], [], {}
        db = Database(self._db_path)
        try:
            repo = Repository(db)
            candidates = repo.get_odyssey_farming_candidates()
            live_rows = repo.get_controlling_faction_snapshots_with_coords()
            raw = repo.get_system_coords_for_names(self._static_names) if self._static_names else {}
            coords = {name.lower(): xyz for name, xyz in raw.items()}
        except Exception:
            log.exception("Failed to load Intel farming data")
        finally:
            db.close()
        self.finished.emit(candidates, live_rows, coords)


class _UiStallWatchdog:
    """Logs where the UI thread is stuck when it stops responding for more
    than STALL_S seconds, and how long the stall lasted -- so a freeze names
    its own cause in the log. A QTimer on the UI thread bumps a heartbeat; a
    daemon thread checks it."""
    STALL_S = 2.0

    def __init__(self, parent: QObject, describe=lambda: ""):
        import sys as _sys
        self._sys = _sys
        self._main_ident = threading.get_ident()
        self._describe = describe
        self._beat = time.monotonic()
        self._timer = QTimer(parent)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._heartbeat)
        self._timer.start()
        import gc
        gc.callbacks.append(self._gc_timer)
        # Full collections walked the app's big long-lived caches (EDDN PowerPlay
        # ~55k systems, tick detector ~28k): 242 of them in 19 h, ~0.4 s each, up to
        # 1 s, every thread paused (2026-10-24/25). Run them 5x less often; the
        # startup data is also frozen out of them (_on_startup_history_scan_finished).
        g0, g1, _g2 = gc.get_threshold()
        gc.set_threshold(g0, g1, 50)
        self._gc_start = 0.0
        threading.Thread(target=self._watch, name="ui-stall-watchdog", daemon=True).start()
        # Memory grew to 4.4 GB over an 11-day run, full collections 225 -> 685 ms (2026-12-03):
        # an hourly line shows which object type keeps growing.
        self._mem_timer = QTimer(parent)
        self._mem_timer.setInterval(60 * 60 * 1000)
        self._mem_timer.timeout.connect(self._log_memory)
        self._mem_timer.start()

    @staticmethod
    def _log_memory():
        # ponytail: walks every tracked object on the UI thread (a second or two); remove once the growth is found
        import collections
        import ctypes
        import ctypes.wintypes as wt
        import gc
        import types

        class _Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX
            _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                               "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                               "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
                                               "PrivateUsage")]
        c = _Counters(cb=ctypes.sizeof(_Counters))
        get = ctypes.windll.kernel32.K32GetProcessMemoryInfo
        get.argtypes = [wt.HANDLE, ctypes.POINTER(_Counters), wt.DWORD]
        get(wt.HANDLE(-1), ctypes.byref(c), c.cb)  # -1: this process
        t0 = time.perf_counter()
        objs = gc.get_objects()
        n = len(objs)
        top = collections.Counter(type(o).__name__ for o in objs).most_common(12)
        events = [o for o in objs if type(o) is threading.Event][-3:]   # Events grow ~11/h (2026-12-05)
        del objs
        log.info("Memory: private %d MB, working set %d MB, %d tracked objects (counted in %.1fs); most: %s",
                 c.PrivateUsage >> 20, c.WorkingSetSize >> 20, n,
                 time.perf_counter() - t0, ", ".join(f"{k} {v}" for k, v in top))

        def name(o):
            if isinstance(o, threading.Thread):
                target = getattr(getattr(o, "_target", None), "__qualname__", None)
                return f"Thread {o.name!r} target={target} alive={o.is_alive()}"
            if isinstance(o, types.ModuleType):
                return f"module {o.__name__}"
            return getattr(o, "__qualname__", None) or type(o).__qualname__

        def held_by(o, depth, skip):   # skip: ids of this walk's own lists
            refs = [r for r in gc.get_referrers(o) if id(r) not in skip and not isinstance(r, types.FrameType)][:3]
            skip = skip | {id(refs)}
            parts = []
            for r in refs:
                parts.append(name(r) if depth == 0 else f"{name(r)} <- ({held_by(r, depth - 1, skip)})")
            return "; ".join(parts)

        for e in events:
            log.info("Memory: Event held by %s", held_by(e, 3, {id(events)}))

    def _heartbeat(self):
        self._beat = time.monotonic()

    def _gc_timer(self, phase, info):
        # A full collection pauses every Python thread, the UI included.
        if phase == "start":
            self._gc_start = time.perf_counter()
        elif (took := time.perf_counter() - self._gc_start) >= 0.2:
            log.warning("Python garbage collection (generation %d) took %.0fms, collected %d",
                        info.get("generation", -1), took * 1000, info.get("collected", 0))

    def _watch(self):
        import traceback
        reported_for = None
        sampled_at = 0.0
        cpu_at_beat = time.process_time()
        # Windows Modern Standby (screen off) suspends the whole process in bursts; the UI
        # heartbeat then looks stalled though nothing here is stuck (2026-10-10/11: 1,353 of
        # 1,368 "stalls" fell inside standby). This thread is suspended too, so its own sleep
        # overrunning means "paused by Windows": skip that beat and summarise the pauses once.
        paused_beat = None
        paused_n, paused_s, last_pause = 0, 0.0, 0.0
        while True:
            slept_from = time.monotonic()
            time.sleep(0.5)
            overrun = time.monotonic() - slept_from - 0.5
            if overrun > 1.0:
                paused_beat = self._beat
                paused_n, paused_s, last_pause = paused_n + 1, paused_s + overrun, time.monotonic()
            elif paused_n and time.monotonic() - last_pause > 30:
                log.info("Windows paused the app %d times (%.0fs in total) -- Modern Standby / "
                         "screen off; not a UI freeze", paused_n, paused_s)
                paused_n, paused_s = 0, 0.0
            beat = self._beat
            stalled = time.monotonic() - beat
            if stalled >= self.STALL_S and reported_for != beat and beat != paused_beat:
                reported_for = beat
                sampled_at = time.monotonic()
                frames = self._sys._current_frames()
                names = {t.ident: t.name for t in threading.enumerate()}
                frame = frames.get(self._main_ident)
                stack = "".join(traceback.format_stack(frame)) if frame else "(no frame)"
                # The UI stack alone often just shows app.exec() (stuck in Qt or waiting for
                # the GIL), so also dump what every other thread is doing at that moment.
                others = "".join(
                    f"--- thread {names.get(ident, ident)}:\n" + "".join(traceback.format_stack(f)[-6:])
                    for ident, f in frames.items()
                    if ident not in (self._main_ident, threading.get_ident()))
                # Process CPU seconds used while stalled: ~0 means starved (by the game/Windows),
                # >= stall length means some thread here was busy.
                log.warning("UI thread unresponsive for %.1fs%s, process CPU %.1fs since last beat — currently at:\n%s"
                            "Other threads:\n%s",
                            stalled, self._describe(), time.process_time() - cpu_at_beat, stack, others)
            elif reported_for == beat and time.monotonic() - sampled_at >= 2.0:
                # one sample at 2 s can't say where a 10 s stall went: the UI's stack every 2 s while it lasts
                sampled_at = time.monotonic()
                frame = self._sys._current_frames().get(self._main_ident)
                log.warning("UI thread still stalled at %.1fs — now at:\n%s", stalled,
                            "".join(traceback.format_stack(frame)[-5:]) if frame else "(no frame)")
            elif reported_for is not None and reported_for != beat:
                log.warning("UI thread recovered after a %.1fs stall", beat - reported_for)
                reported_for = None
            if reported_for is None:
                cpu_at_beat = time.process_time()


class _EddnFlushWorker(QObject):
    """
    Writes a snapshot of EddnMarketCache's buffered EDDN data (popped by
    the main thread via pop_buffers(), which is cheap). No WAL checkpoint
    here -- see _WalCheckpointWorker below for why that's now separate
    and on a much longer cadence. sqlite3's default wal_autocheckpoint
    still checkpoints incrementally as writes happen, so the WAL doesn't
    grow unbounded between _WalCheckpointWorker runs.
    Opens its own connection per the project's cross-thread SQLite rule.
    """
    finished = pyqtSignal()

    def __init__(self, db_path, coords, market, factions, stations, codex, fcmaterials, carrier_access, bgs_status, res_sites, body_signals=(), system_profiles=(), body_scans=(), faction_names=(), visits=()):
        super().__init__()
        self._db_path = db_path
        self._coords, self._market, self._factions = coords, market, factions
        self._stations, self._codex, self._fcmaterials = stations, codex, fcmaterials
        self._carrier_access = carrier_access
        self._bgs_status, self._res_sites = bgs_status, res_sites
        self._body_signals = body_signals
        self._system_profiles = system_profiles
        self._body_scans = body_scans
        self._faction_names = faction_names
        self._visits = visits

    def run(self):
        from persistence.database import Database
        from persistence.repository import Repository

        db = Database(self._db_path)
        try:
            repo = Repository(db)
            _t0 = time.perf_counter()
            write_buffers(
                repo, self._coords, self._market, self._factions, self._stations,
                self._codex, self._fcmaterials, self._carrier_access,
                self._bgs_status, self._res_sites, self._body_signals, self._system_profiles,
                self._body_scans, self._faction_names, self._visits,
            )
            _elapsed_ms = (time.perf_counter() - _t0) * 1000
            # Diagnostic for the 2026-09-06 investigation: two ~30s WAL
            # checkpoint stalls (main then net, back to back) hit exactly
            # busy_timeout's 30000ms ceiling, meaning something else held a
            # lock on one of these files that long -- this worker's own
            # batch write is the prime suspect (it holds a write transaction
            # for however long write_buffers() takes) but wasn't timed, so
            # there was no way to confirm or rule it out from the log alone.
            if _elapsed_ms > 2000:
                log.warning("EDDN flush write_buffers() took %.0fms", _elapsed_ms)
        except Exception:
            log.exception("Background EDDN flush failed")
        finally:
            db.close()
        self.finished.emit()


# Journal events after which BGS task progress may have changed.
_BGS_ACTIVITY_EVENTS = frozenset({
    "FSDJump", "Location", "CarrierJump", "Docked", "MissionCompleted", "RedeemVoucher",
    "FactionKillBond", "MarketBuy", "MarketSell", "MultiSellExplorationData", "SellExplorationData", "SellOrganicData",
    "PowerplayMerits", "PowerplayCollect", "Cargo",
})


def _retry_once_if_locked(db, work, what: str) -> None:
    """A WAL checkpoint can hold the lock longer than busy_timeout (seen
    live: 30.2s, 2026-09-25), so a background writer retries once rather
    than dropping the write. Only for idempotent upsert work."""
    try:
        work()
    except sqlite3.OperationalError as e:
        if "locked" not in str(e):
            raise
        log.warning("%s hit 'database is locked' -- retrying once", what)
        db.conn.rollback()
        work()


class _SpanshSaveWorker(QObject):
    """
    Persists Spansh-enriched body data off the UI thread -- same
    Database.execute()-auto-commits-per-call problem as the EDDN flush
    above, but this one ran synchronously on the UI thread itself, not
    just a background worker: confirmed live as the freeze reported
    2026-08-27, never actually fixed until now (some systems return
    hundreds of bodies from Spansh). Opens its own connection per the
    project's cross-thread SQLite rule.
    """
    # object, not int -- a SystemAddress routinely exceeds the 32-bit
    # signed C++ int range pyqtSignal(int) marshals through, silently
    # wrapping to a garbage negative value (confirmed live: system_address
    # arrived at _on_spansh_saved() as -1979804974 for a real address of
    # 2282942796498). That broke the address-match guard there, so the
    # merge never ran and the Exploration tab silently never got the
    # Spansh-backfilled bodies. Same fix already applied to the sibling
    # _SpanshEnrichWorker/_SpanshRingWorker above -- just missed here.
    finished = pyqtSignal(object)  # system_address

    def __init__(self, db_path, system_address, bodies):
        super().__init__()
        self._db_path = db_path
        self._system_address = system_address
        self._bodies = bodies

    def run(self):
        from persistence.database import Database
        from persistence.repository import Repository

        db = Database(self._db_path)
        try:
            repo = Repository(db)

            def save():
                with db.deferred_commit():
                    for b in self._bodies:
                        repo.save_spansh_body(
                            system_address=self._system_address,
                            body_name=b["name"],
                            planet_class=b.get("planet_class"),
                            distance_ls=b.get("distance_ls"),
                            estimated_value=b.get("estimated_value"),
                            landable=b.get("landable"),
                            surface_gravity=b.get("surface_gravity"),
                            radius=b.get("radius"),
                            mass_em=b.get("mass_em"),
                            surface_temperature=b.get("surface_temperature"),
                            surface_pressure=b.get("surface_pressure"),
                            atmosphere_type=b.get("atmosphere_type"),
                            volcanism=b.get("volcanism"),
                            tidal_lock=b.get("tidal_lock"),
                            was_mapped=b.get("was_mapped"),
                            updated_at=b.get("updated_at"),
                        )

            _retry_once_if_locked(db, save, "Spansh body save")
        except Exception:
            log.exception("Failed to save Spansh-enriched bodies for address %s", self._system_address)
        finally:
            db.close()
        self.finished.emit(self._system_address)


class _MarketSaveWorker(QObject):
    """Persists the player's own just-read Market.json off the UI thread --
    same class of freeze this project already hit and fixed for Spansh
    body saves and the EDDN flush (see _SpanshSaveWorker): a synchronous
    write to a shared, multi-million-row table (net.market_prices, same
    table the EDDN flush writes to) can block the UI thread waiting on
    whatever background writer currently holds the WAL lock. Confirmed
    live 2026-09-25: a real freeze with no response while the market
    window was open, right after this save was added to run inline in
    _on_event. Opens its own connection per the project's cross-thread
    SQLite rule."""
    finished = pyqtSignal()

    def __init__(self, db_path, records: list, name_pairs: list):
        super().__init__()
        self._db_path = db_path
        self._records = records
        self._name_pairs = name_pairs

    def run(self):
        from persistence.database import Database
        from persistence.repository import Repository

        db = Database(self._db_path)
        try:
            repo = Repository(db)
            # Each of these already does its own single executemany +
            # commit (not routed through Database.execute(), so
            # deferred_commit() wouldn't reduce this to one commit anyway)
            # -- two small commits here, off the UI thread, is fine.
            def save():
                repo.save_market_snapshot_batch(self._records)
                repo.save_commodity_names_batch(self._name_pairs)

            _retry_once_if_locked(db, save, "Own market save")
        except Exception:
            log.exception("Failed to save own market snapshot")
        finally:
            db.close()
        self.finished.emit()


_CHECKPOINT_BUSY_TIMEOUT_MS = 2000

# Longest single network request a worker can be inside when the app closes
# (EDSM's 20s timeout) plus a margin -- a cancelled loop exits after it.
_CLOSE_WAIT_SECONDS = 25


def _collect_background_work(obj, depth: int, seen: set, threads: list, workers: list) -> None:
    """Every QThread and every QObject worker with a cancel() method
    reachable from obj (attributes, dict values, nested QWidget panels)."""
    if id(obj) in seen or depth < 0 or not hasattr(obj, "__dict__"):
        return
    seen.add(id(obj))
    for attr_name in list(vars(obj)):
        try:
            val = getattr(obj, attr_name, None)
        except Exception:
            continue
        if isinstance(val, QThread):
            threads.append(val)
        elif isinstance(val, QObject) and callable(getattr(val, "cancel", None)):
            workers.append(val)
        if isinstance(val, dict):
            for v in list(val.values()):
                _collect_background_work(v, depth - 1, seen, threads, workers)
        elif isinstance(val, QWidget) and depth > 0:
            _collect_background_work(val, depth - 1, seen, threads, workers)


def _compute_new_system_alert(repo, faction: Optional[str]) -> str:
    """The Overview's new-system alert text. Slow: one history query per faction
    system at 50%+ (up to 8.6 s on a cold disk), so never on the UI thread."""
    text = ""
    # get faction with fallback to squadron
    if not faction:
        try:
            faction = repo.get_squadron_faction_name()
        except Exception:
            faction = None

    if faction:
        try:
            exp = first_expansion(detect_new_systems(repo, faction))
            text = alert_text(faction, exp) if exp else ""   # colonisations stay off the Overview
        except Exception:
            log.exception("Failed to check for new faction systems")
        try:
            # an expansion candidate gaining or losing a free slot (live EDDN counts)
            changes = [slot_change_text(c) for c in slot_changes(repo.get_candidate_faction_counts(), utc_today(),
                                                                 faction=faction)]
            text = "\n".join([t for t in [text] if t] + changes)
        except Exception:
            log.exception("Failed to check expansion candidate faction counts")
    return text


class _NewSystemAlertWorker(QObject):
    """Runs _compute_new_system_alert on its own connection (cross-thread SQLite rule)."""
    finished = pyqtSignal(str)

    def __init__(self, db_path, faction: Optional[str]):
        super().__init__()
        self._db_path = db_path
        self._faction = faction

    def run(self):
        text = ""
        db = None
        try:
            db = Database(self._db_path)
            text = _compute_new_system_alert(Repository(db), self._faction)
        except Exception:
            log.exception("New-system alert check failed")
        finally:
            if db is not None:
                db.close()
        self.finished.emit(text)


class _WalCheckpointWorker(QObject):
    """
    PRAGMA wal_checkpoint(TRUNCATE) on its own connection and its own
    (much longer) timer, separate from the 45s EDDN flush.

    Both checkpoint modes were tried on the 45s cadence and both lost:
    TRUNCATE needs a brief exclusive lock against every other connection
    to the file to fully drain the WAL and truncate it, so it blocked the
    main thread's own connection (which writes live journal data
    continuously during play) for however long busy_timeout allowed --
    confirmed live 2026-08-27 as a multi-second freeze lined up exactly
    with the flush cadence. Switching to PASSIVE (which never blocks)
    just traded that for a worse problem: PASSIVE only checkpoints WAL
    frames older than the oldest active read snapshot across every
    connection touching the file (main thread, journal watcher, every
    panel's own search connection), and under this app's continuous
    concurrent load there's rarely a clean instant where it can make full
    progress -- confirmed live: WAL grew unbounded (10MB+, still growing)
    instead of draining, and every read got slower for it.

    Running TRUNCATE far less often (this class, minutes not seconds)
    keeps the occasional freeze but cuts how often it happens by roughly
    the ratio of the two intervals -- a stopgap superseded by the
    2026-08-27 DB split (see docs/superpowers/specs/2026-08-27-db-split-
    design.md): with EDDN-sourced tables moved to their own file (`net`),
    checkpointing `main` and `net` independently means the personal DB's
    checkpoint no longer has meaningful write volume to contend with at
    all, and the cache DB's checkpoint no longer has any main-thread
    personal-data writes to block.
    """
    finished = pyqtSignal()

    def __init__(self, db_path):
        super().__init__()
        self._db_path = db_path

    def run(self):
        from persistence.database import Database

        db = Database(self._db_path)
        try:
            # While TRUNCATE waits for an active reader (a Market/Trade Route
            # search), every writer to that database is blocked too -- with
            # the default 30s busy_timeout that froze journal saves for ~32s
            # (2026-09-26 17:04). Give up fast; the next 5-minute tick retries.
            db.conn.execute(f"PRAGMA busy_timeout={_CHECKPOINT_BUSY_TIMEOUT_MS}")
            for schema in ("main", "net"):
                _t0 = time.perf_counter()
                busy, _, _ = db.conn.execute(f"PRAGMA {schema}.wal_checkpoint(TRUNCATE)").fetchone()
                _elapsed_ms = (time.perf_counter() - _t0) * 1000
                if busy:
                    log.info("%s.wal_checkpoint(TRUNCATE) skipped after %.0fms: readers still active, "
                             "retrying next tick", schema, _elapsed_ms)
                else:
                    log.info("%s.wal_checkpoint(TRUNCATE) took %.0fms", schema, _elapsed_ms)
        except Exception:
            log.exception("Background WAL checkpoint failed")
        finally:
            db.close()
        self.finished.emit()


class _HubMarketCatchUpWorker(QObject):
    """Once at startup: the markets EDDN carried while the app was closed, from
    EDDataHub's raw archive, through the same EddnMarketCache path a live message
    takes. Own Database: this runs on its own thread."""
    finished = pyqtSignal()

    def __init__(self, db_path, hub_url: str, before: str):
        super().__init__()
        self._db_path = db_path
        self._hub_url = hub_url
        self._before = before      # app start: newer rows came from the live feed
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        from persistence.database import Database
        from persistence.repository import Repository
        from datetime import datetime, timedelta, timezone
        from edc.core.eddatahub_client import fetch_markets

        db = Database(self._db_path)
        try:
            repo = Repository(db)
            cache = EddnMarketCache(repo)
            newest = repo.get_newest_market_update(self._before)
            start = datetime.now(timezone.utc) - timedelta(days=7)
            if newest:
                start = max(start, datetime.fromisoformat(newest.replace("Z", "+00:00")) - timedelta(minutes=10))
            since = start.strftime("%Y-%m-%dT%H:%M:%SZ")
            pending = [0]

            def write():
                buffers = cache.pop_buffers()
                _retry_once_if_locked(db, lambda: write_buffers(repo, *buffers), "Market catch-up")

            def take(msg):
                cache.on_commodity_message(msg)
                pending[0] += 1
                # small transactions: a 500-station one held the write lock ~19 s and froze the UI thread's
                # own writes (save_system_bgs_status on FSDJump, log 2026-10-31 14:06)
                if pending[0] % 25 == 0:
                    write()

            got = fetch_markets(self._hub_url, since, take, lambda: self._cancel)
            write()
            if got is not None:
                log.info("Market catch-up from EDDataHub: %d stations updated since %s", got, since)
        except Exception:
            log.exception("Market catch-up from EDDataHub failed")
        finally:
            db.close()
        self.finished.emit()


class _BgsTickCheckWorker(QObject):
    """One-shot background check against tick.edcd.io -- a fresh instance
    is created per QTimer firing (see _on_bgs_tick_check_tick), same
    pattern as _EddnFlushWorker / _on_market_flush_tick."""
    finished = pyqtSignal(object)  # Optional[str]

    def __init__(self, db_path=None, hub_url: str = ""):
        super().__init__()
        self._db_path = db_path
        self._hub_url = hub_url
        self.hub_ok = False      # EDDataHub answered this round: it's the tick source

    def run(self):
        result = fetch_latest_tick()
        from edc.core.eddatahub_client import fetch_ticks
        hub_ticks = fetch_ticks(self._hub_url)
        self.hub_ok = hub_ticks is not None
        if self._db_path:
            # tick history for the BGS Experiment Log -- own connection (cross-thread rule)
            from datetime import datetime, timedelta, timezone
            from edc.core.system_ticks import promote_missed_ticks
            from persistence.database import Database
            from persistence.repository import Repository
            db = Database(self._db_path)
            try:
                repo = Repository(db)
                if result:
                    if not repo.get_bgs_ticks(since=result[:19]):
                        # a tick we haven't stored: backfill the last 14 days, so ticks
                        # missed while the app was closed don't merge two windows
                        today = datetime.now(timezone.utc).date()
                        for t in fetch_tick_history((today - timedelta(days=14)).isoformat(),
                                                    (today + timedelta(days=1)).isoformat()):
                            repo.record_bgs_tick(t)
                    repo.record_bgs_tick(result)
                for t in hub_ticks or []:
                    repo.record_bgs_tick(t, source="hub")
                if self.hub_ok:
                    # when each tick reached the BGS experiment systems (Experiment Log)
                    from edc.core.eddatahub_client import fetch_system_ticks
                    names = repo.get_experiment_systems()
                    addrs = list(repo.get_system_addresses_for_names(names).values()) if names else []
                    placed = fetch_system_ticks(self._hub_url, addrs)
                    if placed:
                        repo.save_hub_system_ticks(placed)
                # a tick nobody listed but several monitored systems' own readings show --
                # not needed while EDDataHub (24/7, whole EDDN archive) supplies the ticks
                found = None if self.hub_ok else promote_missed_ticks(repo)
                if not found and not self.hub_ok:
                    # app closed over a tick: read a few systems now, not at the daily refresh
                    from edc.core.edsm_faction_lookup import fetch_system_factions
                    from edc.core.system_ticks import sample_for_missed_tick
                    sampled = sample_for_missed_tick(repo, fetch_system_factions)
                    if sampled:
                        log.info("No BGS tick for 20 h: read %d systems from EDSM to find it", sampled)
                        found = promote_missed_ticks(repo)
                if found:
                    log.info("BGS tick inferred from systems' own readings: between %s and %s", *found)
                from edc.core.system_ticks import confirm_ticks
                for t in confirm_ticks(repo):
                    log.info("EDDN-detected BGS tick %s confirmed by a system's own readings", t)
                # the newest tick from any source (EDDN detector, systems) may be later
                stored = repo.get_bgs_ticks()
                if stored and (not result or stored[-1] > result[:19]):
                    result = stored[-1]
            except Exception:
                log.exception("Failed to record BGS tick")
            finally:
                db.close()
        self.finished.emit(result)


class _CoordsBackfillWorker(QObject):
    """Periodic safety net: finds a small batch of the squadron's tracked
    systems that never got a system_coords row, and retries EDSM for
    them -- independent of the manual "Recheck via EDSM" button, so a
    transient EDSM blip at CSV-import time (or an EDDN sighting with a
    malformed StarPos) doesn't leave a gap forever. Opens its own
    connection per the project's cross-thread SQLite rule."""
    finished = pyqtSignal(int)  # systems_backfilled

    def __init__(self, db_path, faction_name: str, batch_size: int = 10):
        super().__init__()
        self._db_path = db_path
        self._faction_name = faction_name
        self._batch_size = batch_size

    def run(self):
        from datetime import datetime, timezone
        from persistence.database import Database
        from persistence.repository import Repository
        from edc.core.edsm_faction_lookup import fetch_system_coords

        db = Database(self._db_path)
        backfilled = 0
        try:
            repo = Repository(db)
            names = repo.get_faction_system_names_missing_coords(self._faction_name, self._batch_size)
            for name in names:
                try:
                    coords = fetch_system_coords(name)
                except Exception:
                    log.exception("Coords backfill: lookup failed for %r", name)
                    continue
                if coords is None:
                    continue
                now = datetime.now(timezone.utc).isoformat()
                repo.save_system_coords_batch([(name, coords[0], coords[1], coords[2], now)])
                backfilled += 1
        except Exception:
            log.exception("Coords backfill sweep failed")
        finally:
            db.close()
        self.finished.emit(backfilled)


class _ColonisationCandidatesWorker(QObject):
    """One-shot background fetch of nearby colonisation candidates -- a
    fresh instance is created only when the player's current system
    actually changes, never on every HUD refresh (see
    _maybe_refresh_colonisation_candidates), matching this project's
    established throttle-then-cache pattern for EDSM calls."""
    finished = pyqtSignal(str, dict)  # system_name queried, result dict (see find_nearby_colonisation_candidates)

    def __init__(self, system_name: str, own_colony_names: list[str]):
        super().__init__()
        self._system_name = system_name
        self._own_colony_names = own_colony_names

    def run(self):
        from edc.core.colonisation_eligibility import find_nearby_colonisation_candidates
        result = find_nearby_colonisation_candidates(self._system_name, own_colony_names=self._own_colony_names)
        self.finished.emit(self._system_name, result)


class _ColonisationEligibilityCheckWorker(QObject):
    """One-shot background check for a manually-named candidate system --
    created only on the user's explicit 'Check' button click, not throttled
    (a genuine one-off action, not a per-refresh poll)."""
    finished = pyqtSignal(dict)

    def __init__(self, system_name: str, own_colony_names: list[str]):
        super().__init__()
        self._system_name = system_name
        self._own_colony_names = own_colony_names

    def run(self):
        from edc.core.colonisation_eligibility import check_system_eligibility
        result = check_system_eligibility(self._system_name, own_colony_names=self._own_colony_names)
        self.finished.emit(result)


class _CanonnRefreshWorker(QObject):
    finished = pyqtSignal(object, str, object, str)
    # poi, poi_error, challenge, challenge_error

    def __init__(self, client: CanonnClient, system: str, odyssey: bool, cmdr: str, x: float, y: float, z: float):
        super().__init__()
        self._client = client
        self._system = system
        self._odyssey = odyssey
        self._cmdr = cmdr
        self._x, self._y, self._z = x, y, z

    def run(self):
        poi, poi_error = self._client.get_system_poi(self._system, self._odyssey, self._cmdr)
        challenge, challenge_error = self._client.get_nearest_challenge(self._cmdr, self._x, self._y, self._z)
        self.finished.emit(poi, poi_error, challenge, challenge_error)


class _PushKeyCheckWorker(QObject):
    finished = pyqtSignal(str, bool, str, object)
    # service, save, key, check result (Raven: commander name or None; EDSM: bool)

    def __init__(self, service: str, save: bool, key: str, check):
        super().__init__()
        self._service, self._save, self._key, self._check = service, save, key, check

    def run(self):
        self.finished.emit(self._service, self._save, self._key, self._check())


def _allies_of(win) -> frozenset:
    """Lower-cased allied power names for the current pledge (getattr-safe
    so handler tests can pass a minimal fake window)."""
    return allied_powers((getattr(getattr(win, "state", None), "pp_power", None) or "").strip(),
                         getattr(getattr(win, "cfg", None), "pp_allied_powers", None))


class MainWindow(QMainWindow):
    # Raven Colonial / EDSM sender status, raised on the senders' threads
    _push_status = pyqtSignal(str, str)
    _NEW_SYSTEM_ALERT_INTERVAL_S = 600  # ~80-330 ms per check on a 780-system faction, so at most every 10 minutes

    def refresh_from_state(self):
        self._refresh_system_card()
        self._refresh_exploration()
        self._refresh_powerplay()

    def start_auto_watch(self):
        self._auto_start_if_configured()

    def load_last_system_data(self):
        self.system_data_loader.load_last_system_data()
        # This pre-populates state.system_address from the DB before journal
        # replay catches up — which then defeats the "system changed" guard
        # on the Location/FSDJump handler below for the first bootstrap-
        # replayed event (same system, so "unchanged"). Confirmed via live
        # logging: personal/community ring data never loaded on startup
        # without this — so it must also run unconditionally here.
        system_address = getattr(self.state, "system_address", None)
        if isinstance(system_address, int):
            self._load_persisted_rings(system_address)
            self._maybe_start_ring_hotspot_check()
            # Same gap as above, same fix -- Canonn refresh was only ever
            # wired into the live Location/FSDJump handler, never this
            # startup path, so a launch straight into a previously-visited
            # system (confirmed live 2026-09-22, game not even running)
            # never fetched Canonn's species/signal intel for it at all.
            self._maybe_start_canonn_refresh()

    def _save_exobiology_to_db(self):
        try:
            sys_addr = getattr(self.state, "system_address", None)
            if not isinstance(sys_addr, int):
                return
            # DBSaved already bounds live play to 0-1 new items per tick,
            # but a bootstrap replay of historical journals can mature many
            # species to Complete in one burst -- one commit for all of
            # them instead of one per species (save_exobiology auto-commits
            # internally).
            with self.repo.db.deferred_commit():
                for rec in (self.state.exo or {}).values():
                    if not isinstance(rec, dict) or not rec.get("Complete"):
                        continue
                    if rec.get("DBSaved"):
                        continue
                    body_name = rec.get("BodyName") or ""
                    genus     = rec.get("Genus") or ""
                    species   = rec.get("Species") or ""
                    variant   = rec.get("Variant") or ""
                    samples   = int(rec.get("Samples") or 3)
                    if not (body_name and genus and species and variant):
                        continue
                    self.repo.save_exobiology(
                        system_address=sys_addr,
                        body_name=body_name,
                        genus=genus,
                        species=species,
                        variant=variant,
                        samples=samples,
                    )
                    rec["DBSaved"] = True
        except Exception:
            log.exception("Completed exobiology not saved")

    def _save_session_ledger(self):
        try:
            self.session_ledger.save(
                {
                    "combat_unsold_total": int(getattr(self.state, "combat_unsold_total", 0) or 0),
                    "exploration_unsold_total_est": int(getattr(self.state, "exploration_unsold_total_est", 0) or 0),
                    "exobiology_unsold_total_est": int(getattr(self.state, "exobiology_unsold_total_est", 0) or 0),
                }
            )
        except Exception:
            log.exception("Session ledger not saved")

    def _save_faction_snapshots(self, event_timestamp: str = ""):
        system_address = getattr(self.state, "system_address", None)
        factions = getattr(self.state, "factions", None) or []
        if not isinstance(system_address, int) or not factions:
            return

        controlling = (getattr(self.state, "controlling_faction", None) or "").strip()
        today = utc_today().isoformat()
        try:
            # Two auto-committing execute() calls per faction (upsert +
            # 30-day-retention delete, see save_faction_snapshot) -- one
            # commit for the whole system's faction list instead.
            with self.repo.db.deferred_commit():
                for f in factions:
                    if not isinstance(f, dict):
                        continue
                    is_controlling = bool(controlling) and f.get("Name") == controlling
                    self.repo.save_faction_snapshot(
                        system_address, f, today, is_controlling, event_timestamp, "journal",
                    )
        except Exception:
            log.exception("Failed to save faction snapshots")
            return

        # Zero-lag push to the Faction Expansion tracker, if it's open and
        # tracking this exact system -- otherwise it wouldn't repaint this
        # fresher-than-EDSM data until its own next refresh cycle (up to
        # 2 minutes later on the auto-refresh timer). Cheap: just tells it
        # to re-read what was already just written, no new network fetch.
        try:
            self.player_faction_panel.notify_faction_snapshot_saved(system_address)
        except Exception:
            log.exception("Failed to notify Faction Expansion tracker of a live snapshot")

    def _save_system_powerplay_snapshot(self) -> None:
        """PowerplayState/PowerplayStateReinforcement/PowerplayStateUndermining/
        PowerplayStateControlProgress only ever arrive on Location/FSDJump,
        and previously only lived in self.state -- gone the instant the
        player left the system. Persisting the last actual reading lets the
        Faction Expansion tracker show real PowerPlay numbers for any
        visited system, distinct from Frontier's separate CSV control-vote
        feed (fdev_powerplay.py), which measures a different weekly pool."""
        system_address = getattr(self.state, "system_address", None)
        pp_state = getattr(self.state, "system_powerplay_state", None)
        if not isinstance(system_address, int) or not pp_state:
            return
        try:
            self.repo.save_system_powerplay_snapshot(
                system_address=system_address,
                system_name=getattr(self.state, "system", None) or "",
                pp_state=pp_state,
                control_progress=getattr(self.state, "system_powerplay_control_progress", None),
                reinforcement=getattr(self.state, "system_powerplay_reinforcement", None),
                undermining=getattr(self.state, "system_powerplay_undermining", None),
                controlling_power=getattr(self.state, "system_controlling_power", None),
                powers=getattr(self.state, "system_powers", None) or [],
                data_timestamp=getattr(self.state, "factions_timestamp", "") or "",
                conflict_progress=getattr(self.state, "system_powerplay_conflict_progress", None) or {},
            )
            if getattr(self.state, "system_powerplay_conflict_progress", None):
                self.repo.record_pp_progress(system_address, self.state.system_powerplay_conflict_progress,
                                             getattr(self.state, "factions_timestamp", "") or "", "journal")
            self.repo.record_pp_control(
                system_address, getattr(self.state, "factions_timestamp", "") or "", pp_state,
                getattr(self.state, "system_powerplay_reinforcement", None),
                getattr(self.state, "system_powerplay_undermining", None),
                getattr(self.state, "system_powerplay_control_progress", None), "journal")
        except Exception:
            log.exception("Failed to save PowerPlay snapshot")

    def _pp_watched(self, id64) -> bool:
        """See bgs_tasks.pp_watch (refreshed every
        60 s) -- EDDN reports PowerPlay readings galaxy-wide."""
        now = time.monotonic()
        if now - getattr(self, "_pp_watch_at", -1e9) > 60:
            try:
                self._pp_watch = pp_watch(self.repo, (getattr(self.state, "pp_power", None) or "").strip(),
                                          self.edsm_powerplay)
            except Exception:
                log.exception("Failed to load PowerPlay watch list")
                self._pp_watch = set()
            self._pp_watch_at = now
        return id64 in self._pp_watch

    def _on_eddn_control(self, id64, reading: dict, timestamp: str) -> None:
        if self._pp_watched(id64):
            try:
                self.repo.record_pp_control(id64, timestamp, reading.get("state"), reading.get("reinforcement"),
                                            reading.get("undermining"), reading.get("control"), "eddn")
            except Exception:
                log.exception("Failed to record EDDN reinforcement/undermining")

    def _on_eddn_conflict_progress(self, id64, progress: dict, timestamp: str) -> None:
        if self._pp_watched(id64):
            try:
                self.repo.record_pp_progress(id64, progress, timestamp, "eddn")
            except Exception:
                log.exception("Failed to record EDDN acquisition progress")

    def _save_system_coords_from_state(self, system_name: str, timestamp: str) -> None:
        """system_coords is fed live only by the EDDN listener's
        on_coords_seen path -- own-journal BGS/RES saves need to write it
        too, or a system captured purely from the player's own journal
        never becomes searchable via search_bgs_status_near/
        search_res_sites_near (both INNER JOIN system_coords)."""
        x = getattr(self.state, "system_x", None)
        y = getattr(self.state, "system_y", None)
        z = getattr(self.state, "system_z", None)
        if not (isinstance(x, (int, float)) and isinstance(y, (int, float)) and isinstance(z, (int, float))):
            return
        from datetime import datetime, timezone
        last_seen = timestamp or datetime.now(timezone.utc).isoformat()
        try:
            self.repo.save_system_coords_batch([(system_name, x, y, z, last_seen)])
        except Exception:
            log.exception("Failed to save system coords")

    def _save_system_bgs_status(self):
        system_address = getattr(self.state, "system_address", None)
        if not isinstance(system_address, int):
            return
        system_name = getattr(self.state, "system", None) or ""
        factions = getattr(self.state, "factions", None) or []
        conflicts = getattr(self.state, "system_conflicts", None) or []
        timestamp = getattr(self.state, "factions_timestamp", "") or ""
        try:
            self.repo.save_system_bgs_status(
                system_address, system_name, conflicts, factions, timestamp, "journal",
            )
        except Exception:
            log.exception("Failed to save system BGS status")
            return
        self._save_system_coords_from_state(system_name, timestamp)

    def _save_system_res_tiers(self, event_timestamp: str = ""):
        system_address = getattr(self.state, "system_address", None)
        if not isinstance(system_address, int):
            return
        system_name = getattr(self.state, "system", None) or ""
        signals = getattr(self.state, "system_signals", None) or []
        tiers = [s.get("Tier") for s in signals if isinstance(s, dict) and s.get("Category") == "RES" and s.get("Tier")]
        try:
            self.repo.save_system_res_tiers(
                system_address, system_name, tiers, event_timestamp, "journal",
            )
        except Exception:
            log.exception("Failed to save system RES tiers")
            return
        self._save_system_coords_from_state(system_name, event_timestamp)

    def _save_ring_data(self):
        """
        rings accumulates every ring scanned this session in the system --
        re-saving all of them on every Scan/SAASignalsFound/SAAScanComplete
        event is O(n^2) across a scan burst (each auto-commits via
        Database.execute()). _ring_last_seen skips a ring whose signature
        hasn't changed since the last time it was saved.
        """
        system_address = getattr(self.state, "system_address", None)
        rings = getattr(self.state, "rings", None) or {}
        if not isinstance(system_address, int) or not rings:
            return
        try:
            with self.repo.db.deferred_commit():
                for ring_name, rec in rings.items():
                    if not isinstance(rec, dict) or rec.get("system_address") != system_address:
                        continue
                    key = (system_address, ring_name)
                    signature = (
                        rec.get("parent_body"), rec.get("ring_class"), rec.get("distance_ls"),
                        bool(rec.get("scanned")), rec.get("hotspots"),
                    )
                    if self._ring_last_seen.get(key) == signature:
                        continue
                    self._ring_last_seen[key] = signature
                    self.repo.save_ring(
                        system_address=system_address,
                        ring_name=ring_name,
                        parent_body=rec.get("parent_body"),
                        ring_class=rec.get("ring_class") or "",
                        distance_ls=rec.get("distance_ls"),
                        scanned=bool(rec.get("scanned")),
                        hotspots=rec.get("hotspots") or None,
                    )
        except Exception:
            log.exception("Failed to save ring data")

    def _save_body_data(self):
        """
        Personally-scanned bodies were never written to the local DB during
        live play -- only journal_importer.py's one-time startup backfill
        ever called repo.save_body(), so any body scanned this session was
        lost the moment you left and returned to the system (confirmed
        live: resolved_body_ids dropped from 27/27 to 1/27 on a same-session
        revisit, no reload involved -- system_data_loader's DB restore found
        nothing to restore). Only bodies we actually scanned (a real
        BodyID) are saved -- Spansh-backfilled entries have BodyID None and
        are already covered by save_spansh_body elsewhere.
        """
        system_address = getattr(self.state, "system_address", None)
        bodies = getattr(self.state, "bodies", None) or {}
        if not isinstance(system_address, int) or not bodies:
            return
        # bodies accumulates every body scanned this session in the system
        # -- re-saving all of them on every Scan/SAASignalsFound/
        # SAAScanComplete event is O(n^2) across a scan burst (each
        # auto-commits via Database.execute()). _body_last_seen skips a
        # body whose full field signature hasn't changed since last saved.
        with self.repo.db.deferred_commit():
            for body_name, rec in bodies.items():
                if not isinstance(rec, dict):
                    continue
                body_id = rec.get("BodyID")
                planet_class = rec.get("PlanetClass")
                if not isinstance(body_id, int) or not isinstance(planet_class, str) or not planet_class:
                    continue
                try:
                    materials = rec.get("Materials")
                    materials_json = json.dumps(materials) if isinstance(materials, dict) and materials else None
                    atmo_comp = rec.get("AtmosphereComposition")
                    atmo_comp_json = json.dumps(atmo_comp) if isinstance(atmo_comp, list) and atmo_comp else None
                    comp = rec.get("Composition")
                    comp_json = json.dumps(comp) if isinstance(comp, dict) and comp else None
                    tidal_lock = rec.get("TidalLock")
                    first_discovered = rec.get("FirstDiscovered")

                    terraformable = int(bool(rec.get("Terraformable")))
                    landable = rec.get("Landable")
                    was_mapped = int(bool(rec.get("WasMapped")))
                    dss_mapped = int(bool(rec.get("DSSMapped")))
                    estimated_value = rec.get("EstimatedValue")
                    distance_ls = rec.get("DistanceLS")
                    volcanism = rec.get("Volcanism") or None
                    mass_em = rec.get("MassEM")
                    radius = rec.get("Radius")
                    surface_gravity = rec.get("SurfaceGravity")
                    surface_temperature = rec.get("SurfaceTemperature")
                    surface_pressure = rec.get("SurfacePressure")
                    atmosphere_type = rec.get("AtmosphereType") or None
                    atmosphere = rec.get("Atmosphere") or None
                    tidal_lock_val = int(bool(tidal_lock)) if tidal_lock is not None else None
                    first_discovered_val = int(bool(first_discovered)) if first_discovered is not None else None
                    was_footfalled = int(bool(rec.get("WasFootfalled")))

                    key = (system_address, body_id)
                    signature = (
                        planet_class, terraformable, landable, was_mapped, dss_mapped,
                        estimated_value, distance_ls, volcanism, materials_json, mass_em,
                        radius, surface_gravity, surface_temperature, surface_pressure,
                        atmosphere_type, atmosphere, atmo_comp_json, comp_json,
                        tidal_lock_val, first_discovered_val, was_footfalled,
                    )
                    if self._body_last_seen.get(key) == signature:
                        continue
                    self._body_last_seen[key] = signature

                    self.repo.save_body(
                        system_address=system_address,
                        body_id=body_id,
                        body_name=body_name,
                        planet_class=planet_class,
                        terraformable=terraformable,
                        landable=landable,
                        was_mapped=was_mapped,
                        dss_mapped=dss_mapped,
                        estimated_value=estimated_value,
                        distance_ls=distance_ls,
                        volcanism=volcanism,
                        materials=materials_json,
                        mass_em=mass_em,
                        radius=radius,
                        surface_gravity=surface_gravity,
                        surface_temperature=surface_temperature,
                        surface_pressure=surface_pressure,
                        atmosphere_type=atmosphere_type,
                        atmosphere=atmosphere,
                        atmosphere_composition=atmo_comp_json,
                        composition=comp_json,
                        tidal_lock=tidal_lock_val,
                        first_discovered=first_discovered_val,
                        was_footfalled=was_footfalled,
                    )
                except Exception:
                    log.exception("Failed to save body data for %s", body_name)

    def _save_resolved_bodies(self):
        """
        resolved_body_ids includes stars (via a real Scan/AutoScan event),
        which have no PlanetClass and so are never covered by
        _save_body_data()/repo.save_body() (that table is planet-data-
        shaped). Without this, a star's resolved status reverts to
        unresolved on any reload or revisit -- confirmed as the remaining
        gap after fixing planets. Rings/belt clusters don't need this: the
        live Scan handler already excludes them from resolved_body_ids
        entirely (they're not counted toward system_body_count either).
        """
        system_address = getattr(self.state, "system_address", None)
        resolved = getattr(self.state, "resolved_body_ids", None) or set()
        if not isinstance(system_address, int) or not resolved:
            return
        # resolved_body_ids accumulates every resolved body this session --
        # re-saving all of them on every event is O(n^2) across a scan
        # burst. "Resolved" is a permanent one-time fact, so a plain
        # presence set (not a signature) is enough to skip an already-saved id.
        with self.repo.db.deferred_commit():
            for body_id in resolved:
                if not isinstance(body_id, int):
                    continue
                key = (system_address, body_id)
                if key in self._resolved_body_saved:
                    continue
                try:
                    self.repo.save_resolved_body(system_address, body_id)
                    self._resolved_body_saved.add(key)
                except Exception:
                    log.exception("Failed to save resolved body %s", body_id)

    def _save_codex_entries(self):
        """
        Notable Stellar Phenomena Codex confirmations (Complete=True,
        IsPhenomena=True -- see event_engine.py's CodexEntry handler) have
        no body of their own to key off ("Space"), so they can't go through
        _save_exobiology_to_db()'s body_name-keyed table the way a real
        DSS'd organism does. codex_entries is body_id-keyed and already
        existed for this (previously unused by any live code path) --
        without this, a phenomena confirmation reverts to an unscanned
        "0/3" Codex hint on the next revisit.
        """
        system_address = getattr(self.state, "system_address", None)
        exo = getattr(self.state, "exo", None) or {}
        if not isinstance(system_address, int) or not exo:
            return
        # exo accumulates every codex-scanned record this session -- re-
        # saving all of them on every CodexEntry event is O(n^2) across a
        # burst. _codex_entry_last_seen skips a record whose signature
        # hasn't changed since last saved.
        with self.repo.db.deferred_commit():
            for rec in exo.values():
                if not isinstance(rec, dict) or (rec.get("LastScanType") or "").upper() != "CODEX":
                    continue
                body_id = rec.get("BodyID")
                genus = rec.get("Genus")
                species = rec.get("Species") or rec.get("CodexName") or ""
                variant = rec.get("Variant") or ""
                if not isinstance(body_id, int) or not genus or not species or not variant:
                    continue
                key = (system_address, body_id, genus, species, variant)
                base_value = rec.get("BaseValue") if isinstance(rec.get("BaseValue"), int) else None
                is_phenomena = int(bool(rec.get("IsPhenomena")))
                signature = (rec.get("CodexEntryID"), base_value, is_phenomena)
                if self._codex_entry_last_seen.get(key) == signature:
                    continue
                self._codex_entry_last_seen[key] = signature
                try:
                    self.repo.save_codex_entry(
                        system_address=system_address,
                        body_id=body_id,
                        genus=genus,
                        species=species,
                        variant=variant,
                        codex_entry_id=rec.get("CodexEntryID"),
                        codex_name=rec.get("CodexName"),
                        base_value=base_value,
                        is_phenomena=is_phenomena,
                    )
                except Exception:
                    log.exception("Failed to save codex entry for genus %s", genus)

    def _load_persisted_rings(self, system_address: int) -> None:
        """
        Backfills state.rings from previously-persisted scan data on arrival
        — so a ring scanned in an earlier session shows up immediately, not
        only after re-scanning it this session. Never overwrites a ring
        already known in-memory (e.g. from a bootstrap tail-replay of this
        same journal file moments earlier).
        """
        try:
            for rec in self.repo.get_rings_for_system(system_address):
                ring_name = rec.get("ring_name")
                if not ring_name or ring_name in self.state.rings:
                    continue
                # Older sessions could persist asteroid Belts alongside real
                # rings before that got filtered at the source -- skip any
                # stale Belt rows already sitting in the local DB.
                if not RING_NAME_RE.match(ring_name):
                    continue
                self.state.rings[ring_name] = {
                    "system_address": system_address,
                    "parent_body": rec.get("parent_body"),
                    "ring_class": rec.get("ring_class") or "",
                    "distance_ls": rec.get("distance_ls"),
                    "scanned": bool(rec.get("scanned")),
                    "hotspots": rec.get("hotspots") or [],
                }
        except Exception:
            log.exception("Failed to load persisted ring data for system_address=%s", system_address)

    def _save_station_info(self, evt: dict):
        """
        Ground-truth landing pad data from our own Docked event — the most
        reliable source, better than EDDN's stationType heuristic. Fires
        for every station we personally dock at, not just ones we trade at.
        """
        info = extract_station_info(evt)
        if not info:
            return
        try:
            self.repo.save_station_info(
                market_id=info["market_id"],
                station_name=info["station_name"],
                system_name=info["system_name"],
                station_type=info["station_type"],
                pads_small=info["pads_small"],
                pads_medium=info["pads_medium"],
                pads_large=info["pads_large"],
                last_visited=info["timestamp"],
                station_services=info["station_services"],
                station_faction=info["station_faction"],
            )
        except Exception:
            log.exception("Failed to save station info")

    def _save_colonisation_depot(self, evt: dict) -> bool:
        """
        ColonisationConstructionDepot only fires in our own journal when we
        personally dock at the depot and open its contribution screen — no
        EDDN schema exists for this (confirmed against EDCD/EDDN's schema
        repo), so it can't be crowdsourced like market/station data. The
        event itself carries no system/station name, only MarketID — pulled
        from current state instead, same as the Market event's own handling.

        Frontier fires this event every 15 seconds while docked regardless
        of whether anything actually changed -- a dedup guard against the
        last-seen (progress, resources) signature per MarketID skips the DB
        write (and tells the caller to skip the panel refresh) on a repeat
        tick with nothing new to show. Returns True if something changed
        (and was saved), False if this was a no-op repeat.
        """
        market_id = evt.get("MarketID")
        if not isinstance(market_id, int):
            return False
        system_name = getattr(self.state, "system", None) or ""
        # The Docked station first: the depot screen doesn't write Market.json.
        station_name = (getattr(self.state, "station_name", None)
                        or getattr(self.state, "current_market_station", None) or "")
        if not system_name or not station_name:
            return False
        system_address = getattr(self.state, "system_address", None)

        resources = []
        for r in (evt.get("ResourcesRequired") or []):
            if not isinstance(r, dict):
                continue
            resources.append({
                "name": r.get("Name_Localised") or r.get("Name") or "",
                "required": r.get("RequiredAmount"),
                "provided": r.get("ProvidedAmount"),
                "payment": r.get("Payment"),
            })

        progress = evt.get("ConstructionProgress")
        complete = bool(evt.get("ConstructionComplete"))
        resources_json = json.dumps(resources)
        # The planet a surface site stands on (Status.json): the build plan links the site to its step by body.
        body_name = (getattr(self.state, "surface_body_name", None)
                     if getattr(self.state, "station_type", None) == "PlanetaryConstructionDepot" else None)
        signature = (progress, complete, resources_json, body_name)
        if self._colonisation_depot_last_seen.get(market_id) == signature:
            return False
        self._colonisation_depot_last_seen[market_id] = signature

        from datetime import datetime, timezone
        try:
            is_new = self.repo.save_colonisation_depot_visit(
                market_id=market_id,
                system_address=system_address,
                system_name=system_name,
                station_name=station_name,
                progress=progress,
                complete=complete,
                resources_json=resources_json,
                timestamp=evt.get("timestamp") or datetime.now(timezone.utc).isoformat(),
                body_name=body_name,
            )
            if is_new:
                # First time we've ever seen this market_id -- no manual
                # "Add" step needed at all, this happens automatically on
                # dock; the callout exists so that's obvious in the moment
                # instead of a silent DB write the player has no reason to
                # go looking for.
                self.tts.speak(
                    f"New colonisation site tracked: {station_name} in {system_name}.",
                    priority=4, volume_scale=self._feedback_tts_scale(),
                )
        except Exception:
            log.exception("Failed to save colonisation depot data")
        return True

    def _record_faction_mission_completion(self, evt: dict) -> None:
        """FactionEffects carries every faction this mission actually moved,
        each with its own SystemAddress (the issuing/primary faction's bump
        usually lands in the current system, but a secondary/target
        faction's bump can land in a different system entirely -- e.g. its
        destination) and an Influence string whose length is Frontier's own
        qualitative "+" to "+++++" tier (no exact point value is ever
        exposed). Same split BGS-Tally uses: the effect whose Faction
        matches the mission's own evt['Faction'] (the issuer) is primary,
        everything else is secondary. Reading straight from this event
        instead of pre-capturing from active_missions at MissionAccepted
        removes the old pop-before-read race entirely.

        Not every mission moves a faction's influence at all -- a pure
        cargo/passenger/data-hand-in mission can complete with FactionEffects
        entirely empty (or present but with no Influence array), which
        otherwise means it never gets recorded anywhere. Guaranteed here:
        if no is_primary row got written from FactionEffects, one is still
        written for the issuing faction at the player's current system,
        with influence_tier=None -- "no BGS impact" is a fact worth keeping,
        not the same as "never happened"."""
        issuing_faction = evt.get("Faction")
        effects = evt.get("FactionEffects")
        from datetime import datetime, timezone
        completed_at = evt.get("timestamp") or datetime.now(timezone.utc).isoformat()

        # "Mission_Courier_Boom_name" -> "Courier Boom",
        # "Mission_AltruismCredits_name" -> "Altruism Credits" -- same for
        # every row of this mission regardless of which faction it
        # affected, so computed once rather than per-effect. The camelCase
        # split handles internal names with no underscore between words
        # at all (confirmed live 2026-09-25: "AltruismCredits" rendered
        # as one unbroken word without it).
        from persistence.repository import clean_mission_type

        mission_type = clean_mission_type(evt.get("Name"))

        reward = evt.get("Reward")
        reward = reward if isinstance(reward, int) else None
        mission_id = evt.get("MissionID") if isinstance(evt.get("MissionID"), int) else None

        notified_systems: set = set()
        wrote_primary = False
        if isinstance(effects, list):
            for effect in effects:
                if not isinstance(effect, dict):
                    continue
                faction_name = effect.get("Faction")
                if not (isinstance(faction_name, str) and faction_name):
                    # Game bug: some effects carry a blank faction name (15
                    # real cases, mostly DownBad on salvage missions). Same
                    # fallback as BGS-Tally: the TargetFaction from when the
                    # mission was accepted -- only sometimes recorded.
                    faction_name = getattr(self, "_completing_mission_target", None)
                    if not (isinstance(faction_name, str) and faction_name):
                        continue
                influence = effect.get("Influence")
                if not isinstance(influence, list):
                    continue
                is_primary = faction_name == issuing_faction
                for inf in influence:
                    if not isinstance(inf, dict):
                        continue
                    system_address = inf.get("SystemAddress")
                    if not isinstance(system_address, int):
                        continue
                    tier = inf.get("Influence")
                    trend = inf.get("Trend")
                    try:
                        self.repo.record_faction_mission_completion(
                            system_address=system_address,
                            faction_name=faction_name,
                            completed_at=completed_at,
                            influence_tier=tier if isinstance(tier, str) else None,
                            is_primary=is_primary,
                            mission_type=mission_type,
                            reward=reward,
                            trend=trend if isinstance(trend, str) else None,
                            mission_id=mission_id,
                        )
                    except Exception:
                        log.exception("Failed to record faction mission completion")
                        continue
                    notified_systems.add(system_address)
                    if is_primary:
                        wrote_primary = True

        if not wrote_primary:
            current_system_address = getattr(self.state, "system_address", None)
            if isinstance(issuing_faction, str) and issuing_faction and isinstance(current_system_address, int):
                try:
                    self.repo.record_faction_mission_completion(
                        system_address=current_system_address,
                        faction_name=issuing_faction,
                        completed_at=completed_at,
                        influence_tier=None,
                        is_primary=True,
                        mission_type=mission_type,
                        reward=reward,
                        mission_id=mission_id,
                    )
                    notified_systems.add(current_system_address)
                except Exception:
                    log.exception("Failed to record faction mission completion (no-BGS-impact fallback)")

        # Same zero-lag push as notify_faction_snapshot_saved -- without
        # this, the mission counter only repainted on the tracker's own
        # next refresh cycle (up to 2 minutes) even though the DB write
        # itself already happened instantly. Confirmed live 2026-09-24:
        # reported as "mission completion tracker doesn't update".
        for system_address in notified_systems:
            try:
                self.player_faction_panel.notify_faction_mission_completed(system_address)
            except Exception:
                log.exception("Failed to notify Faction Expansion tracker of a mission completion")

    def _record_faction_redeem_voucher(self, evt: dict) -> None:
        """BGS credit for combat bonds and bounties lands at cash-in, not at
        kill time, and only for a faction present in the system where
        they're cashed in -- which also drops the non-minor-faction names
        real journals carry here (a power name, "PilotsFederation", blank
        at an Interstellar Factors broker). Bounty vouchers can credit
        several factions in one transaction (Factions list)."""
        vtype = evt.get("Type")
        if vtype == "CombatBond":
            credits = [(evt.get("Faction"), evt.get("Amount"))]
        elif vtype == "bounty":
            credits = [(f.get("Faction"), f.get("Amount")) for f in (evt.get("Factions") or []) if isinstance(f, dict)]
        else:
            return
        system_address = getattr(self.state, "system_address", None)
        present = {f.get("Name") for f in (getattr(self.state, "factions", None) or []) if isinstance(f, dict)}
        credits = [(n, a) for n, a in credits if n and n in present and isinstance(a, int)]
        if not credits or not isinstance(system_address, int):
            return
        from datetime import datetime, timezone
        at = evt.get("timestamp") or datetime.now(timezone.utc).isoformat()
        try:
            self.repo.save_system_name_if_missing(system_address, getattr(self.state, "system", None) or "")
            for faction_name, amount in credits:
                if vtype == "CombatBond":
                    self.repo.record_faction_combat_bond(
                        system_address=system_address, faction_name=faction_name, reward=amount, earned_at=at,
                    )
                else:
                    self.repo.record_faction_bounty(
                        system_address=system_address, faction_name=faction_name, amount=amount, redeemed_at=at,
                    )
        except Exception:
            log.exception("Failed to record redeemed voucher")

    def _record_powerplay_merits(self, evt: dict) -> None:
        system_address = getattr(self.state, "system_address", None)
        merits = evt.get("MeritsGained")
        if not (isinstance(system_address, int) and isinstance(merits, int) and merits > 0):
            return
        from datetime import datetime, timezone
        try:
            self.repo.record_powerplay_merits(
                system_address, evt.get("Power"), merits,
                evt.get("timestamp") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
        except Exception:
            log.exception("Failed to record PowerPlay merits")

    @staticmethod
    def _bgs_reading_key(factions, conflicts) -> tuple:
        """What a BGS update changes: each faction's influence and states, and the
        conflicts with their days won."""
        names = lambda lst: tuple(sorted(s.get("State", "") for s in (lst or []) if isinstance(s, dict)))
        fac = tuple(sorted((f.get("Name"), round(float(f.get("Influence") or 0), 4), f.get("FactionState"),
                            names(f.get("ActiveStates")), names(f.get("PendingStates")))
                           for f in factions if isinstance(f, dict)))
        con = tuple(sorted((c.get("WarType"), c.get("Status"),
                            (c.get("Faction1") or {}).get("Name"), (c.get("Faction1") or {}).get("WonDays"),
                            (c.get("Faction2") or {}).get("Name"), (c.get("Faction2") or {}).get("WonDays"))
                           for c in conflicts if isinstance(c, dict)))
        return fac, con

    def _on_eddn_current_system(self, system_address, system_name, sighting, _is_controlling, timestamp) -> None:
        """Another player's EDDN upload of the system we're in: when it's newer than
        our own reading and shows a change, the BGS update (tick) has reached the
        system -- refresh the current-system view without waiting for our next jump.
        Same rule as system ticks (edc.core.system_ticks): a change counts once a
        second reading agrees, since stale uploads can show old values."""
        if system_address != getattr(self.state, "system_address", None) or not isinstance(sighting, dict):
            return
        factions = [f for f in (sighting.get("SystemFactions") or []) if isinstance(f, dict) and f.get("Name")]
        conflicts = sighting.get("SystemConflicts") or []
        ts = str(timestamp or "")
        if not factions or ts <= str(getattr(self.state, "factions_timestamp", "") or ""):
            return
        key = self._bgs_reading_key(factions, conflicts)
        if key == self._bgs_reading_key(getattr(self.state, "factions", None) or [],
                                        getattr(self.state, "system_conflicts", None) or []):
            self._eddn_pending_reading = None
            return
        pending = self._eddn_pending_reading
        if not pending or pending[0] != key or pending[1] == ts:
            self._eddn_pending_reading = (key, ts)
            return
        self._eddn_pending_reading = None
        # EDDN strips the player's own fields (SquadronFaction, MyReputation): keep ours
        old = {f.get("Name"): f for f in (getattr(self.state, "factions", None) or []) if isinstance(f, dict)}
        for f in factions:
            for k in ("SquadronFaction", "MyReputation"):
                if k in (old.get(f["Name"]) or {}) and k not in f:
                    f[k] = old[f["Name"]][k]
        self.state.factions = factions
        self.state.system_conflicts = conflicts
        self.state.factions_timestamp = ts
        msg = f"BGS update: the tick has reached {system_name} (other players' EDDN uploads, {ts[11:16]} UTC)"
        log.info(msg)
        self._append(msg)
        self._schedule_hud_refresh()
        self._refresh_player_faction()

    def _record_faction_cz_kill(self, evt: dict) -> None:
        """state.last_cz_credit is a one-shot signal set by
        event_engine.py's _credit_cz_kill only when THIS FactionKillBond
        just confirmed a new CZ kill (None otherwise -- e.g. a plain
        combat bond outside any pending-CZ window)."""
        credit = getattr(self.state, "last_cz_credit", None)
        system_address = getattr(self.state, "system_address", None)
        if not (isinstance(credit, dict) and isinstance(system_address, int)):
            return
        from datetime import datetime, timezone
        try:
            self.repo.save_system_name_if_missing(system_address, getattr(self.state, "system", None) or "")
            self.repo.record_faction_cz_kill(
                system_address=system_address, faction_name=credit["faction_name"],
                zone_type=credit["zone_type"], size=credit["size"],
                earned_at=evt.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            )
        except Exception:
            log.exception("Failed to record faction CZ kill")

    def _record_failed_mission(self, evt: dict) -> None:
        """A failed mission costs its giver influence in the system it was
        accepted in (SINC Complete BGS Guide 2024, about -1 INF) -- the Hinder
        task counts them. Abandoned ones are counted apart: their BGS effect is
        unverified, so the card shows them next to the influence trend.
        Missions accepted before the app started have no recorded system and
        are skipped."""
        rec = (getattr(self.state, "active_missions", None) or {}).get(evt.get("MissionID")) or {}
        faction, system_address = rec.get("faction"), rec.get("system_address")
        if not (isinstance(faction, str) and faction and isinstance(system_address, int)):
            return
        try:
            self.repo.record_faction_trade_sold(system_address=system_address, faction_name=faction,
                                                kind="mission_failed" if evt.get("event") == "MissionFailed"
                                                else "mission_abandoned", value=1, sold_at=evt.get("timestamp") or "")
        except Exception:
            log.exception("Failed to record failed mission")

    def _record_faction_trade_sold(self, evt: dict) -> None:
        """Commodity (MarketSell), exploration data (SellExplorationData/
        MultiSellExplorationData), and exobiology (SellOrganicData) sales
        credit the docked station's owning faction -- which can differ from
        the system's controlling faction. Fleet carriers carry no BGS
        weight, so sales there are skipped. Commodity value is profit
        (sale minus the game's own AvgPricePaid cost basis), the figure
        BGS trade influence is based on."""
        name = evt.get("event")
        faction_name = getattr(self.state, "station_faction", None)
        system_address = getattr(self.state, "system_address", None)
        if getattr(self.state, "station_type", None) == "FleetCarrier":
            return
        if not (isinstance(faction_name, str) and faction_name and isinstance(system_address, int)):
            return

        if name == "MarketBuy":
            # Buying counts too: high-supply purchases help the station owner
            # (SINC Complete BGS Guide 2024 p33; BGS-Tally tracks buys as well).
            value = evt.get("TotalCost")
            kind = "purchase"
        elif name == "MarketSell":
            value = evt.get("TotalSale")
            avg_paid = evt.get("AvgPricePaid")
            count = evt.get("Count")
            if evt.get("BlackMarket"):
                # Smuggling hurts the station owner (SINC Complete BGS Guide 2024,
                # "Reducing influence" p36-39); counted in tonnes.
                value, kind = count, "smuggling"
            else:
                # Cargo never bought (mined, mission reward) has AvgPricePaid 0 and
                # doesn't count as BGS trade (SINC Complete BGS Guide 2024, p37).
                if not (isinstance(avg_paid, (int, float)) and avg_paid > 0):
                    return
                if isinstance(value, int) and isinstance(count, int):
                    value = int(value - avg_paid * count)
                kind = "commodity"
                # A sale at a loss hurts the owner rather than helping: kept apart
                # from profit (as a positive amount) instead of netting against it.
                if isinstance(value, int) and value < 0:
                    value, kind = -value, "loss"
        elif name == "MultiSellExplorationData":
            value = evt.get("TotalEarnings")
            if not isinstance(value, int):
                base = evt.get("BaseValue") or 0
                bonus = evt.get("Bonus") or 0
                value = base + bonus if isinstance(base, int) and isinstance(bonus, int) else None
            kind = "exploration"
        elif name == "SellExplorationData":
            base = evt.get("BaseValue")
            bonus = evt.get("Bonus")
            value = base + bonus if isinstance(base, int) and isinstance(bonus, int) else None
            kind = "exploration"
        elif name == "SellOrganicData":
            bio_data = evt.get("BioData")
            value = None
            if isinstance(bio_data, list):
                value = sum(
                    (item.get("Value") or 0) + (item.get("Bonus") or 0)
                    for item in bio_data if isinstance(item, dict)
                )
            kind = "exobiology"
        else:
            return

        if not isinstance(value, int):
            return

        from datetime import datetime, timezone
        try:
            self.repo.save_system_name_if_missing(system_address, getattr(self.state, "system", None) or "")
            self.repo.record_faction_trade_sold(
                system_address=system_address, faction_name=faction_name, kind=kind, value=value,
                sold_at=evt.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            )
        except Exception:
            log.exception("Failed to record faction trade sold")

    def _on_market_destination_selected(self, system_name: str, station_name: str, commodity: str, mode: str):
        """
        Market tab — clicking a Station/System cell in the results table
        pins that destination (persisted to disk so a crash/restart shows
        it again) until Docked at that exact station clears it.
        """
        self._pinned_destination = {
            "system_name": system_name,
            "station_name": station_name,
            "commodity": commodity,
            "mode": mode,
        }
        self.market_destination_store.save(system_name, station_name, commodity, mode)
        self._refresh_pinned_destination_display()

    def _maybe_clear_pinned_destination(self, docked_station_name):
        if not self._pinned_destination or not isinstance(docked_station_name, str):
            return
        if docked_station_name.strip().lower() != self._pinned_destination["station_name"].strip().lower():
            return
        self._pinned_destination = None
        self.market_destination_store.clear()
        self._refresh_pinned_destination_display()

    def _on_pinned_destination_dismissed(self):
        # "Mark Reached" link on the Overview banner — manual clear for
        # when Docked-matching won't fire (changed plans, docked elsewhere,
        # or just want to reset it without actually flying there).
        if not self._pinned_destination:
            return
        self._pinned_destination = None
        self.market_destination_store.clear()
        self._refresh_pinned_destination_display()

    def _refresh_pinned_destination_display(self):
        try:
            self.overview_panel.set_pinned_destination(self._pinned_destination)
        except Exception:
            log.exception("Failed to update pinned destination display")

    def _seed_commodity_names_from_market_json(self):
        """
        Market.json persists on disk from whenever the commodity screen was
        last opened — possibly a previous session, at a station we're no
        longer docked at. Read it once at startup just to seed the
        autocomplete name list; deliberately does NOT touch
        state.current_market_* (that has "currently docked here" meaning
        elsewhere, e.g. Trade Opportunities, and this data may be stale).
        """
        journal_dir = getattr(self.cfg, "journal_dir", None)
        if not journal_dir:
            return
        market_path = Path(journal_dir) / "Market.json"
        try:
            if not market_path.exists():
                return
            data = json.loads(market_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            log.exception("Failed to read Market.json for commodity name seeding")
            return
        if not isinstance(data, dict):
            return
        name_pairs = []
        for it in (data.get("Items") or []):
            if not isinstance(it, dict):
                continue
            name = it.get("Name_Localised") or it.get("Name") or ""
            if not name:
                continue
            name_pairs.append((normalize_commodity_name(name), name))
        try:
            self.repo.save_commodity_names_batch(name_pairs)
        except Exception:
            log.exception("Failed to seed commodity display names")

    def _load_current_market(self):
        """
        Reads Market.json (written by the game alongside the journal
        whenever the commodity screen is opened) into state.current_market_*.
        Returns the raw parsed dict (or None) so callers needing more than
        the UI-shaped state -- e.g. EDDN commodity publishing, which needs
        fields like MeanPrice/StockBracket/DemandBracket this method
        doesn't keep -- can reuse the same read instead of re-parsing the
        file themselves.
        """
        journal_dir = getattr(self.cfg, "journal_dir", None)
        if not journal_dir:
            return None
        market_path = Path(journal_dir) / "Market.json"
        try:
            if not market_path.exists():
                return None
            data = json.loads(market_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            log.exception("Failed to read Market.json")
            return None

        if not isinstance(data, dict):
            return None

        self.state.current_market_id = data.get("MarketID")
        self.state.current_market_station = data.get("StationName")
        self.state.current_market_system = data.get("StarSystem")

        items = []
        name_pairs = []
        for it in (data.get("Items") or []):
            if not isinstance(it, dict):
                continue
            name = it.get("Name_Localised") or it.get("Name") or ""
            if not name:
                continue
            raw_name = it.get("Name") or ""
            items.append({
                "name": name,
                "symbol": _commodity_symbol(raw_name) if raw_name else "",
                "category": it.get("Category_Localised") or it.get("Category") or "",
                "buy_price": it.get("BuyPrice") or 0,
                "sell_price": it.get("SellPrice") or 0,
                "demand": it.get("Demand") or 0,
                "demand_bracket": it.get("DemandBracket"),
                "stock": it.get("Stock") or 0,
            })
            name_pairs.append((normalize_commodity_name(name), name))
        self.state.current_market_items = items
        # Saved off the UI thread by _save_own_market_snapshot's worker
        # (see _MarketSaveWorker) rather than here -- this table is small,
        # but it shares the same net.* database/WAL lock as market_prices,
        # so writing it inline was still a freeze risk even on its own.
        self.state.current_market_name_pairs = name_pairs

        return data

    def _save_own_market_snapshot(self, market_data: dict) -> None:
        """Persists the player's own just-read Market.json straight into the
        local market_prices search table -- previously this data was only
        ever used to refresh the live UI and (if EDDN contribution happens
        to be enabled) published outward; the local search index only ever
        got filled by EDDN's crowd feed relaying data back, which meant a
        commander's own dock-and-buy never showed up in their own market
        search until some other commander (or EDDN round-tripping their own
        publish) happened to report the same station. Confirmed live
        2026-09-25: searched for a commodity, found none, flew to a station
        that had it, bought some, searched again -- still nothing. Reuses
        build_commodity_message()'s existing symbol normalization rather
        than duplicating it; deliberately independent of
        eddn_contribute_enabled, since this is local-only, no network
        involved.

        Runs off the UI thread (_MarketSaveWorker) -- an earlier version of
        this fix wrote directly here and caused a real freeze-with-no-
        response while the market window was open, confirmed live
        2026-09-25: net.market_prices is a multi-million-row table also
        written by the EDDN flush worker, so a synchronous write here could
        block on whatever background writer currently holds the WAL lock,
        the same class of freeze already fixed for Spansh body saves (see
        _SpanshSaveWorker)."""
        msg = build_commodity_message(market_data)
        if msg is None:
            return
        station_type = market_data.get("StationType") or ""
        records = [
            (
                msg["marketId"], c["name"], msg["stationName"], station_type, msg["systemName"],
                c["sellPrice"], c["buyPrice"], c["meanPrice"], c["demand"], c["demandBracket"],
                c["stock"], c["stockBracket"], msg["timestamp"],
            )
            for c in msg["commodities"]
        ]
        name_pairs = getattr(self.state, "current_market_name_pairs", None) or []

        if self._market_save_thread and self._market_save_thread.isRunning():
            return  # previous save still running -- next Market event will catch up
        # .wait() on the old thread before reassigning even after the
        # isRunning() check above -- confirmed live crash race for the
        # same pair of calls in _start_spansh_save (isRunning() going
        # False only means quit() was processed, not that the old
        # QThread's C++ teardown has actually settled yet).
        if self._market_save_thread is not None:
            self._market_save_thread.wait()
        self._market_save_worker = _MarketSaveWorker(self.repo.db.db_path, records, name_pairs)
        self._market_save_thread = QThread()
        self._market_save_worker.moveToThread(self._market_save_thread)
        self._market_save_thread.started.connect(self._market_save_worker.run)
        self._market_save_worker.finished.connect(self._market_save_thread.quit, Qt.ConnectionType.DirectConnection)
        self._market_save_thread.start()

    def _load_current_fcmaterials(self):
        """
        Reads FCMaterials.json (written by the game alongside the journal
        whenever the carrier's Commodities Market screen is opened) --
        mirrors _load_current_market()'s Market.json reading exactly, for
        the same reason: EDDN publishing needs the raw dict shape, not a
        UI-shaped subset.
        """
        journal_dir = getattr(self.cfg, "journal_dir", None)
        if not journal_dir:
            return None
        fc_path = Path(journal_dir) / "FCMaterials.json"
        try:
            if not fc_path.exists():
                return None
            data = json.loads(fc_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            log.exception("Failed to read FCMaterials.json")
            return None
        return data

    def _load_nav_route(self) -> None:
        """
        Reads NavRoute.json (written alongside the journal whenever a
        route is plotted via the galaxy map) into state.route_destination_system.
        The file's Route[] is ordered from the route's start to its end --
        the LAST entry is the true final destination, distinct from
        state.route_target_system (the FSDTarget event's NEXT jump only).
        """
        journal_dir = getattr(self.cfg, "journal_dir", None)
        if not journal_dir:
            return
        route_path = Path(journal_dir) / "NavRoute.json"
        try:
            if not route_path.exists():
                return
            data = json.loads(route_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            log.exception("Failed to read NavRoute.json")
            return

        if not isinstance(data, dict):
            return
        route = data.get("Route")
        if not isinstance(route, list) or not route:
            self.state.route_destination_system = None
            return
        last_stop = route[-1]
        if isinstance(last_stop, dict):
            star_system = last_stop.get("StarSystem")
            self.state.route_destination_system = star_system if isinstance(star_system, str) and star_system else None

    @staticmethod
    def _read_journal_json_with_retry(path: Path, retries: int = 1, delay: float = 0.05):
        """Cargo.json/ShipLocker.json are truncated then rewritten by the
        game -- a read can land on an empty file mid-write (observed live:
        JSONDecodeError "Expecting value: line 1 column 1"). Retry a couple
        times on an empty read before giving up."""
        text = ""
        for attempt in range(retries + 1):
            text = path.read_text(encoding="utf-8", errors="replace")
            if text.strip():
                break
            if attempt < retries:
                time.sleep(delay)
        return json.loads(text)

    def _load_cargo_inventory(self):
        """
        Reads Cargo.json — per the journal manual, only the FIRST "Cargo"
        event in a session carries the Inventory array inline; every
        subsequent one is just a bare notification that the file changed,
        so this must be re-read from disk every time to stay current.
        """
        journal_dir = getattr(self.cfg, "journal_dir", None)
        if not journal_dir:
            return
        cargo_path = Path(journal_dir) / "Cargo.json"
        try:
            if not cargo_path.exists():
                return
            data = MainWindow._read_journal_json_with_retry(cargo_path)
        except Exception:
            log.exception("Failed to read Cargo.json")
            return

        if not isinstance(data, dict):
            return

        inv = data.get("Inventory")
        if isinstance(inv, list):
            self.state.cargo_inventory = inv

    def _load_shiplocker_inventory(self):
        """
        Reads ShipLocker.json -- per the journal manual, only the FIRST
        "ShipLocker" event in a session carries the Items array inline;
        every subsequent one is just a bare notification that the file
        changed, so this must be re-read from disk every time to stay
        current (same reasoning as _load_cargo_inventory() above). The
        file has four category arrays -- Items, Components, Data,
        Consumables -- all four are combined into one flat counts/
        localised pair, matching how _OdysseyEngineeringTab._held_count()
        expects a single dict (a material symbol only ever appears in one
        category, so merging is collision-free).
        """
        journal_dir = getattr(self.cfg, "journal_dir", None)
        if not journal_dir:
            return
        path = Path(journal_dir) / "ShipLocker.json"
        try:
            if not path.exists():
                return
            data = MainWindow._read_journal_json_with_retry(path)
        except Exception:
            log.exception("Failed to read ShipLocker.json")
            return

        if not isinstance(data, dict):
            return

        # Journal array name -> the label the game's own Storage screen
        # uses for it (Items="Goods", Components="Assets"), so the
        # Materials panel's category breakdown matches what's on screen.
        category_labels = {
            "Items": "Goods", "Components": "Assets",
            "Data": "Data", "Consumables": "Consumables",
        }
        counts: dict = {}
        loc: dict = {}
        by_category: dict = {}
        for category, label in category_labels.items():
            c, l = self.engine._parse_shiplocker_items(data.get(category))
            counts.update(c)
            loc.update(l)
            by_category[label] = c
        self.state.shiplocker_items = counts
        self.state.shiplocker_localised = loc
        self.state.shiplocker_by_category = by_category

    def _load_backpack_inventory(self):
        """
        Reads Backpack.json -- always re-read on every "Backpack" event
        regardless of whether that particular event happens to carry the
        category arrays inline, since Backpack's inline-vs-bare behavior
        wasn't fully pinned down during investigation and a cheap file
        read is correct either way (same robustness reasoning as
        _load_cargo_inventory() and _load_shiplocker_inventory() above).
        Same four-category merge as ShipLocker.
        """
        journal_dir = getattr(self.cfg, "journal_dir", None)
        if not journal_dir:
            return
        path = Path(journal_dir) / "Backpack.json"
        try:
            if not path.exists():
                return
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            log.exception("Failed to read Backpack.json")
            return

        if not isinstance(data, dict):
            return

        counts: dict = {}
        loc: dict = {}
        for category in ("Items", "Components", "Data", "Consumables"):
            c, l = self.engine._parse_shiplocker_items(data.get(category))
            counts.update(c)
            loc.update(l)
        self.state.backpack_items = counts
        self.state.backpack_localised = loc

    def _planet_value_class_name(self, planet_class: str) -> str:
        pc = (planet_class or "").strip()
        mapping = {
            "Earthlike body": "Earth-like World",
            "High metal content body": "High Metal Content Planet",
            "Rocky body": "Rocky Body",
            "Rocky ice body": "Rocky Ice Body",
            "Water world": "Water World",
            "Ammonia world": "Ammonia World",
        }
        return mapping.get(pc, pc)

    def _get_star_class_label_and_color(self, star_class: str | None) -> tuple[str, str]:
        if not isinstance(star_class, str) or not star_class.strip():
            return "", ""

        sc = star_class.strip().upper()

        scoopable = {"O", "B", "A", "F", "G", "K", "M"}
        brown_dwarfs = {"L", "T", "Y"}

        if sc in scoopable:
            return f"{sc} • Scoopable", "#7CFC98"   # soft green
        if sc in brown_dwarfs:
            return f"{sc} • Brown Dwarf", "#FFCC66" # amber
        if sc.startswith("D"):
            return f"{sc} • White Dwarf", "#FFB366" # orange-amber
        if sc in {"N", "NEUTRON"}:
            return f"{sc} • Neutron Star", "#FF9966" # deeper orange

        return sc, "#D3D3D3"  # neutral fallback

    def resizeEvent(self, event):
        super().resizeEvent(event)

    def _on_exploration_min_value_changed(self, text: str):
        if hasattr(self, "min_value_label"):
            self.min_value_label.setText(text)

    def _on_exo_min_value_changed(self, text: str):
        if hasattr(self, "exo_min_label"):
            self.exo_min_label.setText(text)

    def __init__(self, cfg_store, cfg, auto_start: bool = True):
        super().__init__()
        self.cfg_store = cfg_store
        self.cfg = cfg

        self.setWindowTitle("EDChronicle")
        # Absolute path -- see the matching fix in app.py's app.setWindowIcon
        # for why a relative one silently fails whenever cwd isn't the
        # project root.
        self.setWindowIcon(QIcon(str(Path(cfg_store.app_dir) / "assets" / "edc_icon.ico")))
        self.resize(1200, 700)

        if getattr(cfg, "always_on_top", False):
            self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)

        self.state = GameState()

        # ColonisationConstructionDepot fires every 15s while docked at a
        # construction site regardless of whether anything actually changed
        # (a known Frontier journal quirk) -- dedup guard so an unchanged
        # tick doesn't repeat a DB write + two full panel refreshes for
        # nothing.
        self._colonisation_depot_last_seen: dict = {}

        # Scan/SAASignalsFound/SAAScanComplete re-save the FULL
        # session-accumulated ring/body/resolved-body/codex collections on
        # every single event, not just what changed -- an O(n^2) pattern
        # across a scan burst (confirmed live: each auto-commits via
        # Database.execute()). Same dedup-guard shape as
        # _colonisation_depot_last_seen above, one map per collection.
        self._ring_last_seen: dict = {}
        self._body_last_seen: dict = {}
        self._resolved_body_saved: set = set()
        self._codex_entry_last_seen: dict = {}

        # _compute_action_state() re-queried get_codex_species_sightings_
        # for_system() on every 75ms-debounced HUD refresh even when the
        # system hadn't changed -- cached per system_address (a system
        # change is a natural cache miss; the EDDN flush's finished signal
        # separately invalidates it, see _on_eddn_flush_finished).
        self._codex_sightings_cache: dict = {}
        self._codex_sightings_cache_system: int | None = None

        # _refresh_bounty_status() re-ran find_closest_interstellar_factors's
        # O(24,783)-candidate SQL query on every 75ms-debounced HUD tick
        # whenever a bounty was outstanding -- confirmed live (py-spy) as a
        # multi-minute freeze during combat. The candidate set only depends
        # on which factions are excluded, not the ship's position, so it's
        # cached per exclude_factions set; only the cheap Python
        # closest-distance pass is redone each tick.
        self._if_candidates: list = []
        self._if_candidates_key: frozenset = frozenset()
        self._if_thread: QThread | None = None
        self._if_worker = None

        # Canonical paths: app_dir for shipped assets, settings_dir for writable JSON/caches.
        app_dir = Path(getattr(self.cfg_store, "app_dir", Path.cwd()))
        settings_base = Path(getattr(self.cfg_store, "settings_dir", app_dir / "settings"))

        data_dir = app_dir / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        self._game_version_path = data_dir / "game_version.json"
        # game changes the app may need to follow: version change, new journal events/fields
        self._app_notices: list[tuple[str, str | None]] = []
        self._journal_watch = JournalShapeWatch(data_dir / "journal_shapes.json")
        self._journal_watch.start_baseline(getattr(self.cfg, "journal_dir", None))
        self.db = Database(data_dir / "edhelper.db")
        self.db.executescript(SCHEMA_SQL)
        self.db.run_migrations()
        self.repo = Repository(self.db)

        self.session_ledger = SessionLedger(data_dir / "session_ledger.json")
        ledger = self.session_ledger.load()

        self.engineer_progress_store = EngineerProgressStore(data_dir / "engineer_progress.json")
        self.state.engineer_progress = self.engineer_progress_store.load()
        self.state.exploration_unsold_total_est = int(ledger.get("exploration_unsold_total_est", 0) or 0)
        self.state.exobiology_unsold_total_est = int(ledger.get("exobiology_unsold_total_est", 0) or 0)

        # Active bounties, unredeemed combat bonds, squadron status, carrier
        # status, and active missions all need the same full-journal-history
        # replay reasoning as materials below (state doesn't clear just
        # because the app restarted, and the live bootstrap only re-reads
        # the tail of the current journal) -- but unlike materials/notoriety/
        # rank, these five have no single periodic snapshot event to jump
        # to, so they replay full event history every time. Confirmed live:
        # ~16s combined against a long-lived commander's journal (837
        # files), all blocking the window from appearing. Set safe interim
        # defaults here and let _StartupHistoryScanWorker fill in the real
        # values on a background thread shortly after the window shows —
        # see its kickoff further down for the same _refresh_hud() call
        # that normally follows a state change.
        self.state.active_bounties = {}
        self.state.active_fines = {}
        self.state.combat_unsold_total = int(ledger.get("combat_unsold_total", 0) or 0)

        # Same reasoning as active_bounties: the live bootstrap only re-reads
        # the tail of the current journal, which can miss the Materials
        # event (fires at journal start / Materials panel open) on a long
        # session, leaving held-material counts at 0 despite real stock.
        try:
            materials = scan_latest_materials(Path(self.cfg.journal_dir)) \
                if getattr(self.cfg, "journal_dir", None) else ({}, {}, {})
        except Exception:
            log.exception("Failed to scan journal history for materials")
            materials = ({}, {}, {})
        self.state.materials_raw, self.state.materials_manufactured, self.state.materials_encoded = materials

        # Same reasoning as active_bounties: the live bootstrap only re-reads
        # the tail of the current journal, which can miss the Statistics
        # event that carries Notoriety if it fell outside that window.
        try:
            notoriety_rec = scan_latest_notoriety(Path(self.cfg.journal_dir)) \
                if getattr(self.cfg, "journal_dir", None) else None
        except Exception:
            log.exception("Failed to scan journal history for notoriety")
            notoriety_rec = None
        if notoriety_rec:
            self.state.notoriety = notoriety_rec.get("notoriety")
            self.state.notoriety_timestamp = notoriety_rec.get("timestamp")

        # Same reasoning again: Rank/Progress fire once at session login,
        # which a long play session can push outside the tail-replay window.
        try:
            rank_rec, progress_rec = scan_latest_rank_progress(Path(self.cfg.journal_dir)) \
                if getattr(self.cfg, "journal_dir", None) else (None, None)
        except Exception:
            log.exception("Failed to scan journal history for rank/progress")
            rank_rec, progress_rec = None, None
        if rank_rec:
            self.state.ranks = rank_rec
        if progress_rec:
            self.state.rank_progress = progress_rec

        # Squadron status, carrier status, and active missions are filled
        # in by _StartupHistoryScanWorker (see its kickoff below) — GameState's
        # own field defaults (None/0/{}) serve as the safe interim values
        # until that background scan completes.

        self._seed_commodity_names_from_market_json()

        # Load value tables from the canonical app_dir only (no Path.cwd fallbacks).
        self.planet_values = PlanetValueTable.load_from_paths(settings_base / "planet_values.json")
        self.exo_values = ExoValueTable.load_from_paths(settings_base / "exo_values.json")
        self.exo_rules = load_rules(settings_base / "exo_habitat.json")
        self.pp_activities = PowerPlayActivityTable.load_from_paths(settings_base / "powerplay_activities.json")

        log.info("MainWindow paths: app_dir=%s settings_dir=%s", str(app_dir), str(settings_base))

        self.external_intel = ExternalIntel(settings_base)
        self.item_catalog = ItemCatalog(settings_base)
        self.farming_locations = FarmingLocations(settings_base)
        self._odyssey_candidates_cache = []
        self._odyssey_candidates_cache_time = 0.0
        self._intel_data_system = object()  # never equal -> first refresh loads
        self._intel_thread: QThread | None = None
        self._intel_worker = None
        self._last_event_name = ""
        self._ui_watchdog = _UiStallWatchdog(
            self, describe=lambda: f" (last journal event: {self._last_event_name or 'none'})")
        self.edsm_powerplay = EdsmPowerPlayCache(settings_base)
        self._edsm_powerplay_thread: QThread | None = None
        self._edsm_powerplay_worker: _EdsmPowerPlayRefreshWorker | None = None
        self.fdev_powerplay = FdevPowerPlayCache(settings_base)
        self._fdev_powerplay_thread: QThread | None = None
        self._fdev_powerplay_worker: _FdevPowerPlayRefreshWorker | None = None
        self.guardian_ruins = GuardianRuinsCache(settings_base)
        self._guardian_ruins_thread: QThread | None = None
        self._guardian_ruins_worker: _GuardianRuinsRefreshWorker | None = None
        self.edastro_poi = EdAstroPoiCache(settings_base)
        self._edastro_poi_thread: QThread | None = None
        self._edastro_poi_worker: _EdAstroPoiRefreshWorker | None = None
        self._market_prune_thread: QThread | None = None
        self._market_prune_worker: _MarketPruneWorker | None = None
        self._search_index_thread: QThread | None = None
        self._search_index_worker: _SearchIndexWorker | None = None
        self._market_vacuum_thread: QThread | None = None
        self._market_vacuum_worker: _MarketVacuumWorker | None = None

        self.eddn_publisher = EddnPublisher()
        self.eddn_publisher.start()

        # Opt-in Raven Colonial / EDSM senders, started once the Sharing settings exist
        self._raven_pusher: RavenColonialPusher | None = None
        self._edsm_pusher: EdsmPusher | None = None
        self._push_names: dict = {}
        self._game_build = ("", "")
        self._push_checks: dict = {}   # service -> (QThread, worker), kept for the app lifetime

        self.canonn_client = CanonnClient()
        self._canonn_poi: SystemPoi | None = None
        self._canonn_challenge: dict | None = None
        self._canonn_thread: QThread | None = None
        self._canonn_worker: _CanonnRefreshWorker | None = None
        self._spansh_rings_by_system: Dict[int, List[dict]] = {}
        self.engineering_blueprints = EngineeringBlueprintTable(settings_base)
        self.experimental_effects = ExperimentalEffectsTable(settings_base)
        self.rare_commodities = RareCommodityTable(settings_base)
        self.guardian_tech_broker_stations = GuardianTechBrokerTable(settings_base)
        self.guardian_technology_broker = GuardianTechnologyBrokerTable(settings_base)
        self.ship_pad_sizes = ShipPadSizeTable(settings_base)
        self.commodity_categories = CommodityCategoryTable(settings_base)
        self.ship_names = ShipNameTable(settings_base)
        self.engineering_wishlist_store = EngineeringWishlist(data_dir / "engineering_wishlist.json")
        self.odyssey_engineering = OdysseyEngineeringTable(settings_base)
        self.odyssey_wishlist_store = OdysseyWishlist(data_dir / "odyssey_engineering_wishlist.json")
        self.market_destination_store = MarketDestinationStore(data_dir / "market_destination.json")
        self.raven_colonial_pin_store = RavenColonialPinStore(data_dir / "raven_colonial_pin.json")
        self.faction_expansion_pin_store = FactionExpansionPinStore(data_dir / "faction_expansion_pin.json")
        self.megaship_tracker = MegashipTracker(data_dir / "megaships_seen.json")
        # Visited megaships filled in by _StartupHistoryScanWorker (see its
        # kickoff below) -- confirmed live ~1.9s against a 899-file journal,
        # same blocking-startup risk as the five scans already moved there.
        self._pinned_destination: dict | None = self.market_destination_store.load()
        self.faction_refresh_tracker = FactionRefreshTracker(data_dir / "faction_refresh.json")
        self.eddn_powerplay = EddnPowerPlayCache(settings_base)
        self._eddn_worker: EddnPowerPlayWorker | None = None
        self._eddn_thread: QThread | None = None
        self._eddn_save_timer = QTimer(self)
        self._eddn_save_timer.setInterval(2 * 60 * 1000)  # persist periodically, not on every sighting
        self._eddn_save_timer.timeout.connect(self._timed_eddn_powerplay_save)
        # Ride the same 2-min cadence to log listener diagnostics — cheap
        # (get_stats is a dict copy) and turns "data seems stale" reports
        # into a five-minute diagnosis instead of a guessing game.
        self._eddn_save_timer.timeout.connect(self._log_eddn_listener_stats)
        self._edsm_powerplay_retry_timer = QTimer(self)
        # Runs continuously for the app's whole lifetime, not just "until
        # fresh" -- confirmed live: a session left running across midnight
        # never re-checked staleness at all, since _maybe_start_edsm_
        # powerplay_refresh() was previously only ever called once at
        # startup plus this timer (which used to stop itself on a
        # successful refresh). utc_today() inside is_stale() moves at
        # UTC midnight regardless of how long the app's been open, so this
        # needs to keep polling for the rest of the session -- the 10 min
        # cadence is cheap since is_stale()/the in-flight guard make a
        # not-actually-stale tick a no-op.
        self._edsm_powerplay_retry_timer.setInterval(10 * 60 * 1000)
        self._edsm_powerplay_retry_timer.timeout.connect(self._maybe_start_edsm_powerplay_refresh)

        # Same "session left running past midnight" gap as the EDSM/FDev/
        # Guardian retry timers above, for market_prices/fleet_carrier_
        # materials/system_bgs_status/system_res_sites pruning --
        # _maybe_start_market_prune() was previously only ever called once
        # at startup, so a session left open for multiple days (confirmed
        # live: 3.5GB network_cache.db, 13.8M market_prices rows after a
        # few days unattended) never re-ran the once/day prune past its
        # first day. utc_today() inside moves at UTC midnight regardless of
        # session length, so this needs to keep polling for the rest of
        # the session -- cheap since the cfg-date guard makes a
        # not-actually-a-new-day tick a no-op.
        self._market_prune_retry_timer = QTimer(self)
        self._market_prune_retry_timer.setInterval(10 * 60 * 1000)
        self._market_prune_retry_timer.timeout.connect(self._maybe_start_market_prune)

        # Same daily-refresh pattern as EDSM's cache above, for Frontier's
        # own official PowerPlay feed -- see fdev_powerplay.py.
        self._fdev_powerplay_retry_timer = QTimer(self)
        self._fdev_powerplay_retry_timer.setInterval(10 * 60 * 1000)
        self._fdev_powerplay_retry_timer.timeout.connect(self._maybe_start_fdev_powerplay_refresh)

        # Same daily-refresh pattern again, for Canonn's Guardian ruins list
        # -- see guardian_ruins.py.
        self._guardian_ruins_retry_timer = QTimer(self)
        self._guardian_ruins_retry_timer.setInterval(10 * 60 * 1000)
        self._guardian_ruins_retry_timer.timeout.connect(self._maybe_start_guardian_ruins_refresh)

        try:
            codex_names = json.loads((settings_base / "codex_names.json").read_text(encoding="utf-8"))["names"]
        except Exception:
            log.exception("Failed to load codex_names.json")
            codex_names = {}
        self.eddn_market_cache = EddnMarketCache(self.repo, codex_names)
        self._market_flush_timer = QTimer(self)
        self._market_flush_timer.setInterval(45 * 1000)  # batch-write buffered EDDN market data periodically
        self._market_flush_timer.timeout.connect(self._on_market_flush_tick)
        self._flush_thread: QThread | None = None
        self._flush_worker: _EddnFlushWorker | None = None

        # WAL checkpoint on its own, much longer cadence -- see
        # _WalCheckpointWorker for why this is split off the 45s flush.
        self._wal_checkpoint_timer = QTimer(self)
        self._wal_checkpoint_timer.setInterval(5 * 60 * 1000)
        self._wal_checkpoint_timer.timeout.connect(self._on_wal_checkpoint_tick)
        self._wal_checkpoint_thread: QThread | None = None
        self._wal_checkpoint_worker: _WalCheckpointWorker | None = None

        self._player_faction_refresh_timer = QTimer(self)
        # BGS ticks server-side once a day — this only needs to be frequent
        # enough to eventually surface EDDN-sourced changes to systems the
        # player hasn't personally visited, not "live". Arriving in a
        # tracked system triggers an immediate refresh separately.
        self._player_faction_refresh_timer.setInterval(20 * 60 * 1000)
        self._player_faction_refresh_timer.timeout.connect(self._refresh_player_faction)
        self._player_faction_refresh_timer.start()

        self._coords_backfill_timer = QTimer(self)
        # Standing safety net for tracked systems whose coordinates never
        # resolved on their original attempt (bulk CSV import, an EDDN
        # sighting with a malformed StarPos, etc.) -- previously only
        # ever fixed by manually clicking "Recheck via EDSM" in a bucket
        # dialog. 30 min is plenty for a low-priority background catch-up;
        # each tick is capped to a small batch (see
        # get_faction_system_names_missing_coords) so it can't dominate
        # the shared EDSM request budget other lookups also draw from.
        self._coords_backfill_timer.setInterval(30 * 60 * 1000)
        self._coords_backfill_timer.timeout.connect(self._on_coords_backfill_tick)
        self._coords_backfill_timer.start()
        self._coords_backfill_thread: QThread | None = None
        self._coords_backfill_worker: "_CoordsBackfillWorker | None" = None

        self._bgs_tick_timer = QTimer(self)
        # tick.edcd.io detects real BGS ticks (once or twice a day, no
        # fixed schedule) -- 10 minutes is far more frequent than needed
        # for that cadence, but cheap and keeps the delay between a real
        # tick and our refresh starting small.
        self._bgs_tick_timer.setInterval(10 * 60 * 1000)
        self._bgs_tick_timer.timeout.connect(self._on_bgs_tick_check_tick)
        self._bgs_tick_thread: QThread | None = None
        self._bgs_tick_worker: _BgsTickCheckWorker | None = None
        self._colonisation_candidates_thread: QThread | None = None
        self._colonisation_candidates_worker: _ColonisationCandidatesWorker | None = None
        self._colonisation_candidates_system: str | None = None  # last system successfully queried for
        self._colonisation_check_thread: QThread | None = None
        self._colonisation_check_worker: _ColonisationEligibilityCheckWorker | None = None
        self._bgs_tick_timer.start()
        # QTimer.start() doesn't fire immediately -- without this, the
        # Player Faction card's "Last BGS tick" status sits on "unknown"
        # for up to the full 10-minute interval after every launch.
        self._on_bgs_tick_check_tick()

        # GalNet latest headline -- leftmost, non-permanent so it takes the
        # status bar's spare space and gets pushed aside by a temporary
        # message, same as Qt's own convention for the non-permanent slot.
        galnet_card = QFrame()
        galnet_card.setStyleSheet(CARD_STYLE)
        galnet_card_layout = QHBoxLayout(galnet_card)
        galnet_card_layout.setContentsMargins(8, 2, 8, 2)
        self._galnet_label = QLabel("")
        self._galnet_label.setStyleSheet("color: #FFB347; font-size: 12px; background:transparent; border:none;")
        self._galnet_label.setOpenExternalLinks(True)
        self._galnet_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        galnet_card_layout.addWidget(self._galnet_label)
        self.statusBar().addWidget(galnet_card, 1)

        self._service_health_labels: dict[str, QLabel] = {}
        for name in ("EDSM", "Spansh", "EDDN", "BGS Tick"):
            lbl = QLabel(f"● {name}")
            lbl.setStyleSheet("color: #6BCB77; font-size: 10px;")  # green -- matches this app's existing "ok" color convention
            self.statusBar().addPermanentWidget(lbl)
            self._service_health_labels[name] = lbl

        # ED Servers -- unlike the three above (inferred passively from our
        # own error logs), server status needs a real periodic check; see
        # server_status.py's module docstring for why.
        self._hub_active = False
        self._hub_label = QLabel("● EDDataHub")
        self._hub_label.setStyleSheet("color: #888888; font-size: 10px;")   # grey until the first tick check
        self._hub_label.setToolTip("EDDataHub: not checked yet")
        self.statusBar().addPermanentWidget(self._hub_label)

        self._server_status_label = QLabel("● ED Servers")
        self._server_status_label.setStyleSheet("color: #888888; font-size: 10px;")  # grey until first check completes
        self.statusBar().addPermanentWidget(self._server_status_label)
        self._server_status_thread: QThread | None = None
        self._server_status_worker: _ServerStatusWorker | None = None
        self._server_status_timer = QTimer(self)
        self._server_status_timer.setInterval(5 * 60 * 1000)  # servers rarely flip state faster than this
        self._server_status_timer.timeout.connect(self._start_server_status_check)
        self._server_status_timer.start()
        self._start_server_status_check()

        self._galnet_thread: QThread | None = None
        self._galnet_worker: _GalnetNewsWorker | None = None
        self._galnet_headlines: list[tuple[str, str | None]] = []
        self._galnet_headline_index = 0
        self._galnet_timer = QTimer(self)
        self._galnet_timer.setInterval(60 * 60 * 1000)  # GalNet posts roughly daily, no need to poll faster
        self._galnet_timer.timeout.connect(self._start_galnet_refresh)
        self._galnet_timer.start()
        self._start_galnet_refresh()

        # Pages through the fetched headlines one at a time -- a static
        # swap, not a scrolling ticker (matches the in-game "Local News"
        # panel's own last-5, one-page-at-a-time behavior).
        self._galnet_rotate_timer = QTimer(self)
        self._galnet_rotate_timer.setInterval(8 * 1000)
        self._galnet_rotate_timer.timeout.connect(self._rotate_galnet_headline)
        self._galnet_rotate_timer.start()

        self._service_health_timer = QTimer(self)
        # 30s catches a real outage quickly without meaningfully adding overhead to a passive in-memory check.
        self._service_health_timer.setInterval(30 * 1000)
        self._service_health_timer.timeout.connect(self._on_service_health_tick)
        self._service_health_timer.start()
        self._on_service_health_tick()

        self.engine = EventEngine(
            self.state,
            settings_base,
            planet_values=self.planet_values,
            exo_values=self.exo_values,
            external_intel=self.external_intel,
        )
        self.engine.allied_powers_config = getattr(self.cfg, "pp_allied_powers", None)

        self.system_data_loader = SystemDataLoader(
            state=self.state,
            repo=self.repo,
            planet_values=self.planet_values,
            on_refresh_exploration=self._refresh_exploration,
            on_refresh_materials_shortlist=self._refresh_materials_shortlist,
            on_refresh_exobiology=self._refresh_exobiology,
            planet_value_class_name_fn=self._planet_value_class_name,
            on_enrichment_needed=self._maybe_start_spansh_enrichment,
        )

        self.watcher_controller = WatcherController(
            on_event=self._on_event,
            on_status=self._on_status,
            on_error=self._on_error,
        )

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        # ===============================
        # Elite Header Bar
        # ===============================
        self.header_bar = QLabel("EDChronicle")
        self.header_bar.setStyleSheet("""
            font-size: 18px;
            font-weight: bold;
            color: #FF8C00;
            padding-left: 12px;
            padding-top: 8px;
        """)

        # ---- Header layout (title left, session tracker right) ----
        self.hud = QLabel("Not connected")
        self.hud.setTextFormat(Qt.TextFormat.RichText)  # CG and PP lines get their own colour
        self.status = QLabel("Status: idle")

        left_header = QVBoxLayout()
        left_header.setContentsMargins(0, 0, 0, 0)
        left_header.setSpacing(6)
        left_header.addWidget(self.header_bar)
        left_header.addWidget(self.hud)
        left_header.addWidget(self.status)

        # Session tracker panel
        self.session_panel = QLabel()
        self.session_panel.setText("Session\nKills: 0\nBounties: 0 cr")
        self.session_panel.setTextFormat(Qt.TextFormat.RichText)
        self.session_panel.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.session_panel.setStyleSheet("""
            color: #FF8C00;
            font-weight: bold;
            padding-left: 10px;
            padding-top: 4px;
        """)

        # Route tracker panel
        self.route_panel = QLabel()
        self.route_panel.setText("Route\nNext: -\nJumps: -")
        self.route_panel.setTextFormat(Qt.TextFormat.RichText)
        self.route_panel.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.route_panel.setStyleSheet("""
            color: #87CEFA;
            font-weight: bold;
            padding-left: 10px;
            padding-top: 4px;
        """)

        right_header = QHBoxLayout()
        right_header.setContentsMargins(0, 0, 0, 0)
        right_header.setSpacing(10)
        right_header.addWidget(self.route_panel)
        right_header.addWidget(self.session_panel)

        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(12)
        header_layout.addLayout(left_header, 1)
        header_layout.addLayout(right_header, 0)

        layout.addLayout(header_layout)

        self.min_value_label = QLabel()
        self.min_value_slider = QSlider()
        self.min_value_slider.setOrientation(Qt.Orientation.Horizontal)
        self.min_value_slider.setMinimum(0)
        # 0..200 => 0.0M .. 20.0M in steps of 0.1M (100k credits)
        self.min_value_slider.setMaximum(200)
        self.min_value_slider.setValue(int(getattr(self.cfg, "min_planet_value_100k", 5) or 5))
        self.min_value_slider.valueChanged.connect(self._on_min_value_changed)

        # Exobiology filter: "high value" threshold (M cr)
        self.exo_min_label = QLabel()
        self.exo_min_slider = QSlider()
        self.exo_min_slider.setOrientation(Qt.Orientation.Horizontal)
        self.exo_min_slider.setMinimum(0)
        self.exo_min_slider.setMaximum(50)
        self.exo_min_slider.setValue(int(getattr(self.cfg, "exo_high_value_m", 2) or 2))
        self.exo_min_slider.valueChanged.connect(self._on_exo_min_changed)

        self.exo_alert_label = QLabel()
        self.exo_alert_slider = QSlider()
        self.exo_alert_slider.setOrientation(Qt.Orientation.Horizontal)
        self.exo_alert_slider.setMinimum(5)
        self.exo_alert_slider.setMaximum(100)
        self.exo_alert_slider.setValue(int(getattr(self.cfg, "exo_overview_alert_m", 30) or 30))
        self.exo_alert_label.setText(f"{self.exo_alert_slider.value()}M")
        self.exo_alert_slider.valueChanged.connect(self._on_exo_alert_changed)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)

        # === ELITE SIDEBAR LAYOUT ===
        main_layout = QHBoxLayout()
        layout.addLayout(main_layout)

        # Sidebar
        self.sidebar = QListWidget()
        self.sidebar.setFrameShape(QFrame.Shape.NoFrame)
        self.sidebar.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sidebar.setFixedWidth(150)
        self.sidebar.setIconSize(QSize(20, 20))
        self.sidebar.setSpacing(2)
        # Scoped to this instance only — the global QListWidget::item rule
        # (12px padding) is generous for other lists in the app, but here it
        # was eating width that should go to the main content area instead.
        self.sidebar.setStyleSheet("QListWidget::item { padding: 8px 10px; font-size: 12px; }")

        # Stacked content
        self.stack = QStackedWidget()

        main_layout.addWidget(self.sidebar)
        main_layout.addWidget(self.stack, 1)

        # Overview tab (System Card)
        self.overview_panel = OverviewPanel()
        self.overview_panel.navigate_to.connect(self.sidebar.setCurrentRow)
        self.overview_panel.set_pinned_destination(self._pinned_destination)
        self.overview_panel.destination_dismissed.connect(self._on_pinned_destination_dismissed)

        # Exploration tab
        self.exploration_panel = ExplorationPanel()
        self.exploration_panel.min_value_changed.connect(
            self._on_exploration_min_value_changed
        )
        self.exploration_panel.body_clicked.connect(self._open_planet_detail)

        # Exobiology tab
        self.exobiology_panel = ExobiologyPanel()
        self.exobiology_panel.exo_min_value_changed.connect(
            self._on_exo_min_value_changed
        )

        # PowerPlay tab
        self.powerplay_panel = PowerplayPanel(
            repo=self.repo,
            edsm_powerplay=self.edsm_powerplay, eddn_powerplay=self.eddn_powerplay,
            fdev_powerplay=self.fdev_powerplay,
        )
        self.powerplay_panel.eddatahub_url = getattr(self.cfg, "eddatahub_url", "") or ""

        # Engineering tab
        self.engineering_panel = EngineeringPanel(
            self.engineering_blueprints, self.engineering_wishlist_store,
            self.odyssey_engineering, self.odyssey_wishlist_store,
            self.experimental_effects, self.repo, self.cfg,
        )

        # Fleet Carrier tab
        self.fleet_carrier_panel = FleetCarrierPanel()

        # Mining tab
        self.mining_panel = MiningPanel(self.repo)

        # Market tab
        self.market_panel = MarketPanel(
            self.repo, self.rare_commodities,
            guardian_tb_table=self.guardian_tech_broker_stations,
            guardian_unlocks_table=self.guardian_technology_broker,
            edsm_powerplay=self.edsm_powerplay,
        )
        self.trade_route_panel = TradeRoutePanel(self.repo, edsm_powerplay=self.edsm_powerplay,
                                                 ship_pad_table=self.ship_pad_sizes)
        self.market_panel.allied_powers_getter = self._allies
        self.powerplay_panel.allied_powers_getter = self._allies
        self.trade_route_panel.allied_powers_getter = self._allies
        self.mining_panel.sell_search_requested.connect(self._on_mining_sell_search_requested)
        self.market_panel.destination_selected.connect(self._on_market_destination_selected)

        # Player Faction tab
        self.player_faction_panel = PlayerFactionPanel(
            self.repo, self.faction_refresh_tracker,
            fdev_powerplay=self.fdev_powerplay, faction_expansion_pin_store=self.faction_expansion_pin_store,
        )
        self.player_faction_panel.bgs_limits_getter = lambda: bgs_limits(self.cfg)
        self.player_faction_panel.eddatahub_url = getattr(self.cfg, "eddatahub_url", "") or ""
        self.player_faction_panel.pledged_power_getter = lambda: (getattr(self.state, "pp_power", None) or "").strip()
        self.player_faction_panel.pp_activities = self.pp_activities
        self.player_faction_panel.edsm_powerplay = self.edsm_powerplay
        self.player_faction_panel.eddn_powerplay = self.eddn_powerplay
        self.player_faction_panel.allies_getter = self._allies
        self.player_faction_panel.bgs_tasks_changed.connect(self._refresh_bgs_task_hint)
        self.player_faction_panel.tick_refresh_started.connect(self.overview_panel.show_tick_flash)
        # PowerPlay window -> Watch List tab (reinforcement vs undermining)
        self.player_faction_panel.pp_watch_view = PowerPlayWatchPanel(self.player_faction_panel)
        self.powerplay_panel.add_tab(self.player_faction_panel.pp_watch_view, "Watch List")

        # Colonisation tab
        self.colonisation_panel = ColonisationPanel(
            self.repo, ship_pad_table=self.ship_pad_sizes, commodity_categories=self.commodity_categories,
            raven_pin_store=self.raven_colonial_pin_store,
        )
        self.colonisation_panel.eddatahub_url = getattr(self.cfg, "eddatahub_url", "") or ""
        self.colonisation_panel.buy_search_requested.connect(self._on_squadron_buy_search_requested)
        self.colonisation_panel.eligibility_check_requested.connect(self._on_check_colonisation_eligibility_clicked)

        # Combat tab (stub)
        self.combat_panel = CombatPanel(self.repo, ship_names=self.ship_names)

        # Intel tab (external / advisory)
        self.intel_panel = IntelPanel(self.repo)

        self.materials_panel = MaterialsPanel()
        self.materials_panel.storage_category_clicked.connect(self._open_odyssey_storage_detail)

        # Voice Commands tab
        _vc_config_path = app_dir / "settings" / "voice_commands.json"
        self.voice_commands_panel = VoiceCommandsPanel(_vc_config_path, app_dir / "models")
        self.voice_commands_panel.commands_changed.connect(self._on_voice_commands_config_changed)

        # Settings tab
        tab_settings = QWidget()
        st = QVBoxLayout(tab_settings)

        st.addWidget(QLabel("Settings"))

        st.addWidget(QLabel("Elite Dangerous Journal Folder:"))
        row = QHBoxLayout()
        self.settings_journal_edit = QLineEdit(self.cfg.journal_dir or "")
        btn_browse = QPushButton("Browse…")
        row.addWidget(self.settings_journal_edit)
        row.addWidget(btn_browse)
        st.addLayout(row)

        st.addWidget(QLabel("Exploration filter: minimum planet value (M cr)"))
        row2 = QHBoxLayout()
        row2.addWidget(self.min_value_slider)
        row2.addWidget(self.min_value_label)
        st.addLayout(row2)

        st.addWidget(QLabel("Exobiology: high-value threshold (M cr)"))
        row3 = QHBoxLayout()
        row3.addWidget(self.exo_min_slider)
        row3.addWidget(self.exo_min_label)
        st.addLayout(row3)

        st.addWidget(QLabel("Exobiology: Overview alert, planet worth up to (M cr)"))
        row3b = QHBoxLayout()
        row3b.addWidget(self.exo_alert_slider)
        row3b.addWidget(self.exo_alert_label)
        st.addLayout(row3b)

        from PyQt6.QtWidgets import QCheckBox

        # --- Commander Assist (TTS) ---
        self.tts_enabled_check = QCheckBox("Enable Commander Assist (text-to-speech)")
        self.tts_enabled_check.setChecked(bool(getattr(self.cfg, "tts_enabled", False)))
        self.tts_enabled_check.toggled.connect(self._on_tts_enabled_changed)
        st.addWidget(self.tts_enabled_check)

        # --- Main voice ---
        st.addWidget(QLabel("Main voice (takes effect on restart after saving)"))
        voice_row = QHBoxLayout()
        self.voice_combo = QComboBox()
        self.voice_combo.currentIndexChanged.connect(self._on_main_voice_changed)
        voice_row.addWidget(self.voice_combo)
        btn_test_voice = QPushButton("Test")
        btn_test_voice.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        btn_test_voice.clicked.connect(self._test_main_voice)
        voice_row.addWidget(btn_test_voice)
        st.addLayout(voice_row)

        st.addWidget(QLabel("Main voice volume"))
        tts_vol_row = QHBoxLayout()
        self.tts_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.tts_vol_slider.setRange(0, 100)
        self.tts_vol_slider.setValue(int(float(getattr(self.cfg, "tts_volume", 0.9)) * 100))
        self.tts_vol_label = QLabel(f"{self.tts_vol_slider.value()}%")
        self.tts_vol_slider.valueChanged.connect(self._on_tts_volume_changed)
        tts_vol_row.addWidget(self.tts_vol_slider)
        tts_vol_row.addWidget(self.tts_vol_label)
        st.addLayout(tts_vol_row)

        # --- Comms channel ---
        self.comms_enabled_check = QCheckBox("Enable NPC comms chatter (background voice)")
        self.comms_enabled_check.setChecked(bool(getattr(self.cfg, "comms_enabled", False)))
        self.comms_enabled_check.toggled.connect(self._on_comms_enabled_changed)
        st.addWidget(self.comms_enabled_check)

        st.addWidget(QLabel("Comms channel volume"))
        comms_vol_row = QHBoxLayout()
        self.comms_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.comms_vol_slider.setRange(0, 100)
        self.comms_vol_slider.setValue(int(float(getattr(self.cfg, "comms_volume", 0.35)) * 100))
        self.comms_vol_label = QLabel(f"{self.comms_vol_slider.value()}%")
        self.comms_vol_slider.valueChanged.connect(self._on_comms_volume_changed)
        comms_vol_row.addWidget(self.comms_vol_slider)
        comms_vol_row.addWidget(self.comms_vol_label)
        st.addLayout(comms_vol_row)

        # --- Voice commands ---
        self.voice_cmd_check = QCheckBox("Enable voice commands (tab switching by voice)")
        self.voice_cmd_check.setChecked(bool(getattr(self.cfg, "voice_commands_enabled", False)))
        self.voice_cmd_check.toggled.connect(self._on_voice_commands_toggled)
        st.addWidget(self.voice_cmd_check)

        ptt_row = QHBoxLayout()
        self.ptt_check = QCheckBox("Push-to-talk (hold key to speak, instead of always listening)")
        self.ptt_check.setChecked(bool(getattr(self.cfg, "push_to_talk_enabled", False)))
        self.ptt_check.toggled.connect(self._on_push_to_talk_toggled)
        ptt_row.addWidget(self.ptt_check)

        self.ptt_key_btn = QPushButton(self._ptt_key_button_label())
        self.ptt_key_btn.setToolTip("Click, then press the key you want to hold for push-to-talk.")
        self.ptt_key_btn.clicked.connect(self._on_set_ptt_key_clicked)
        ptt_row.addWidget(self.ptt_key_btn)
        ptt_row.addStretch(1)
        st.addLayout(ptt_row)

        # --- Window behaviour ---
        self.always_on_top_check = QCheckBox("Keep window always on top")
        self.always_on_top_check.setChecked(bool(getattr(self.cfg, "always_on_top", False)))
        self.always_on_top_check.toggled.connect(self._on_always_on_top_changed)
        st.addWidget(self.always_on_top_check)

        # --- EDDN contribution ---
        self.eddn_contribute_check = QCheckBox("Contribute data to EDDN (helps Spansh, EDSM, Inara, etc. stay accurate)")
        self.eddn_contribute_check.setToolTip(
            "Sends a subset of your journal events (jumps, docking, scans, "
            "surface signal scans, carrier jumps, codex entries) to the "
            "public Elite Dangerous Data Network. No personal data beyond "
            "your commander name is included — EDDN obfuscates that before "
            "distributing it further. Off by default."
        )
        self.eddn_contribute_check.setChecked(bool(getattr(self.cfg, "eddn_contribute_enabled", False)))
        self.eddn_contribute_check.toggled.connect(self._on_eddn_contribute_toggled)
        st.addWidget(self.eddn_contribute_check)

        # --- Sharing: Raven Colonial / EDSM ---
        sharing = QGroupBox("Sharing")
        sh = QVBoxLayout(sharing)
        self.raven_push_check = QCheckBox("Send build progress and my deliveries to Raven Colonial")
        self.raven_push_check.setChecked(bool(getattr(self.cfg, "raven_push_enabled", False)))
        self.raven_push_check.toggled.connect(lambda c: self._on_push_toggled(RAVEN, c))
        sh.addWidget(self.raven_push_check)
        raven_row = QHBoxLayout()
        self.raven_key_edit = QLineEdit()
        self.raven_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.raven_key_edit.setPlaceholderText("API key from ravencolonial.com/user")
        raven_row.addWidget(self.raven_key_edit, 1)
        for text, save in (("Save", True), ("Test", False)):
            btn = QPushButton(text)
            btn.clicked.connect(lambda _c, s=save: self._on_push_key_check(RAVEN, s))
            raven_row.addWidget(btn)
        sh.addLayout(raven_row)
        self.raven_status_label = QLabel()
        sh.addWidget(self.raven_status_label)

        self.edsm_push_check = QCheckBox("Send my journal to EDSM (like the EDMC EDSM plugin)")
        self.edsm_push_check.setChecked(bool(getattr(self.cfg, "edsm_push_enabled", False)))
        self.edsm_push_check.toggled.connect(lambda c: self._on_push_toggled(EDSM, c))
        sh.addWidget(self.edsm_push_check)
        edsm_row = QHBoxLayout()
        self.edsm_name_edit = QLineEdit(getattr(self.cfg, "edsm_commander_name", "") or "")
        self.edsm_name_edit.setPlaceholderText("EDSM commander name")
        edsm_row.addWidget(self.edsm_name_edit)
        self.edsm_key_edit = QLineEdit()
        self.edsm_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edsm_key_edit.setPlaceholderText("API key from edsm.net/settings/api")
        edsm_row.addWidget(self.edsm_key_edit, 1)
        for text, save in (("Save", True), ("Test", False)):
            btn = QPushButton(text)
            btn.clicked.connect(lambda _c, s=save: self._on_push_key_check(EDSM, s))
            edsm_row.addWidget(btn)
        sh.addLayout(edsm_row)
        self.edsm_status_label = QLabel()
        sh.addWidget(self.edsm_status_label)
        st.addWidget(sharing)
        self._push_status.connect(lambda service, msg: self._push_label(service).setText(msg))
        self._restart_pusher(RAVEN)
        self._restart_pusher(EDSM)

        # --- Market search radius ---
        market_row = QHBoxLayout()
        market_label = QLabel("Market search radius:")
        self.market_radius_spin = QSpinBox()
        self.market_radius_spin.setRange(10, 5000)
        self.market_radius_spin.setSingleStep(10)
        self.market_radius_spin.setSuffix(" ly")
        self.market_radius_spin.setValue(int(getattr(self.cfg, "market_search_radius_ly", 100) or 100))
        self.market_radius_spin.valueChanged.connect(self._on_market_radius_changed)
        market_row.addWidget(market_label)
        market_row.addWidget(self.market_radius_spin)
        market_row.addStretch(1)
        st.addLayout(market_row)

        # --- Squadron BGS limits (BGS Tasks tracker) ---
        bgs_row = QHBoxLayout()
        bgs_row.addWidget(QLabel("Squadron BGS limits per tick — missions INF:"))
        self.bgs_limit_tier_spin = QSpinBox()
        self.bgs_limit_tier_spin.setRange(1, 500)
        self.bgs_limit_tier_spin.setValue(int(getattr(self.cfg, "bgs_limit_tier_score", 25) or 25))
        self.bgs_limit_tier_spin.valueChanged.connect(self._on_bgs_limit_tier_changed)
        bgs_row.addWidget(self.bgs_limit_tier_spin)
        bgs_row.addWidget(QLabel("bounties:"))
        self.bgs_limit_bounties_spin = QSpinBox()
        self.bgs_limit_bounties_spin.setRange(1, 2000)
        self.bgs_limit_bounties_spin.setSuffix(" M CR")
        self.bgs_limit_bounties_spin.setValue(int(getattr(self.cfg, "bgs_limit_bounties_cr", 20_000_000) or 20_000_000) // 1_000_000)
        self.bgs_limit_bounties_spin.valueChanged.connect(self._on_bgs_limit_bounties_changed)
        bgs_row.addWidget(self.bgs_limit_bounties_spin)
        bgs_row.addWidget(QLabel("exploration:"))
        self.bgs_limit_exploration_spin = QSpinBox()
        self.bgs_limit_exploration_spin.setRange(1, 2000)
        self.bgs_limit_exploration_spin.setSuffix(" M CR")
        self.bgs_limit_exploration_spin.setValue(int(getattr(self.cfg, "bgs_limit_exploration_cr", 20_000_000) or 20_000_000) // 1_000_000)
        self.bgs_limit_exploration_spin.valueChanged.connect(self._on_bgs_limit_exploration_changed)
        bgs_row.addWidget(self.bgs_limit_exploration_spin)
        bgs_row.addStretch(1)
        bgs_row_widget_note = QLabel(
            "Community guidance, not Frontier numbers — used by the BGS Tasks tracker when the "
            "system's population is unknown (or when population-based targets are off)."
        )
        bgs_row_widget_note.setWordWrap(True)
        bgs_row_widget_note.setStyleSheet("color:#888888; font-size:11px;")
        st.addLayout(bgs_row)
        self.bgs_population_targets_check = QCheckBox(
            "Size Boost targets by system population (SINC BGS Guide: small < 1m, medium 1–25m, large > 25m)"
        )
        self.bgs_population_targets_check.setChecked(bool(getattr(self.cfg, "bgs_population_targets", True)))
        self.bgs_population_targets_check.toggled.connect(self._on_bgs_population_targets_toggled)
        st.addWidget(self.bgs_population_targets_check)
        st.addWidget(bgs_row_widget_note)

        allies_row = QHBoxLayout()
        allies_row.addWidget(QLabel("PowerPlay allies:"))
        self.allied_powers_edit = QLineEdit()
        self.allied_powers_edit.setPlaceholderText("No allies — every other power is a rival")
        self.allied_powers_edit.setToolTip(
            "Comma-separated power names. Allied systems are never shown as Undermining targets, "
            "allied ships are never called out as enemies, and the trade finders' "
            "\"Exclude enemy PowerPlay systems\" keeps them. Your own power is ignored if listed."
        )
        # Only a real edit saves a custom list -- editingFinished also fires
        # on plain focus-out, which must not freeze the automatic default.
        self._allies_edit_dirty = False
        self.allied_powers_edit.textEdited.connect(lambda _t: setattr(self, "_allies_edit_dirty", True))
        self.allied_powers_edit.editingFinished.connect(self._on_allied_powers_edited)
        self.allied_powers_mode_label = QLabel()
        self.allied_powers_mode_label.setStyleSheet("color:#888888; font-size:11px;")
        allies_reset = QPushButton("Automatic (ZYADA)")
        allies_reset.setToolTip("Follow your pledge: when pledged to a ZYADA power (Zemina Torval, Yuri Grom, "
                                "A. Lavigny-Duval (Arissa), Denton Patreus, Aisling Duval), the other four are allies; "
                                "otherwise none.")
        allies_reset.clicked.connect(self._on_allied_powers_reset)
        allies_row.addWidget(self.allied_powers_edit, 1)
        allies_row.addWidget(self.allied_powers_mode_label)
        allies_row.addWidget(allies_reset)
        st.addLayout(allies_row)
        self._allies_field_pledge = None
        self._refresh_allies_field()

        # --- Database compaction (manual — see _on_compact_db_clicked) ---
        st.addWidget(QLabel("Database maintenance"))
        self.compact_db_status_label = QLabel(
            "Stale market data is pruned automatically each day. Reclaiming the freed disk "
            "space and building the Trade Route search index (a one-time speed-up) is a "
            "several-minutes operation that locks the database — run it only when you're "
            "not actively playing, not automatically on every startup."
        )
        self.compact_db_status_label.setWordWrap(True)
        st.addWidget(self.compact_db_status_label)
        compact_row = QHBoxLayout()
        self.compact_db_btn = QPushButton("Compact Database Now")
        self.compact_db_btn.clicked.connect(self._on_compact_db_clicked)
        compact_row.addWidget(self.compact_db_btn)
        compact_row.addStretch(1)
        st.addLayout(compact_row)

        st.addStretch(1)

        # Log tab
        tab_log = QWidget()
        lg = QVBoxLayout(tab_log)
        lg.addWidget(QLabel("Log"))
        lg.addWidget(self.log_box)

        # ── Sidebar/stack registration — grouped by function so a player
        # doesn't have to guess which of 17 alphabetical items to scan for
        # (audit finding, 2026-08-31: a flat alphabetical list gives no hint
        # that BGS status lives under Combat, not Player Faction). Overview
        # stays pinned first, ungrouped, as the home tab; Tools (Voice Cmds/
        # Settings/Log) pinned last. Panels are constructed above in a
        # dependency-safe order (e.g. Mining before Market) independent of
        # this display order.
        #
        # Section headers are inert QListWidget rows (no selection flags, no
        # matching stack page) purely for visual grouping -- they must NOT
        # be counted as sidebar "rows" for navigation purposes, which is why
        # this loop tracks stack_index and sidebar_row separately rather
        # than assuming they're the same number (true before this change,
        # since every sidebar row had exactly one matching stack page).
        self._sidebar_row_to_stack_index: dict[int, int] = {}
        self._sidebar_row_by_name: dict[str, int] = {}

        def _add_header(text: str) -> None:
            # A QLabel with CSS-only padding sized unreliably inside
            # QListWidget.setItemWidget() (confirmed live: text rendered
            # clipped/overflowing its row regardless of item.setSizeHint()).
            # A container QWidget with an explicit fixed height and a
            # layout-margin-based QVBoxLayout lays out predictably instead.
            container = QWidget()
            container.setFixedHeight(30)
            container.setStyleSheet("border-top:1px solid #1c1c1c;")
            v = QVBoxLayout(container)
            v.setContentsMargins(10, 10, 10, 4)
            v.setSpacing(0)
            lbl = QLabel(text.upper())
            lbl.setStyleSheet(
                "color:#FFA733; font-size:11px; font-weight:bold; letter-spacing:1.2px;"
                " background:transparent; border:none;"
            )
            v.addWidget(lbl)
            item = QListWidgetItem()
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setSizeHint(QSize(150, 30))
            self.sidebar.addItem(item)
            self.sidebar.setItemWidget(item, container)

        def _add_panel(widget, name: str) -> None:
            stack_index = self.stack.count()
            self.stack.addWidget(widget)
            self.sidebar.addItem(name)
            sidebar_row = self.sidebar.count() - 1
            self._sidebar_row_to_stack_index[sidebar_row] = stack_index
            self._sidebar_row_by_name[name] = sidebar_row
            if name == "Market":
                self._market_tab_row = sidebar_row
            elif name == "Overview":
                self._overview_tab_row = sidebar_row

        _add_panel(self.overview_panel, "Overview")

        _add_header("Exploration")
        _add_panel(self.exploration_panel, "Exploration")
        _add_panel(self.exobiology_panel, "Exobiology")
        _add_panel(self.intel_panel, "Intel")

        _add_header("Combat & PP")
        _add_panel(self.combat_panel, "Combat")
        _add_panel(self.powerplay_panel, "PowerPlay")

        _add_header("Trade")
        _add_panel(self.market_panel, "Market")
        _add_panel(self.trade_route_panel, "Trade Routes")
        _add_panel(self.mining_panel, "Mining")
        _add_panel(self.materials_panel, "Materials")
        _add_panel(self.engineering_panel, "Engineering")

        _add_header("Fleet & Faction")
        _add_panel(self.fleet_carrier_panel, "Fleet Carrier")
        _add_panel(self.player_faction_panel, "Player Faction")
        _add_panel(self.colonisation_panel, "Colonisation")

        _add_header("Tools")
        _add_panel(self.voice_commands_panel, "Voice Cmds")
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setWidget(tab_settings)
        _add_panel(settings_scroll, "Settings")
        _add_panel(tab_log, "Log")

        btn_browse.clicked.connect(self._browse_journal_dir)
        self.settings_journal_edit.editingFinished.connect(self._on_settings_journal_changed)

        # ---- Intel hint suppression (show once per system change) ----
        self._last_intel_system_key: str = ""

        # ---- UI refresh debounce (journal bursts can be spammy) ----
        self._hud_refresh_pending = False
        self._hud_refresh_timer = QTimer(self)
        self._hud_refresh_timer.setSingleShot(True)
        self._hud_refresh_timer.timeout.connect(self._do_hud_refresh)

        # Sidebar navigation — Overview is the intended home tab regardless
        # of its position in the grouped list. Routed through
        # _sidebar_row_to_stack_index rather than a direct connect since
        # section-header rows occupy a sidebar row with no matching stack
        # page (see the registration loop above); a header row can't
        # actually become current (NoItemFlags), but the indirection is
        # what keeps a real item's row number correctly mapped to its
        # stack page now that they're no longer numerically identical.
        self.sidebar.currentRowChanged.connect(self._on_sidebar_row_changed)
        self.sidebar.setCurrentRow(self._overview_tab_row)
        self._refresh_hud()
        # QTimer.start() fires its first timeout 20 minutes from now, not
        # immediately — without this, _faction_name (and everything gated
        # on it, e.g. the faction-controlled stations lookup) stays unset
        # for up to 20 minutes after every app start.
        self._refresh_player_faction()
        self._maybe_start_edsm_powerplay_refresh()
        self._maybe_start_fdev_powerplay_refresh()
        self._maybe_start_guardian_ruins_refresh()
        self._maybe_start_edastro_poi_refresh()
        self._maybe_start_market_prune()
        self._maybe_start_search_index_build()
        self._start_eddn_listener()
        # Always running, not just when today's initial check found the
        # cache stale -- see the timer's own comment: utc_today() moves
        # at UTC midnight regardless of session length, so this needs to keep
        # polling for the rest of the app's lifetime, not stop once fresh.
        self._edsm_powerplay_retry_timer.start()
        self._fdev_powerplay_retry_timer.start()
        self._guardian_ruins_retry_timer.start()
        self._market_prune_retry_timer.start()
        if auto_start:
            self._auto_start_if_configured()

        self.tts = TTSEngine(
            rate=getattr(self.cfg, "tts_rate", 175),
            volume=getattr(self.cfg, "tts_volume", 0.9),
            voice_index=getattr(self.cfg, "tts_voice_index", 0),
        )
        self.tts.load_from_config(self.cfg)
        self.tts.set_output_device(self.voice_commands_panel.output_device())
        self.tts.start()
        self._tts_spoken_ships: set = set()  # pilot|ship keys spoken this system
        self._tts_spoken_signal_bodies: set = set()  # body keys with signals already announced this system
        self._tts_fss_complete_systems: set = set()  # system_address values already announced "FSS complete"
        self._tts_phenomena_announced: set = set()  # signal names already announced this system
        self._tts_megaship_announced: set = set()  # megaship keys already announced this system
        self._eddn_pending_reading: tuple | None = None   # see _on_eddn_current_system
        self._tts_cnb_announced: set = set()  # compromised nav beacon keys already announced this system
        self._tts_ship_cooldown_until: float = 0.0  # monotonic timestamp
        self._tts_under_attack_cooldown_until: float = 0.0
        self._commander_quip_cooldown_until: float = 0.0
        self._replaying: bool = False  # True during journal bootstrap; suppresses all TTS
        self._enrich_thread: QThread | None = None
        self._enrich_worker: _SpanshEnrichWorker | None = None
        # One-slot last-wins queue for the enrich (fetch) step, mirroring
        # _spansh_save_pending below -- a rapid A->B jump inside the ~3s
        # Spansh round-trip previously just silently dropped B's fetch
        # (the busy-thread guard returned with no retry scheduled) and
        # threw away A's completed-but-now-irrelevant result. Confirmed
        # live (2026-09-20): not a freeze/crash, self-heals on revisit,
        # but wastes an API call and leaves B's Exploration tab
        # personal-scan-only until then.
        self._spansh_enrich_pending: tuple[str, int] | None = None  # (system_name, system_address)
        self._spansh_save_thread: QThread | None = None
        self._spansh_save_worker: _SpanshSaveWorker | None = None
        self._market_save_thread: QThread | None = None
        self._market_save_worker: _MarketSaveWorker | None = None
        # One-slot last-wins queue: if enrichment finishes while a save is
        # still running, keep the newest (system_address, bodies) and start
        # it when the current save finishes -- do not drop the payload.
        self._spansh_save_pending: tuple[int, list] | None = None
        self._ring_gap_thread: QThread | None = None
        self._ring_gap_worker: _SpanshRingWorker | None = None

        # Voice command listener — only started if enabled in settings
        self._voice_cmd_models_dir = app_dir / "models"
        self._voice_cmd_worker = None
        self._voice_cmd_thread = None
        self._ptt_capturing = False
        self._ship_dispatcher = ShipCommandDispatcher()
        # "All systems online." must wait for BOTH the full startup sequence
        # (splash closed, window shown, watchers started) AND the voice
        # listener — announcing during the loading screen would falsely
        # signal that all module loads had already completed.
        self._startup_complete   = False
        self._voice_ready        = False
        self._online_announced   = False
        if bool(getattr(self.cfg, "voice_commands_enabled", False)):
            self._start_voice_commands()

        # Elite Dangerous writes a Shutdown journal event on clean exit.
        # The app intentionally stays open afterwards (the user may still
        # want it for reviewing data or improvements) — all TTS channels
        # are silenced instead; see _on_journal_shutdown.

        # Populate voice combo now that TTS engine is ready
        self._populate_voice_combo()

        # Slow full-journal-history scanners (bounties, combat bonds,
        # squadron, carrier, missions, visited megaships) run off the main
        # thread so they don't block the window from appearing — see
        # _StartupHistoryScanWorker's docstring. QThread kept as an
        # instance attribute for the app's lifetime, same reasoning as
        # every other background worker in this file.
        self._startup_history_thread = QThread()
        self._startup_history_worker = _StartupHistoryScanWorker(getattr(self.cfg, "journal_dir", None))
        self._startup_history_worker.moveToThread(self._startup_history_thread)
        self._startup_history_thread.started.connect(self._startup_history_worker.run)
        self._startup_history_worker.finished.connect(self._on_startup_history_scan_finished)
        self._startup_history_worker.finished.connect(self._startup_history_thread.quit, Qt.ConnectionType.DirectConnection)
        self._startup_history_thread.start()

    def _on_startup_history_scan_finished(self, result: dict) -> None:
        """Mirrors the field assignments that used to run synchronously in
        __init__ before active bounties/combat bonds/squadron/carrier/
        missions/visited megaships moved to _StartupHistoryScanWorker."""
        self.state.active_bounties = result["active_bounties"]
        self.state.bounty_last_commit = result.get("bounty_last_commit") or {}
        self.state.active_fines = result["active_fines"]

        combat_unsold_total = result["combat_unsold_total"]
        if combat_unsold_total is not None:
            self.state.combat_unsold_total = combat_unsold_total
        active_combat_bonds = result.get("active_combat_bonds")
        if active_combat_bonds is not None:
            self.state.active_combat_bonds = active_combat_bonds

        squadron_rec = result["squadron_rec"]
        if squadron_rec:
            self.state.squadron_name = squadron_rec.get("name")
            self.state.squadron_rank = squadron_rec.get("rank")
            self.state.squadron_rank_history = squadron_rec.get("rank_history") or []
            self.state.squadron_trophies = int(squadron_rec.get("trophies", 0) or 0)
            self.state.squadron_status = squadron_rec.get("status")
            self.state.squadron_status_timestamp = squadron_rec.get("status_timestamp")
            set_squadron_membership_since(
                membership_since(self.state.squadron_status, self.state.squadron_status_timestamp))

        # The login "Powerplay" event isn't in the startup replay (it comes
        # before the last jump); recover the pledge from history unless a
        # live event already set it.
        pp_pledge = result.get("pp_pledge")
        if pp_pledge and pp_pledge.get("power") and not getattr(self.state, "pp_power", None):
            self.state.pp_power = pp_pledge["power"]
            if self.state.pp_rank is None:
                self.state.pp_rank = pp_pledge.get("rank")
            if self.state.pp_merits is None:
                self.state.pp_merits = pp_pledge.get("merits")
            self._refresh_powerplay()
            self._refresh_bgs_task_hint()

        for name, when in (result.get("pp_last_collect") or {}).items():
            # a live collection since startup is newer -- keep it
            if when > self.state.pp_last_collect.get(name, ""):
                self.state.pp_last_collect[name] = when
                where = (result.get("pp_collect_system") or {}).get(name)
                if where:
                    self.state.pp_collect_system[name] = where
                batch = (result.get("pp_collect_batch") or {}).get(name)
                if batch:
                    self.state.pp_collect_batch[name] = batch

        for system, rec in (result.get("pp_deliveries") or {}).items():
            current = self.state.pp_deliveries.get(system)
            if not current or rec["timestamp"] > current.get("timestamp", ""):
                self.state.pp_deliveries[system] = rec

        if result.get("conflict_history") or result.get("control_history"):
            try:
                with self.repo.db.deferred_commit():
                    added = sum(self.repo.record_pp_progress(addr, prog, ts, "journal")
                                for addr, ts, prog in result["conflict_history"])
                    added_c = sum(self.repo.record_pp_control(addr, ts, st, r, u, c, "journal")
                                  for addr, ts, st, r, u, c in result.get("control_history") or [])
                if added or added_c:
                    log.info("Recorded %d acquisition / %d control change(s) from journal history", added, added_c)
            except Exception:
                log.exception("Failed to record acquisition progress history")

        if result.get("conflict_progress"):
            try:
                filled = self.repo.backfill_conflict_progress(result["conflict_progress"])
                if filled:
                    log.info("Recovered acquisition progress for %d visited system(s)", filled)
            except Exception:
                log.exception("Failed to backfill acquisition progress")

        carrier_rec = result["carrier_rec"]
        if carrier_rec:
            self.state.carrier_owned_market_id = carrier_rec.carrier_owned_market_id
            self.state.carrier_market_id = carrier_rec.carrier_market_id
            self.state.carrier_callsign = carrier_rec.carrier_callsign
            self.state.carrier_name = carrier_rec.carrier_name
            self.state.carrier_docking_access = carrier_rec.carrier_docking_access
            self.state.carrier_allow_notorious = carrier_rec.carrier_allow_notorious
            self.state.carrier_fuel_level = carrier_rec.carrier_fuel_level
            self.state.carrier_jump_range_curr = carrier_rec.carrier_jump_range_curr
            self.state.carrier_jump_range_max = carrier_rec.carrier_jump_range_max
            self.state.carrier_pending_decommission = carrier_rec.carrier_pending_decommission
            self.state.carrier_space_usage = carrier_rec.carrier_space_usage
            self.state.carrier_finance = carrier_rec.carrier_finance
            self.state.carrier_current_system = carrier_rec.carrier_current_system
            self.state.carrier_next_jump_system = carrier_rec.carrier_next_jump_system
            self.state.carrier_next_jump_body = carrier_rec.carrier_next_jump_body
            self.state.carrier_trade_orders = carrier_rec.carrier_trade_orders
            self.state.squadron_carrier = carrier_rec.squadron_carrier

        self.state.active_missions = result["active_missions"]

        visited_megaships = result.get("visited_megaships")
        if visited_megaships:
            self.megaship_tracker.merge_seen(visited_megaships)

        # startup data is loaded and stays: keep it out of every later full collection
        import gc
        gc.collect()
        gc.freeze()

        self._refresh_hud()

    def load_current_system_data(self):
        self.system_data_loader.load_current_system_data()

    def _start_eddn_listener(self):
        if self._eddn_thread and self._eddn_thread.isRunning():
            return

        # Watch EDDN's network-wide Factions array for the squadron-aligned
        # faction, if any — lets us build presence data for systems the
        # player never personally visits (Inara/EDSM do the same thing from
        # the same feed), fixed at listener-start time since this rarely
        # changes mid-session.
        watched_factions = set()
        try:
            overview = self.repo.get_player_faction_overview()
            if overview and overview.get("faction_name"):
                watched_factions.add(overview["faction_name"])
        except Exception:
            log.exception("Failed to load squadron faction name for EDDN watch list")

        self._eddn_worker = EddnPowerPlayWorker(watched_factions=watched_factions,
                                                relay_url=getattr(self.cfg, "eddn_relay_url", "") or "")
        self._eddn_thread = QThread()
        self._eddn_worker.moveToThread(self._eddn_thread)
        self._eddn_thread.started.connect(self._eddn_worker.run)
        self._eddn_worker.system_seen.connect(self._on_eddn_system_seen)
        self._eddn_worker.conflict_progress_seen.connect(self.eddn_powerplay.ingest_conflict_progress)
        self._eddn_worker.conflict_progress_seen.connect(self._on_eddn_conflict_progress)
        self._eddn_worker.control_seen.connect(self._on_eddn_control)
        self._eddn_worker.system_coords_seen.connect(self.eddn_market_cache.on_coords_seen)
        self._eddn_worker.commodity_seen.connect(self.eddn_market_cache.on_commodity_message)
        self._eddn_worker.faction_seen.connect(self.eddn_market_cache.on_faction_seen)
        self._eddn_worker.current_system_seen.connect(self._on_eddn_current_system)
        self._eddn_worker.station_seen.connect(self.eddn_market_cache.on_station_seen)
        self._eddn_worker.codex_entry_seen.connect(self.eddn_market_cache.on_codex_entry_seen)
        self._eddn_worker.fcmaterials_seen.connect(self.eddn_market_cache.on_fcmaterials_message)
        self._eddn_worker.bgs_status_seen.connect(self.eddn_market_cache.on_bgs_status_seen)
        self._eddn_worker.res_signal_seen.connect(self.eddn_market_cache.on_res_signal_seen)
        self._eddn_worker.body_signals_seen.connect(self.eddn_market_cache.on_body_signals_seen)
        self._eddn_worker.system_profile_seen.connect(self.eddn_market_cache.on_system_profile_seen)
        self._eddn_worker.body_scan_seen.connect(self.eddn_market_cache.on_body_scan_seen)
        self._eddn_worker.faction_names_seen.connect(self.eddn_market_cache.on_faction_names_seen)
        self._eddn_worker.system_visit_seen.connect(self.eddn_market_cache.on_system_visit_seen)
        self._eddn_worker.tick_detected.connect(self._on_eddn_tick_detected)
        self._eddn_worker.feed_source.connect(self._on_eddn_feed_source)
        # the detector's readings survive restarts (else it's blind for hours after one)
        self._eddn_worker.tick_detector.state_path = self._game_version_path.parent / "tick_detector_state.json.gz"
        try:
            stored_ticks = self.repo.get_bgs_ticks()
            self._eddn_worker.tick_detector.set_last_tick(stored_ticks[-1] if stored_ticks else None)
        except Exception:
            log.exception("Failed to seed the EDDN tick detector")
        self._refresh_expansion_watch()
        self._eddn_thread.start()
        self._eddn_save_timer.start()
        self._market_flush_timer.start()
        self._wal_checkpoint_timer.start()
        log.info("EDDN PowerPlay listener started")
        hub_url = str(getattr(self.cfg, "eddatahub_url", "") or "")
        if hub_url:
            from datetime import datetime, timezone
            self._market_catchup_worker = _HubMarketCatchUpWorker(
                self.repo.db.db_path, hub_url, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
            self._market_catchup_thread = QThread()
            self._market_catchup_worker.moveToThread(self._market_catchup_thread)
            self._market_catchup_thread.started.connect(self._market_catchup_worker.run)
            self._market_catchup_worker.finished.connect(self._market_catchup_thread.quit,
                                                         Qt.ConnectionType.DirectConnection)
            self._market_catchup_thread.start()

    def _stop_eddn_listener(self):
        if self._eddn_worker:
            self._eddn_worker.stop()
        if self._eddn_thread:
            self._eddn_thread.quit()
            # 2 s once ran out (2026-10-29): the listener's exit save alone takes ~0.6 s
            self._eddn_thread.wait(10000)
        self._eddn_worker = None
        self._eddn_thread = None
        self._eddn_save_timer.stop()
        self.eddn_powerplay.save()
        self._market_flush_timer.stop()
        self._wal_checkpoint_timer.stop()
        # Stop the outbound publisher too — drain its queue and join, so
        # neither queued messages nor a pending 60s retry timer outlive
        # app close (timers are daemon, so exit can't hang either way).
        try:
            self.eddn_publisher.stop()
        except Exception:
            log.exception("Failed to stop EDDN publisher")
        for pusher in (self._raven_pusher, self._edsm_pusher):
            if pusher:
                pusher.stop()
        # Wait for any in-flight background flush to finish before the
        # synchronous flush below, so the two never write to the DB
        # concurrently (separate connections → SQLite lock contention).
        if self._flush_thread and self._flush_thread.isRunning():
            self._flush_thread.wait(5000)
        if self._wal_checkpoint_thread and self._wal_checkpoint_thread.isRunning():
            self._wal_checkpoint_thread.wait(5000)
        # Drain whatever the timer hasn't written yet (up to 45s of buffered
        # EDDN sightings) — without this, closing the app silently drops
        # them. Synchronous, main-thread, own-repo-connection flush is
        # exactly what EddnMarketCache.flush() exists for (see its
        # docstring); blocking briefly at shutdown is acceptable.
        try:
            self.eddn_market_cache.flush()
        except Exception:
            log.exception("Failed to flush EDDN market cache at shutdown")
        log.info("EDDN PowerPlay listener stopped")

    def _on_eddn_system_seen(self, id64: int, power: str, power_state: str, timestamp: str):
        self.eddn_powerplay.ingest(id64, power, power_state, timestamp)

    def _maybe_start_edsm_powerplay_refresh(self):
        if not self.edsm_powerplay.is_stale():
            return
        if self._edsm_powerplay_thread and self._edsm_powerplay_thread.isRunning():
            return

        log.info("EDSM PowerPlay cache is stale — refreshing in background")
        self._edsm_powerplay_worker = _EdsmPowerPlayRefreshWorker(self.edsm_powerplay)
        self._edsm_powerplay_thread = QThread()
        self._edsm_powerplay_worker.moveToThread(self._edsm_powerplay_thread)
        self._edsm_powerplay_thread.started.connect(self._edsm_powerplay_worker.run)
        self._edsm_powerplay_worker.finished.connect(self._on_edsm_powerplay_refreshed)
        self._edsm_powerplay_worker.finished.connect(self._edsm_powerplay_thread.quit, Qt.ConnectionType.DirectConnection)
        self._edsm_powerplay_thread.start()

    def _on_edsm_powerplay_refreshed(self, ok: bool):
        if ok:
            log.info("EDSM PowerPlay cache refresh complete")
        else:
            log.warning("EDSM PowerPlay cache refresh failed — will retry later")
        # Timer keeps running either way -- see its own comment: it's now
        # a continuous "did the calendar day roll over" poll for the rest
        # of the app's lifetime, not a one-shot retry-until-fresh loop.

    def _maybe_start_fdev_powerplay_refresh(self):
        if not self.fdev_powerplay.is_stale():
            return
        if self._fdev_powerplay_thread and self._fdev_powerplay_thread.isRunning():
            return

        log.info("Frontier PowerPlay cache is stale — refreshing in background")
        self._fdev_powerplay_worker = _FdevPowerPlayRefreshWorker(self.fdev_powerplay)
        self._fdev_powerplay_thread = QThread()
        self._fdev_powerplay_worker.moveToThread(self._fdev_powerplay_thread)
        self._fdev_powerplay_thread.started.connect(self._fdev_powerplay_worker.run)
        self._fdev_powerplay_worker.finished.connect(self._on_fdev_powerplay_refreshed)
        self._fdev_powerplay_worker.finished.connect(self._fdev_powerplay_thread.quit, Qt.ConnectionType.DirectConnection)
        self._fdev_powerplay_thread.start()

    def _on_fdev_powerplay_refreshed(self, ok: bool):
        if ok:
            log.info("Frontier PowerPlay cache refresh complete")
        else:
            log.warning("Frontier PowerPlay cache refresh failed — will retry later")

    def _maybe_start_guardian_ruins_refresh(self):
        if not self.guardian_ruins.is_stale():
            return
        if self._guardian_ruins_thread and self._guardian_ruins_thread.isRunning():
            return

        log.info("Guardian ruins cache is stale — refreshing in background")
        self._guardian_ruins_worker = _GuardianRuinsRefreshWorker(self.guardian_ruins)
        self._guardian_ruins_thread = QThread()
        self._guardian_ruins_worker.moveToThread(self._guardian_ruins_thread)
        self._guardian_ruins_thread.started.connect(self._guardian_ruins_worker.run)
        self._guardian_ruins_worker.finished.connect(self._on_guardian_ruins_refreshed)
        self._guardian_ruins_worker.finished.connect(self._guardian_ruins_thread.quit, Qt.ConnectionType.DirectConnection)
        self._guardian_ruins_thread.start()

    def _on_guardian_ruins_refreshed(self, ok: bool):
        if ok:
            log.info("Guardian ruins cache refresh complete")
        else:
            log.warning("Guardian ruins cache refresh failed — will retry later")

    def _maybe_start_edastro_poi_refresh(self):
        if not self.edastro_poi.is_stale():
            return
        if self._edastro_poi_thread and self._edastro_poi_thread.isRunning():
            return

        log.info("EDAstro POI cache is stale — refreshing in background")
        self._edastro_poi_worker = _EdAstroPoiRefreshWorker(self.edastro_poi)
        self._edastro_poi_thread = QThread()
        self._edastro_poi_worker.moveToThread(self._edastro_poi_thread)
        self._edastro_poi_thread.started.connect(self._edastro_poi_worker.run)
        self._edastro_poi_worker.finished.connect(self._on_edastro_poi_refreshed)
        self._edastro_poi_worker.finished.connect(self._edastro_poi_thread.quit, Qt.ConnectionType.DirectConnection)
        self._edastro_poi_thread.start()

    def _on_edastro_poi_refreshed(self, ok: bool):
        if ok:
            log.info("EDAstro POI cache refresh complete")
            self._refresh_exploration()
        else:
            log.warning("EDAstro POI cache refresh failed — will retry later")

    def _maybe_start_market_prune(self):
        """Once/day is plenty — the prune thresholds are 21 days for
        market_prices and 7 days for fleet_carrier_materials, so pruning
        more often would rarely find anything new to delete."""
        today = utc_today().isoformat()
        if getattr(self.cfg, "last_market_prune_date", None) == today:
            return
        if self._market_prune_thread and self._market_prune_thread.isRunning():
            return

        log.info("Pruning stale market_prices (>21d) and fleet_carrier_materials (>7d) rows in background")
        self._market_prune_worker = _MarketPruneWorker(self.repo.db.db_path)
        self._market_prune_thread = QThread()
        self._market_prune_worker.moveToThread(self._market_prune_thread)
        self._market_prune_thread.started.connect(self._market_prune_worker.run)
        self._market_prune_worker.finished.connect(self._on_market_prune_finished)
        self._market_prune_worker.finished.connect(self._market_prune_thread.quit, Qt.ConnectionType.DirectConnection)
        self._market_prune_thread.start()

    def _on_market_prune_finished(self, deleted: int) -> None:
        log.info("Prune complete: %d stale rows removed (market_prices + fleet_carrier_materials)", deleted)
        self.cfg.last_market_prune_date = utc_today().isoformat()
        self.cfg_store.save(self.cfg)

    def _maybe_start_search_index_build(self):
        """One-shot, not once/day like the prune worker -- CREATE INDEX IF
        NOT EXISTS makes every run after the first an instant no-op, so
        there's nothing to re-check daily. search_indexes_ensured just
        skips even that no-op check (and the worker/thread spin-up) on
        every future startup once it's confirmed done."""
        if getattr(self.cfg, "search_indexes_ensured", False):
            return
        if self._search_index_thread and self._search_index_thread.isRunning():
            return

        log.info("Building market_prices/system_coords search indexes in background (first run only)")
        self._search_index_worker = _SearchIndexWorker(self.repo.db.db_path)
        self._search_index_thread = QThread()
        self._search_index_worker.moveToThread(self._search_index_thread)
        self._search_index_thread.started.connect(self._search_index_worker.run)
        self._search_index_worker.finished.connect(self._on_search_index_build_finished)
        self._search_index_worker.finished.connect(self._search_index_thread.quit, Qt.ConnectionType.DirectConnection)
        self._search_index_thread.start()

    def _on_search_index_build_finished(self) -> None:
        log.info("Search index build complete")
        self.cfg.search_indexes_ensured = True
        self.cfg_store.save(self.cfg)

    def _on_compact_db_clicked(self) -> None:
        if self._market_vacuum_thread and self._market_vacuum_thread.isRunning():
            return
        self.compact_db_btn.setEnabled(False)
        self.compact_db_status_label.setText(
            "Compacting — this can take several minutes on a large database and will pause "
            "other database activity while it runs. Don't close the app."
        )
        self._market_vacuum_worker = _MarketVacuumWorker(self.repo.db.db_path)
        if self._market_vacuum_thread is not None:
            self._market_vacuum_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._market_vacuum_thread = QThread()
        self._market_vacuum_worker.moveToThread(self._market_vacuum_thread)
        self._market_vacuum_thread.started.connect(self._market_vacuum_worker.run)
        self._market_vacuum_worker.finished.connect(self._on_compact_db_finished)
        self._market_vacuum_worker.finished.connect(self._market_vacuum_thread.quit, Qt.ConnectionType.DirectConnection)
        self._market_vacuum_thread.start()

    def _on_compact_db_finished(self, ok: bool, message: str) -> None:
        self.compact_db_btn.setEnabled(True)
        self.compact_db_status_label.setText(message)

    def _maybe_alert_engineering_materials(self):
        """
        Once per system entry: if a material still short for the wishlist
        has a known farming location in the current system, speak a
        heads-up and show a banner on the Overview tab.
        """
        system_name = (getattr(self.state, "system", None) or "").strip()
        if not system_name:
            return
        try:
            shortfall = self.engineering_panel.missing_materials_for_wishlist()
        except Exception:
            return
        if not shortfall:
            return

        hits = []
        for symbol in shortfall:
            display = self.engineering_blueprints.material_name(symbol)
            for rec in self.farming_locations.get_for_material(display):
                if (rec.get("system") or "").strip().lower() == system_name.lower():
                    hits.append(display)
                    break

        if not hits:
            return

        for display in hits[:2]:  # cap announcements — avoid stacking too many at once
            self.tts.speak(EngineeringPhrases.material_nearby(display), priority=5)
        self.overview_panel.set_engineering_alert(hits)

    def _maybe_start_canonn_refresh(self):
        system_name = getattr(self.state, "system", None) or ""
        if not system_name:
            return
        if self._canonn_thread and self._canonn_thread.isRunning():
            return

        cmdr = getattr(self.state, "commander", None) or ""
        odyssey = bool(getattr(self.state, "odyssey", True))
        x = float(getattr(self.state, "system_x", 0.0) or 0.0)
        y = float(getattr(self.state, "system_y", 0.0) or 0.0)
        z = float(getattr(self.state, "system_z", 0.0) or 0.0)

        self._canonn_worker = _CanonnRefreshWorker(self.canonn_client, system_name, odyssey, cmdr, x, y, z)
        if self._canonn_thread is not None:
            self._canonn_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._canonn_thread = QThread()
        self._canonn_worker.moveToThread(self._canonn_thread)
        self._canonn_thread.started.connect(self._canonn_worker.run)
        self._canonn_worker.finished.connect(self._on_canonn_refreshed)
        self._canonn_worker.finished.connect(self._canonn_thread.quit, Qt.ConnectionType.DirectConnection)
        self._canonn_thread.start()

    def _on_canonn_refreshed(self, poi, poi_error: str, challenge: dict, challenge_error: str):
        if poi_error:
            log.warning("Canonn POI fetch failed: %s", poi_error)
        else:
            self._canonn_poi = poi
        if challenge_error:
            log.warning("Canonn nearest-challenge fetch failed: %s", challenge_error)
        else:
            self._canonn_challenge = challenge
        try:
            self.overview_panel.set_canonn_intel(self._canonn_poi, self._canonn_challenge)
        except Exception:
            log.exception("Failed to update Canonn intel card")
        try:
            self._refresh_exobiology()
        except Exception:
            log.exception("Failed to refresh Exobiology tab with Canonn data")

    def _maybe_start_spansh_enrichment(self):
        system_name    = getattr(self.state, "system",         None) or ""
        system_address = getattr(self.state, "system_address", None)
        log.info("Spansh enrich check: system=%r addr=%s", system_name, system_address)
        if not system_name or not isinstance(system_address, int):
            return

        real_count     = self.repo.count_real_bodies(system_address)
        expected_count = getattr(self.state, "system_body_count", None)
        if isinstance(expected_count, int) and expected_count > 0 and real_count >= expected_count:
            return

        spansh_cached = self.repo.count_spansh_bodies(system_address)
        if spansh_cached > 0:
            return

        if self._enrich_thread and self._enrich_thread.isRunning():
            # Last-wins: keep the newest (system_name, system_address) so
            # it starts the moment the in-flight fetch's finished signal
            # arrives, instead of silently never retrying until the
            # player happens to revisit this system later.
            self._spansh_enrich_pending = (system_name, system_address)
            return

        self._start_spansh_enrich(system_name, system_address)

    def _start_spansh_enrich(self, system_name: str, system_address: int) -> None:
        """Kick a Spansh enrich (fetch) worker. Caller must ensure no enrich is running
        (isRunning() == False) before calling this.

        That check alone isn't quite enough to safely drop the reference to
        the OLD self._enrich_thread below, though: isRunning() going False
        only means the old thread's quit() was requested and processed --
        Qt's own internal "still running" teardown flag can settle a hair
        later than that. Reassigning self._enrich_thread here drops the
        last Python reference to the old QThread; if a reference cycle
        (self -> worker -> Qt connection -> bound slot -> self, formed by
        the .connect() calls below) delays that object's actual collection
        to CPython's unpredictable cyclic GC pass instead of immediate
        refcounting, the old QThread's C++ destructor can end up running at
        a totally arbitrary later moment -- confirmed live (2026-09-21) as
        a "QThread: Destroyed while thread '' is still running" fatal, a
        different crash site than the one fixed 2026-09-20 (see
        _on_spansh_enrichment's docstring) but the same underlying class of
        bug. .wait() blocks until Qt confirms the thread has ACTUALLY,
        fully stopped -- a no-op if it already has (the overwhelmingly
        common case here, since callers already checked isRunning()), so
        this costs nothing in the normal case while closing the race
        entirely in the rare one.
        """
        if self._enrich_thread is not None:
            self._enrich_thread.wait()
        log.info("Spansh enrich starting for %r (%d)", system_name, system_address)
        self._enrich_worker = _SpanshEnrichWorker(system_name, system_address)
        self._enrich_thread = QThread()
        self._enrich_worker.moveToThread(self._enrich_thread)
        self._enrich_thread.started.connect(self._enrich_worker.run)
        self._enrich_worker.finished.connect(self._on_spansh_enrichment)
        self._enrich_worker.finished.connect(self._enrich_thread.quit, Qt.ConnectionType.DirectConnection)
        self._enrich_thread.start()

    def _start_spansh_save(self, system_address: int, bodies: list) -> None:
        """Kick a Spansh body-save worker. Caller must ensure no save is running.
        See _start_spansh_enrich's docstring for why the .wait() below is needed
        even after that check -- same race, same fix, other thread pair."""
        if self._spansh_save_thread is not None:
            self._spansh_save_thread.wait()
        self._spansh_save_worker = _SpanshSaveWorker(self.repo.db.db_path, system_address, bodies)
        self._spansh_save_thread = QThread()
        self._spansh_save_worker.moveToThread(self._spansh_save_thread)
        self._spansh_save_thread.started.connect(self._spansh_save_worker.run)
        self._spansh_save_worker.finished.connect(self._on_spansh_saved)
        self._spansh_save_worker.finished.connect(self._spansh_save_thread.quit, Qt.ConnectionType.DirectConnection)
        self._spansh_save_thread.start()

    def _on_spansh_enrichment(self, bodies: list, error: str, system_address: int):
        if error:
            log.warning("Spansh enrichment failed: %s", error)
        current_address = getattr(self.state, "system_address", None)
        if current_address == system_address and bodies:
            if self._spansh_save_thread and self._spansh_save_thread.isRunning():
                # Last-wins: keep newest payload for when the current save finishes.
                self._spansh_save_pending = (system_address, bodies)
            else:
                self._start_spansh_save(system_address, bodies)

        # A rapid jump away from system_address while this fetch was still
        # in flight may have queued a newer system's enrich request (see
        # _maybe_start_spansh_enrichment) -- start it once the thread slot
        # this just occupied is actually free, whether or not the fetch
        # above was usable.
        #
        # Deferred via QTimer.singleShot(0, ...) rather than called
        # directly here -- confirmed live (2026-09-20) as a Qt fatal crash
        # ("QThread: Destroyed while thread '' is still running") calling
        # _start_spansh_enrich() synchronously from this slot: this method
        # is the FIRST of two slots connected to the same worker.finished
        # signal (the second being self._enrich_thread.quit, bound to the
        # thread that just finished). Starting a new enrich here
        # reassigns self._enrich_thread/self._enrich_worker to brand-new
        # objects *before* that still-pending quit() slot for the OLD
        # thread has run its course, racing the old thread's own
        # shutdown. Deferring to the next event-loop tick lets that
        # signal's dispatch (including the old thread's quit) fully
        # unwind first.
        pending = self._spansh_enrich_pending
        self._spansh_enrich_pending = None
        if not pending:
            return
        pending_name, pending_address = pending
        QTimer.singleShot(0, lambda: self._retry_pending_spansh_enrich(pending_name, pending_address))

    def _retry_pending_spansh_enrich(self, system_name: str, system_address: int) -> None:
        if getattr(self.state, "system_address", None) != system_address:
            return
        if self._enrich_thread and self._enrich_thread.isRunning():
            # Another enrich already started in the interim -- let it run;
            # if it's for a different system, this one is simply dropped
            # rather than re-queued indefinitely.
            return
        self._start_spansh_enrich(system_name, system_address)

    def _on_spansh_saved(self, system_address: int):
        # Diagnostic (2026-09-13): confirms the save worker's finished
        # signal actually arrived and which branch it took -- see
        # merge_new_spansh_bodies's own log line for what happened next.
        current_address = getattr(self.state, "system_address", None)
        log.info(
            "_on_spansh_saved: system_address=%s current_state_address=%s",
            system_address, current_address,
        )
        if current_address == system_address:
            self.system_data_loader.merge_new_spansh_bodies(system_address)
        # Deferred for the same reason as _retry_pending_spansh_enrich
        # above -- this is the first of two slots on the same
        # worker.finished signal (the second, self._spansh_save_thread.quit,
        # is still pending against the OLD thread when this runs), and
        # this file already has one confirmed-live crash from starting a
        # new QThread synchronously in that position.
        pending = self._spansh_save_pending
        self._spansh_save_pending = None
        if not pending:
            return
        pending_address, pending_bodies = pending
        QTimer.singleShot(0, lambda: self._retry_pending_spansh_save(pending_address, pending_bodies))

    def _retry_pending_spansh_save(self, system_address: int, bodies: list) -> None:
        if getattr(self.state, "system_address", None) != system_address or not bodies:
            return
        if self._spansh_save_thread and self._spansh_save_thread.isRunning():
            self._spansh_save_pending = (system_address, bodies)
            return
        self._start_spansh_save(system_address, bodies)

    def _maybe_start_ring_hotspot_check(self):
        system_address = getattr(self.state, "system_address", None)
        if not isinstance(system_address, int):
            return
        if system_address in self._spansh_rings_by_system:
            return  # already checked this system this session
        if self._ring_gap_thread and self._ring_gap_thread.isRunning():
            return

        self._ring_gap_worker = _SpanshRingWorker(system_address)
        if self._ring_gap_thread is not None:
            self._ring_gap_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._ring_gap_thread = QThread()
        self._ring_gap_worker.moveToThread(self._ring_gap_thread)
        self._ring_gap_thread.started.connect(self._ring_gap_worker.run)
        self._ring_gap_worker.finished.connect(self._on_ring_hotspot_gap_result)
        self._ring_gap_worker.finished.connect(self._ring_gap_thread.quit, Qt.ConnectionType.DirectConnection)
        self._ring_gap_thread.start()

    def _on_ring_hotspot_gap_result(self, rings: list, error: str, system_address: int):
        if error:
            log.warning("Spansh ring check failed: %s", error)
            return
        self._spansh_rings_by_system[system_address] = rings
        if getattr(self.state, "system_address", None) == system_address:
            self._refresh_hud()
            self._refresh_exploration()

    def _auto_start_if_configured(self):
        """
        Auto-start journal watching on launch if a journal_dir is configured and valid.
        Uses a silent start to avoid modal popups on startup.
        """
        try:
            jd = (self.cfg.journal_dir or "").strip()
            if not jd:
                return
            p = Path(jd)
            if not p.exists():
                self.status.setText("Status: journal folder missing (set in Settings)")
                return
            QTimer.singleShot(0, lambda: self.start_watching(silent=True))
        except Exception:
            pass

    def _on_min_value_changed(self, v: int):
        # persist immediately
        try:
            self.cfg.min_planet_value_100k = int(v)
            self.cfg_store.save(self.cfg)
        except Exception:
            log.exception("Setting not saved")
        self.status.setText("Status: settings saved")
        self._refresh_exploration()

    def _on_exo_alert_changed(self, v: int):
        try:
            self.cfg.exo_overview_alert_m = int(v)
            self.cfg_store.save(self.cfg)
        except Exception:
            log.exception("Setting not saved")
        self.exo_alert_label.setText(f"{int(v)}M")
        self._refresh_hud()

    def _on_exo_min_changed(self, v: int):
        # persist immediately
        try:
            self.cfg.exo_high_value_m = int(v)
            self.cfg_store.save(self.cfg)
        except Exception:
            log.exception("Setting not saved")
        self.status.setText("Status: settings saved")
        self._refresh_hud()
        self._refresh_exobiology()

    def _browse_journal_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Elite Dangerous Journal Folder")
        if folder:
            self.settings_journal_edit.setText(folder)
            self._on_settings_journal_changed()

    def _on_settings_journal_changed(self):
        path = (self.settings_journal_edit.text() or "").strip()
        self.cfg.journal_dir = path if path else None
        try:
            self.cfg_store.save(self.cfg)
        except Exception:
            log.exception("Setting not saved")
        self.status.setText("Status: settings saved")

    def _on_overview_action_link(self, link: str):
        self.overview_panel._on_overview_action_link(link)

    def start_watching(self, silent: bool = False):
        if not self.cfg.journal_dir:
            if not silent:
                QMessageBox.warning(self, "Missing setting", "Set your Journal folder in Settings first.")
            else:
                self.status.setText("Status: missing journal folder (set in Settings)")
            return
        journal_path = Path(self.cfg.journal_dir)
        if not journal_path.exists():
            if not silent:
                QMessageBox.warning(self, "Invalid folder", "That folder doesn't exist.")
            else:
                self.status.setText("Status: journal folder invalid (set in Settings)")
            return
        # Stop any existing watcher cleanly
        self.stop_watching()
        status_path = journal_path / "Status.json"
        self.watcher_controller.start_watching(journal_path, status_path)
        self.status.setText(f"Status: watching {journal_path}")
        self._append(f"Started watching: {journal_path}")
        self._append(f"Started watching status: {status_path}")

    def stop_watching(self):
        self.watcher_controller.stop_watching()

    def _stop_background_threads(self, obj, depth: int = 2, seen: set | None = None) -> None:
        """
        Quits and waits for every still-running QThread reachable from obj
        (its own attributes, dict values like _bucket_dialogs, and nested
        QWidget panels like PowerplayPanel.finder_panel) — confirmed from
        real crash logs this session that a background worker (EDSM/Canonn/
        market/etc. lookup) mid-flight when the app closes gets destroyed
        while still running, a hard Qt fatal. Reflection-based rather than
        a hardcoded thread-attribute list, since this app has ~15 QThread
        workers spread across main_window.py and several panels and new
        ones keep getting added — a fixed list would silently rot.
        """
        threads: list = []
        workers: list = []
        seen = seen if seen is not None else set()
        _collect_background_work(obj, depth, seen, threads, workers)
        # The Faction Expansion dialog's Forecast tab sits one level below the sweep depth.
        dlg = getattr(getattr(obj, "player_faction_panel", None), "_faction_expansion_dialog", None)
        forecast = getattr(dlg, "_forecast", None)
        if forecast is not None:
            _collect_background_work(forecast, depth, seen, threads, workers)
        # quit() alone doesn't stop a worker mid-loop (e.g. the Player
        # Faction full EDSM refresh) -- cancel every cancellable worker
        # first, then wait for the threads on one shared deadline. Confirmed
        # crash 2026-09-27: a 3s-per-thread wait expired mid-refresh and the
        # worker was deleted while its thread still ran.
        for w in workers:
            try:
                w.cancel()
            except RuntimeError:
                pass  # C++ object already gone
        interrupt_reads()  # a worker mid-query can't see its cancel flag; this ends the query
        deadline = time.monotonic() + _CLOSE_WAIT_SECONDS
        for t in threads:
            try:
                if t.isRunning():
                    t.quit()
                    t.wait(max(0, int((deadline - time.monotonic()) * 1000)))
            except RuntimeError:
                continue  # C++ QThread already deleted (finished -> deleteLater)

    def closeEvent(self, event):
        import traceback
        log.info("closeEvent triggered:\n%s", "".join(traceback.format_stack()))
        self.stop_watching()
        self._stop_voice_commands()
        self._stop_eddn_listener()
        self.colonisation_panel.stop_finder_dialog()
        self._stop_background_threads(self)
        super().closeEvent(event)

    def _timed_eddn_powerplay_save(self) -> None:
        """Saves the EDDN PowerPlay cache on a short-lived background thread.
        It ran on the UI thread before and the cache only grows: the
        2026-10-01 overnight log measured 70-136ms per save at 50k systems
        (~5MB), every 2 minutes. The cache's own lock keeps save() and the
        main thread's ingest() apart; the shutdown save waits on that lock."""
        running = getattr(self, "_eddn_pp_save_thread", None)
        if running is not None and running.is_alive():
            return
        self._eddn_pp_save_thread = threading.Thread(
            target=self._eddn_powerplay_save_worker, name="eddn-pp-save", daemon=True)
        self._eddn_pp_save_thread.start()

    def _eddn_powerplay_save_worker(self) -> None:
        _t0 = time.perf_counter()
        self.eddn_powerplay.save()
        _elapsed_ms = (time.perf_counter() - _t0) * 1000
        if _elapsed_ms > 1000:   # ~270ms is normal at 57k systems (2026-11-12): only log a real slowdown
            log.warning(
                "eddn_powerplay.save() took %.0fms in the background (%d systems tracked)",
                _elapsed_ms, self.eddn_powerplay.system_count(),
            )

    def _log_eddn_listener_stats(self) -> None:
        """Diagnostics snapshot of the EDDN listener — see the timer hookup
        in __init__ for why this rides the 2-min save cadence."""
        if not self._eddn_worker:
            return
        try:
            stats = self._eddn_worker.get_stats()
        except Exception:
            log.exception("Failed to read EDDN listener stats")
            return
        log.info(
            "EDDN listener stats: %s msg/s — commodity=%d journal=%d fcmaterials=%d "
            "fsssignals=%d other=%d invalid=%d (total=%d)",
            stats.get("msgs_per_sec", 0),
            stats.get("commodity", 0), stats.get("journal", 0),
            stats.get("fcmaterials", 0), stats.get("fsssignaldiscovered", 0),
            stats.get("other", 0), stats.get("invalid", 0), stats.get("total", 0),
        )
        log.info(self._eddn_worker.tick_detector.snapshot())
        confirmed = self._eddn_worker.tick_detector.pop_confirmed()
        if confirmed:
            try:
                self.repo.confirm_bgs_tick(confirmed)
                log.info("EDDN-detected BGS tick %s confirmed by the wave of system updates after it", confirmed)
            except Exception:
                log.exception("Failed to confirm BGS tick")

    def _on_status(self, msg: str):
        self.status.setText(f"Status: {msg}")
        self._append(msg)

    def _on_error(self, msg: str):
        self._append(f"[ERROR] {msg}")

    def _on_event(self, evt: dict):
        name = evt.get("event", "UNKNOWN")
        self._last_event_name = name

        if name == "_BootstrapStart":
            self._replaying = True
            return
        if name == "_BootstrapEnd":
            self._replaying = False
            # ShipLocker.json/Backpack.json are always-current disk snapshots,
            # not historical ones -- any BackpackChange/ShipLocker replayed
            # during bootstrap may have applied its delta on top of an
            # already-current snapshot read mid-replay, double-counting it.
            # One authoritative re-read of both files now overwrites
            # whatever the replay produced with the true current state.
            self._load_shiplocker_inventory()
            self._load_backpack_inventory()
            self._refresh_engineering()
            self._refresh_bgs_task_hint()
            self._refresh_new_system_alert(force=True)
            # The startup Canonn fetch ran before the replay set the
            # commander name (nearest-challenge needs it) -- fetch again now.
            self._maybe_start_canonn_refresh()
            return

        self._append(f"[EVENT] {name}")

        old_system_address = getattr(self.state, "system_address", None)

        self.eddn_publisher.observe(evt)
        if name in ("Fileheader", "LoadGame"):
            self._game_build = (evt.get("gameversion") or "", evt.get("build") or "")
            if self._edsm_pusher:
                self._edsm_pusher.set_game(*self._game_build)
            previous = note_game_version(self._game_version_path, evt.get("gameversion"))
            if previous:
                log.info("Elite Dangerous updated: %s -> %s", previous, evt.get("gameversion"))
                self._app_notices.insert(0, (
                    f"Game updated {previous} → {evt.get('gameversion')}: check the update notes for "
                    f"changes that affect the app", "https://www.elitedangerous.com/news/updates"))
                self._on_galnet_refreshed(self._galnet_headlines)
        shape_note = self._journal_watch.observe(evt)
        if shape_note:
            log.warning("%s -- a game change the app may need to follow", shape_note)
            self._append(f"[JOURNAL] {shape_note}")
            self._app_notices.append((f"{shape_note} (the app may need updating)", None))
            self._on_galnet_refreshed(self._galnet_headlines)
        if name == "MissionCompleted":
            # The engine drops the mission from active_missions below; keep its
            # TargetFaction for FactionEffects entries with a blank faction name.
            accepted = (getattr(self.state, "active_missions", None) or {}).get(evt.get("MissionID")) or {}
            self._completing_mission_target = accepted.get("target_faction")
        if name in ("MissionFailed", "MissionAbandoned") and not self._replaying:
            self._record_failed_mission(evt)
        state, msgs = self.engine.process(evt)
        self.state = state

        # Bootstrap replay re-reads the tail of the current journal on every
        # app restart to catch up on anything missed — publishing those
        # events again would just be duplicate traffic for data EDDN
        # already received the first time they happened.
        if getattr(self.cfg, "eddn_contribute_enabled", False) and not self._replaying:
            star_pos = (self.state.system_x, self.state.system_y, self.state.system_z)
            self.eddn_publisher.maybe_publish(evt, self.state.system, star_pos, self.state.system_address)
            if name == "FSSBodySignals":
                self.eddn_publisher.maybe_publish_fssbodysignals(evt, self.state.system, star_pos, self.state.system_address)
            elif name == "NavBeaconScan":
                self.eddn_publisher.maybe_publish_navbeaconscan(evt, self.state.system, star_pos, self.state.system_address)
            self.eddn_publisher.batch_signals(evt, self.state.system, star_pos, self.state.system_address)
        self._push_third_party(evt)

        if name in (
            "Bounty",
            "FactionKillBond",
            "RedeemVoucher",
            "Scan",
            "MultiSellExplorationData",
            "SellExplorationData",
            "ScanOrganic",
            "SellOrganicData",
        ):
            self._save_session_ledger()

        if name in ("Docked", "FSDJump", "Location", "CarrierJump"):
            self._save_faction_snapshots(self.state.factions_timestamp)
            self._save_system_bgs_status()

        if name in ("FSDJump", "Location", "CarrierJump"):
            # PowerplayState*/Powers fields are only ever present on these
            # two events (never Docked), so saving here (not the block
            # above) avoids re-writing the same in-memory reading with a
            # timestamp that doesn't actually match a fresh observation.
            self._save_system_powerplay_snapshot()

        if name == "FSSSignalDiscovered" and evt.get("SignalType") == "ResourceExtraction":
            self._save_system_res_tiers(evt.get("timestamp") or "")

        if name in ("FSDJump", "Location", "CarrierJump"):
            self._maybe_refresh_colonisation_candidates()

        if name == "Docked":
            self._save_station_info(evt)
            self._maybe_clear_pinned_destination(evt.get("StationName"))

        if name == "ColonisationConstructionDepot":
            if self._save_colonisation_depot(evt):
                self._refresh_squadron()

        if name in ("FSDJump", "Location", "CarrierJump", "Docked"):
            self._record_own_test_system_visit(evt)

        if name in MISSION_EVENT_NAMES:
            # active_missions itself updates immediately in event_engine.py,
            # but the Player Faction tab's Active Missions card only had a
            # 20-minute recurring timer refreshing it — confirmed live:
            # completing 2 more missions after the first didn't update the
            # displayed count until the next tick.
            self._refresh_player_faction()

        if name == "MissionCompleted":
            self._record_faction_mission_completion(evt)

        if name == "FactionKillBond":
            # the replay records CZs fought before the app started; repeats are skipped
            self._record_faction_cz_kill(evt)

        if name == "RedeemVoucher" and not self._replaying:
            self._record_faction_redeem_voucher(evt)

        if name == "PowerplayMerits" and not self._replaying:
            self._record_powerplay_merits(evt)

        if name in ("MarketBuy", "MarketSell", "MultiSellExplorationData", "SellExplorationData", "SellOrganicData") and not self._replaying:
            self._record_faction_trade_sold(evt)

        if name in _BGS_ACTIVITY_EVENTS and not self._replaying:
            self._notify_bgs_activity()

        if name == "Market":
            market_data = self._load_current_market()
            radius = int(getattr(self.cfg, "market_search_radius_ly", 100) or 100)
            self.market_panel.refresh_trade_opportunities(self.state, radius)
            self.market_panel.refresh_commodity_names()
            self.mining_panel.refresh_commodity_names()
            if market_data and not self._replaying:
                self._save_own_market_snapshot(market_data)
            if market_data and getattr(self.cfg, "eddn_contribute_enabled", False) and not self._replaying:
                docking_access = None
                if market_data.get("MarketID") == getattr(self.state, "carrier_owned_market_id", None):
                    docking_access = getattr(self.state, "carrier_docking_access", None)
                self.eddn_publisher.maybe_publish_commodity(market_data, docking_access)

        if name == "FCMaterials":
            if getattr(self.cfg, "eddn_contribute_enabled", False) and not self._replaying:
                fc_data = self._load_current_fcmaterials()
                if fc_data and fc_data.get("MarketID") == evt.get("MarketID"):
                    self.eddn_publisher.maybe_publish_fcmaterials(fc_data)

        if name in ("Outfitting", "Shipyard"):
            if getattr(self.cfg, "eddn_contribute_enabled", False) and not self._replaying:
                journal_dir = getattr(self.cfg, "journal_dir", None)
                try:
                    data = json.loads((Path(journal_dir) / f"{name}.json").read_text(encoding="utf-8", errors="replace"))
                except Exception:
                    data = None
                # The side file is rewritten on each opening; only send it if it's this event's station.
                if isinstance(data, dict) and data.get("MarketID") == evt.get("MarketID"):
                    self.eddn_publisher.maybe_publish_station_list(name.lower(), data)

        if name == "NavRoute":
            self._load_nav_route()

        if name == "Undocked":
            # Leaving the station — "what's for sale here" stops being true;
            # the market_panel keeps a separate, longer-lived memory of
            # where to sell anything already in cargo. Must call
            # refresh_trade_opportunities() specifically — refresh() is the
            # cheap path and deliberately doesn't touch that table.
            self.state.current_market_id = None
            self.state.current_market_station = None
            self.state.current_market_system = None
            self.state.current_market_items = []
            radius = int(getattr(self.cfg, "market_search_radius_ly", 100) or 100)
            self.market_panel.refresh_trade_opportunities(self.state, radius)

        if name == "Cargo":
            # Only the FIRST "Cargo" event in a session carries the
            # Inventory array inline — every subsequent one is just a bare
            # notification that Cargo.json changed (confirmed in the
            # journal manual), so the file itself must be re-read each time.
            self._load_cargo_inventory()
            self._refresh_market()

        if name == "ShipLocker":
            # Same journal quirk as Cargo above, and the same fix.
            self._load_shiplocker_inventory()
            self._refresh_engineering()

        if name == "Backpack":
            self._load_backpack_inventory()
            self._refresh_engineering()

        if name == "EngineerProgress":
            self.engineer_progress_store.save(self.state.engineer_progress)

        incoming_system_address = evt.get("SystemAddress")

        if name in ("Location", "FSDJump", "CarrierJump"):
            if isinstance(incoming_system_address, int) and incoming_system_address != old_system_address:
                self.state.system_address = incoming_system_address
                self._tts_spoken_ships.clear()
                self._tts_spoken_signal_bodies.clear()
                self._tts_phenomena_announced.clear()
                self._tts_megaship_announced.clear()
                self._eddn_pending_reading = None
                if getattr(self, "_eddn_worker", None) is not None:
                    self._eddn_worker.set_current_system(incoming_system_address)
                self._tts_cnb_announced.clear()
                self.load_current_system_data()
                self._load_persisted_rings(incoming_system_address)
                self._maybe_start_spansh_enrichment()
                self._maybe_start_canonn_refresh()
                self._maybe_start_ring_hotspot_check()
                self._maybe_alert_engineering_materials()
                self._refresh_hud()
                self._refresh_exploration()
                # BGS state changes on a daily server tick, not per-event —
                # arriving in a system is the moment the game hands us
                # fresh, authoritative faction data for it. Only that one
                # row needs checking, not a full rebuild of every tracked
                # system (that's left to the coarse timer / tab-visibility).
                self.player_faction_panel.refresh_single_system(incoming_system_address)
                # Refreshes overview/exploration/exobiology/combat/
                # powerplay/intel from the now-current state -- standardized
                # to fire on confirmed arrival (here), not on StartJump
                # (engaging the FSD): a cancelled/interrupted jump previously
                # cleared these panels for a system never actually left,
                # since event_engine.py's own per-system state clear has
                # the same fix (see its StartJump/FSDJump comments).
                self._clear_all_panels()

        if name in SQUADRON_EVENT_NAMES:
            set_squadron_membership_since(membership_since(
                getattr(self.state, "squadron_status", None),
                getattr(self.state, "squadron_status_timestamp", None)))

        if name == "SupercruiseDestinationDrop":
            # Confirms an actual visit to this specific destination — a
            # megaship's Ship Uplinks (the real merit source, verified via
            # journal cross-reference) pay merits once per fortnight, so the
            # visit time is recorded regardless of PP state at the time.
            # More reliable than guessing from FSS detection alone.
            drop_type = evt.get("Type")
            if isinstance(drop_type, str) and drop_type:
                for s in (getattr(self.state, "system_signals", None) or []):
                    if isinstance(s, dict) and s.get("Category") == "Megaship" and s.get("SignalName") == drop_type:
                        self.megaship_tracker.mark_seen(
                            MegashipTracker.key(self.state.system_address, drop_type), evt.get("timestamp")
                        )
                        break

        _tts_on = getattr(self.cfg, "tts_enabled", False)
        _tts_events = getattr(self.cfg, "tts_events", {}) or {}
        for m in msgs:
            if m == "refresh_powerplay":
                self._refresh_powerplay()
            elif m.startswith("CCR distance reached for "):
                self._append(m)
                if _tts_on and _tts_events.get("ScanOrganic", False):
                    self.tts.speak(ExobiologyPhrases.ccr_distance_reached(), priority=3)
            elif m.startswith("CCR too close for "):
                self._append(m)
                if _tts_on and _tts_events.get("ScanOrganic", False):
                    self.tts.speak(ExobiologyPhrases.ccr_too_close(), priority=2)
            elif m.startswith("Exobiology complete: "):
                self._append(m)
                self._save_exobiology_to_db()
            else:
                self._append(m)

        if name != "StartJump":
            self._schedule_hud_refresh()

        # Refresh PowerPlay panel when relevant events occur
        if name in ("Location", "FSDJump", "CarrierJump", "Powerplay", "PowerplayState"):
            self._refresh_powerplay()

        # Refresh exploration panel when signal or scan data arrives
        if name in ("FSSSignalDiscovered", "FSSDiscoveryScan", "SAASignalsFound",
                    "Scan", "FSSBodySignals", "SAAScanComplete"):
            # Re-scanning a megaship already flagged for merits doesn't grant
            # them again -- tag it here so the Exploration tab's signal list
            # can show "already scanned" instead of looking identical to a
            # fresh one (per user request).
            try:
                for sig in (getattr(self.state, "system_signals", None) or []):
                    if isinstance(sig, dict) and sig.get("Category") == "Megaship":
                        mega_key = MegashipTracker.key(
                            getattr(self.state, "system_address", None),
                            sig.get("SignalName") or "",
                        )
                        sig["AlreadySeen"] = self.megaship_tracker.has_seen(mega_key)
            except Exception:
                pass
            self._refresh_exploration()

        # SAAScanComplete without a matching SAASignalsFound means a ring
        # was fully probed and found to have zero hotspots (confirmed via
        # real journal data — SAASignalsFound only fires when there's at
        # least one signal to report) — must persist that too, or the ring
        # reverts to "not scanned" on the next restart.
        if name in ("Scan", "SAASignalsFound", "SAAScanComplete"):
            self._save_ring_data()

        # Personal body-scan data was never persisted live -- resolved
        # progress was lost the moment you left and returned to a system
        # within the same session (see _save_body_data's docstring).
        if name in ("Scan", "SAASignalsFound", "SAAScanComplete"):
            self._save_body_data()
            self._save_resolved_bodies()

        # Codex-sourced species/phenomena confirmations, keyed by BodyID
        # rather than the planet-data-shaped bodies/exobiology tables.
        if name == "CodexEntry":
            self._save_codex_entries()

        # Refresh intel panel when signal data, DSS scan, or a fresh BGS
        # snapshot (Docked) arrives
        if name in ("SAASignalsFound", "FSSBodySignals", "Docked"):
            self._refresh_intel()

        if self._replaying:
            return

        if name == "Shutdown":
            self._on_journal_shutdown()

        tts_text = self._tts_router(name, evt, self.state)

        # Override guardian TTS with uncharted phrase if system not in farming guide
        if name == "FSSBodySignals" and tts_text:
            body = evt.get("BodyName") or ""
            g_sig = int((getattr(self.state, "guardian_signals", {}) or {}).get(body, 0) or 0)
            if g_sig > 0:
                try:
                    all_records = getattr(self.farming_locations, "_records", []) or []
                    known_guardian_sys = {
                        str(r.get("system") or "").lower()
                        for r in all_records
                        if isinstance(r, dict) and r.get("domain") == "guardian" and r.get("system")
                    }
                    sys_lower = (getattr(self.state, "system", None) or "").lower()
                    if sys_lower and known_guardian_sys and sys_lower not in known_guardian_sys:
                        tts_text = ExplorationPhrases.guardian_signals_uncharted(body, g_sig)
                except Exception:
                    pass

        if name == "StartJump":
            self.tts.drain()
            # System-wide NPC comms chatter belongs to the system we're
            # leaving — cut it immediately (queued and currently playing),
            # without touching the main Commander Assist channel above.
            self.tts.stop_comms()

        if tts_text:
            if name == "StartJump":
                # Spoken immediately, not delayed -- this is the "here we
                # go" cue at the moment the jump is initiated. A prior
                # 5-second artificial delay here meant the line often
                # played after the jump was already well underway
                # (confirmed live) -- there's no technical reason to wait,
                # unlike FSDJump/Location's delay below, which plausibly
                # waits out the game's own arrival cinematic before
                # announcing arrival details.
                self.tts.speak(tts_text, priority=self._tts_priority(name))
            elif name in ("FSDJump", "Location", "LoadGame"):
                _p = self._tts_priority(name)
                QTimer.singleShot(8000, lambda t=tts_text, p=_p: self.tts.speak(t, priority=p))
            else:
                self.tts.speak(tts_text, priority=self._tts_priority(name))

        if name == "FSDJump" and isinstance(incoming_system_address, int) and incoming_system_address != old_system_address:
            QTimer.singleShot(8000, self._announce_loaded_system_bodies)
            farm_brief = self._farming_arrival_brief(self.state)
            if farm_brief:
                QTimer.singleShot(13500, lambda t=farm_brief: self.tts.speak(t, priority=5))

        if name == "ReceiveText":
            self._handle_comms_tts(evt)

        if name in ("ReceiveText", "ShipTargeted"):
            self._handle_combat_quip(name, evt)

        if name == "ShipTargeted" and int(evt.get("ScanStage", 0) or 0) >= 3:
            self._refresh_combat()

    def _farming_arrival_brief(self, state) -> str:
        """Short TTS summary of farming opportunities on FSDJump. Returns '' if nothing relevant."""
        try:
            if not self.farming_locations:
                return ""

            sys_name = getattr(state, "system", None) or ""
            parts = []

            # ── Exact system name match ───────────────────────────────────
            exact = self.farming_locations.get_for_system(sys_name) if sys_name else []
            if exact:
                names = [str(r.get("name") or "") for r in exact if r.get("name")]
                if names:
                    parts.append(f"Known farming site: {names[0]}.")

            # ── Canonn Guardian ruins (crowdsourced, distinct from the
            # small static farming_locations list above) ──────────────────
            if getattr(self, "guardian_ruins", None) and self.guardian_ruins.has_ruins(sys_name):
                parts.append("Guardian ruins known in this system.")

            # ── Faction state tags ────────────────────────────────────────
            govt = str(getattr(state, "system_government", "") or "").lower()
            faction_tags = set()
            for f in (getattr(state, "factions", None) or []):
                if not isinstance(f, dict):
                    continue
                all_states = [str(f.get("FactionState") or "").lower()]
                for st in (f.get("ActiveStates") or []):
                    if isinstance(st, dict):
                        all_states.append(str(st.get("State") or "").lower())
                for s in all_states:
                    if "boom" in s:
                        faction_tags.add("boom")
                    if "war" in s:
                        faction_tags.add("war")
                    if "outbreak" in s:
                        faction_tags.add("outbreak")
                    if "pirate" in s and "attack" in s:
                        faction_tags.add("pirate_attack")
                    if "civil unrest" in s:
                        faction_tags.add("civil_unrest")

            tag_parts = []
            if "boom" in faction_tags:
                tag_parts.append("HGE active")
            # from the system's own Conflicts, not FactionState: the game shows a
            # faction's war elsewhere as its state in every system (EUW "War" in the
            # ICZ test systems, 2026-10-23, while only Arimavante had CZs)
            if active_system_war(getattr(state, "system_conflicts", None)):
                tag_parts.append("Combat Zones active")
            if "outbreak" in faction_tags:
                tag_parts.append("HGE outbreak")
            if "pirate_attack" in faction_tags:
                tag_parts.append("Pirate Attack settlements")
            if "civil_unrest" in faction_tags:
                tag_parts.append("Civil Unrest")
            if "anarchy" in govt:
                tag_parts.append("Anarchy — high wake scans available")

            if tag_parts:
                parts.append(". ".join(tag_parts) + ".")

            return " ".join(parts) if parts else ""
        except Exception:
            return ""

    def _megaship_callout(self, state, system_address, signal_name: str) -> str:
        """The merit / conflict callout for one megaship, once per system visit
        ("" if not worth it or already said)."""
        mega_key = MegashipTracker.key(system_address, signal_name)
        # has_seen() only ever gets set on a confirmed drop-in
        # (SupercruiseDestinationDrop), so it can't gate this
        # announcement -- FSSSignalDiscovered can re-fire for
        # the same still-undocked megaship (confirmed live: the
        # merit callout played twice for one signal), so track
        # "already announced this system" separately, cleared
        # on system change like the other TTS announce sets.
        if (not signal_name or mega_key in self._tts_megaship_announced
                or self.megaship_tracker.has_seen(mega_key)):
            return ""
        pledged = (getattr(state, "pp_power", None) or "").strip()
        ctrl = (getattr(state, "system_controlling_power", None) or "").strip()
        pp_state_val = (getattr(state, "system_powerplay_state", None) or "").strip()
        merit = ""
        powers = getattr(state, "system_powers", None) or []
        # Marking "done" happens on confirmed drop-in
        # (SupercruiseDestinationDrop), not here — this
        # only decides whether it's worth alerting about.
        # Ship uplink scans only paid where our power is in the system's
        # Powers list (119 scans in 2026 journals: 0 of 10 elsewhere), and
        # not in enemy Strongholds lately (0 of 3 since April, incl. Achenar
        # 2026-10-23); the mode needs the real controller -- an empty one
        # made Achenar, A. Lavigny-Duval's Stronghold, read as acquisition.
        if pledged and (not powers or any(p.lower() == pledged.lower() for p in powers)):
            mode = powerplay_mode(pledged, ctrl, pp_state_val, powers, allies=_allies_of(self))
            if mode == "Reinforcement":
                merit = ExplorationPhrases.megaship_pp_merits("reinforcement")
            elif mode == "Acquisition":
                merit = ExplorationPhrases.megaship_pp_merits("acquisition")
            elif mode == "Undermining" and pp_state_val.lower() != "stronghold":
                merit = ExplorationPhrases.megaship_pp_merits("undermining")
        war = active_system_war(getattr(state, "system_conflicts", None))
        warning = ExplorationPhrases.megaship_conflict_warning(war[0]) if war else ""
        if merit or warning:
            self._tts_megaship_announced.add(mega_key)
            return f"{merit} {warning}".strip()
        return ""

    def _tts_router(self, event_type: str, evt: dict, state) -> str:
        """Route journal events to TTS phrase generators."""
        try:
            enabled = getattr(self.cfg, "tts_enabled", False)
            if not enabled:
                log.debug(f"TTS disabled")
                return ""
            events = getattr(self.cfg, "tts_events", {}) or {}
            if not events.get(event_type, False):
                return ""
            log.debug(f"TTS routing: {event_type}")

            pledged = (getattr(state, "pp_power", None) or "").strip()

            if event_type == "StartJump":
                if evt.get("JumpType") == "Hyperspace":
                    parts = [ExplorationPhrases.fsd_announce()]
                    jumps = getattr(state, "route_remaining_jumps", None)
                    if isinstance(jumps, int) and jumps == 1:
                        parts.append("Last jump.")
                    elif isinstance(jumps, int) and jumps == 2:
                        parts.append("1 jump remaining.")
                    elif isinstance(jumps, int) and jumps > 2:
                        parts.append(f"{jumps - 1} jumps remaining.")
                    star_class = str(evt.get("StarClass") or "").strip().upper()
                    if star_class:
                        if star_class[0] in ("K", "G", "B", "F", "O", "A", "M"):
                            parts.append("Next star is scoopable.")
                        else:
                            parts.append("Next star is not scoopable.")
                    return " ".join(parts)
                return ""

            if event_type == "Location":
                system = getattr(state, "system", None) or ""
                if not system:
                    return ""
                ctrl = (getattr(state, "system_controlling_power", None) or "").strip()
                pp_state = getattr(state, "system_powerplay_state", None) or ""
                if pledged:
                    if ctrl:
                        return PowerPlayPhrases.pp_space(ctrl, pp_state, pledged)
                    system_powers = [p.strip() for p in (getattr(state, "system_powers", []) or [])]
                    if any(p.lower() == pledged.lower() for p in system_powers):
                        return PowerPlayPhrases.pp_present(pledged)
                return ExplorationPhrases.in_system(system)

            if event_type == "FSDJump":
                system = getattr(state, "system", None) or ""
                if not system:
                    return ""
                ctrl          = (getattr(state, "system_controlling_power", None) or "").strip()
                pp_state      = getattr(state, "system_powerplay_state", None) or ""
                security      = (getattr(state, "system_security", None) or "").strip()
                system_powers = [p.strip() for p in (getattr(state, "system_powers", []) or [])]
                if pledged:
                    if ctrl or pp_state:
                        base = PowerPlayPhrases.pp_space(ctrl, pp_state, pledged)
                    elif any(p.lower() == pledged.lower() for p in system_powers):
                        base = PowerPlayPhrases.pp_present(pledged)
                    else:
                        base = ExplorationPhrases.arrived()
                else:
                    base = ExplorationPhrases.arrived()
                if security:
                    base = f"{base} {ExplorationPhrases.security_state(security)}"
                # no megaship merit line here: megaships move (HIP 115929 II left
                # Arimavante, 2026-10-23); only the signal list confirms one is here
                return base

            if event_type == "LoadGame":
                cmdr = getattr(state, "commander", None) or evt.get("Commander") or ""
                ship = evt.get("Ship_Localised") or getattr(state, "ship", None) or ""
                if cmdr:
                    return StatusPhrases.game_loaded(cmdr, ship)

            if event_type == "ScanOrganic":
                stage   = evt.get("ScanType") or ""
                species = evt.get("Species_Localised") or evt.get("Species") or ""
                if stage.lower() == "sample" and species:
                    body_id  = evt.get("Body")
                    evt_sp   = species.strip().lower()
                    for rec in (state.exo or {}).values():
                        if not isinstance(rec, dict):
                            continue
                        if rec.get("BodyID") != body_id:
                            continue
                        rec_sp = (rec.get("Species") or "").strip().lower()
                        if rec_sp and (rec_sp == evt_sp or rec_sp in evt_sp or evt_sp in rec_sp):
                            if int(rec.get("Samples") or 2) >= 3:
                                stage = "SampleFinal"
                            break
                if stage and species:
                    return ExobiologyPhrases.scan_progress(stage, species)

            if event_type == "SellOrganicData":
                reward = evt.get("TotalEarnings") or 0
                bios   = evt.get("BioData") or []
                count  = len(bios) if isinstance(bios, list) else 0
                if reward:
                    return ExobiologyPhrases.sell_data(reward, count)

            if event_type == "Scan":
                body_name = evt.get("BodyName") or ""
                if not body_name:
                    return ""
                rec = (getattr(state, "bodies", {}) or {}).get(body_name)
                if not rec:
                    return ""  # star or untracked body
                first_discovered = bool(rec.get("FirstDiscovered"))
                if first_discovered:
                    return ExplorationPhrases.first_discovery(body_name)
                return ""

            if event_type == "FSSSignalDiscovered":
                uss_type = evt.get("USSType") or ""
                if uss_type == "$USS_Type_NonHuman;":
                    threat = evt.get("ThreatLevel")
                    if isinstance(threat, int):
                        return ExplorationPhrases.nhss_detected(threat)

                sig_type = (evt.get("SignalType") or "").strip().lower()
                # The game writes a new system's signal list BEFORE its
                # FSDJump, so state (PowerPlay, conflicts) is still the
                # previous system's -- confirmed live 2026-09-26: a
                # non-PowerPlay system's megaship got an "acquisition merits"
                # callout. Skip until state matches; the FSS honk re-fires
                # the signals after the jump.
                if (sig_type in ("megaship", "navbeacon")
                        and evt.get("SystemAddress") != getattr(state, "system_address", None)):
                    return ""
                if sig_type == "megaship":
                    return self._megaship_callout(state, evt.get("SystemAddress"), evt.get("SignalName") or "")

                if sig_type == "navbeacon":
                    # Compromised Navigation Beacon shares SignalType with a
                    # plain Nav Beacon -- only the localised name tells them
                    # apart (confirmed live via real journal data). No
                    # security response there, so it's a genuine PowerPlay
                    # merit-farming spot a plain Nav Beacon isn't -- gated
                    # on the player actually being pledged (per user
                    # request), same as the megaship callout above.
                    localised = (evt.get("SignalName_Localised") or evt.get("SignalName") or "")
                    if "compromised" in localised.strip().lower():
                        signal_name = evt.get("SignalName") or ""
                        cnb_key = f"{evt.get('SystemAddress')}|{signal_name}"
                        if cnb_key not in self._tts_cnb_announced:
                            pledged = (getattr(state, "pp_power", None) or "").strip()
                            ctrl = (getattr(state, "system_controlling_power", None) or "").strip()
                            pp_state_val = (getattr(state, "system_powerplay_state", None) or "").strip()
                            if pledged:
                                # Only marked "announced" on an actual match --
                                # a system that doesn't currently qualify (e.g.
                                # Acquisition but not yet Contested) must stay
                                # eligible in case its PP state changes later
                                # this same visit.
                                # Reinforcement: our own power controls this system
                                if ctrl and ctrl.lower() == pledged.lower():
                                    self._tts_cnb_announced.add(cnb_key)
                                    return ExplorationPhrases.compromised_nav_beacon_pp_merits("reinforcement")
                                # Undermining: a rival (not allied) power controls this system
                                if ctrl and is_rival_power(ctrl, pledged, _allies_of(self)):
                                    self._tts_cnb_announced.add(cnb_key)
                                    return ExplorationPhrases.compromised_nav_beacon_pp_merits("undermining")
                                # Acquisition merits only apply to a genuinely
                                # contested system, not any uncontrolled/
                                # expansion one (per the Powerplay 2.0 guide's
                                # activity table: "Acquisition (contested only)").
                                if not ctrl and pp_state_val.lower() == "contested":
                                    self._tts_cnb_announced.add(cnb_key)
                                    return ExplorationPhrases.compromised_nav_beacon_pp_merits("acquisition")
                    return ""

                # Phenomena isn't a raw SignalType (Frontier doesn't tag it
                # as one) -- it's our own name-based classification, same
                # heuristic event_engine uses to build state.system_signals.
                signal_name = evt.get("SignalName") or ""
                category = self.engine._classify_system_signal(
                    signal_name, uss_type, evt.get("IsStation"), evt.get("SignalType")
                )
                if category == "Phenomena":
                    key = f"{evt.get('SystemAddress')}|{signal_name}"
                    if key not in self._tts_phenomena_announced:
                        self._tts_phenomena_announced.add(key)
                        return ExplorationPhrases.phenomena_detected()
                return ""

            if event_type == "USSDrop":
                if evt.get("USSType") == "$USS_Type_NonHuman;":
                    threat = evt.get("USSThreat")
                    if isinstance(threat, int):
                        return ExplorationPhrases.nhss_detected(threat)
                return ""

            if event_type == "SAAScanComplete":
                body = evt.get("BodyName") or ""
                was_mapped = bool(evt.get("WasMapped", True))
                if not was_mapped:
                    return ExplorationPhrases.first_mapped(body)
                return ExplorationPhrases.saa_complete(body)

            if event_type == "Disembark":
                if not bool(evt.get("OnPlanet", False)):
                    return ""
                if not bool(evt.get("FirstFootfall", False)):
                    return ""
                body = evt.get("Body") or evt.get("BodyName") or ""
                return ExplorationPhrases.first_footfall(body)

            if event_type == "UnderAttack":
                # Frontier fires this repeatedly while taking damage (confirmed
                # live: on-foot rapid-fire weapons produced a callout loop) --
                # same cooldown-gate pattern as ShipTargeted below, just a
                # longer window since this event repeats far more often.
                now = time.monotonic()
                if now < self._tts_under_attack_cooldown_until:
                    return ""
                self._tts_under_attack_cooldown_until = now + 8.0
                return CombatPhrases.under_attack()

            if event_type == "ShipTargeted":
                if not evt.get("TargetLocked"):
                    return ""
                if int(evt.get("ScanStage", 0) or 0) < 3:
                    return ""

                rank         = str(evt.get("PilotRank") or "").strip()
                legal_status = str(evt.get("LegalStatus") or "").strip()
                wanted       = legal_status.lower() == "wanted"
                hostile      = legal_status.lower() == "hostile"
                legal_enemy  = legal_status.lower() == "enemy"
                bounty       = int(evt.get("Bounty") or 0)
                power        = (evt.get("Power") or "").strip()
                faction_raw  = evt.get("Faction") or ""
                is_friendly  = bool(pledged and power and not is_rival_power(power, pledged, _allies_of(self)))
                top_rank     = rank.lower() in ("dangerous", "deadly", "elite")

                # Never call out our own power's ships (law enforcement is
                # excluded inside the shared _callout_reason() gate below)
                if is_friendly:
                    return ""

                ctrl          = (getattr(state, "system_controlling_power", None) or "").strip()
                system_powers = [p.strip() for p in (getattr(state, "system_powers", []) or [])]
                pp_state      = getattr(state, "system_powerplay_state", None)
                we_control    = bool(pledged and ctrl and ctrl.lower() == pledged.lower())
                we_present    = bool(pledged and any(p.lower() == pledged.lower() for p in system_powers))
                we_active     = we_control or we_present

                power_lower = power.lower() if power else ""
                ship_in_ctrl   = bool(ctrl and power_lower and power_lower == ctrl.lower())
                ship_in_powers = bool(power and any(p.lower() == power_lower for p in system_powers))
                ship_active    = ship_in_ctrl or ship_in_powers

                is_enemy      = bool(we_active and power and ship_active)
                is_high_value = bool((not is_enemy) and wanted and bounty > 500_000 and top_rank)

                squadron_faction = squadron_faction_name(getattr(state, "factions", None))
                player_combat_rank = (getattr(state, "ranks", None) or {}).get("Combat")
                callout_reason = _callout_reason(
                    hostile, legal_enemy, wanted, power, faction_raw, pledged, squadron_faction,
                    ctrl, system_powers, pp_state,
                    pilot_rank=rank, player_combat_rank=player_combat_rank,
                    ship_has_weapons=getattr(state, "ship_has_weapons", None),
                    allies=_allies_of(self),
                )
                if callout_reason is None:
                    return ""

                engage_risk = _engage_risk(
                    wanted, hostile, power, pledged, ctrl,
                    getattr(state, "system_government", None),
                    enemy=legal_enemy,
                )

                pilot = evt.get("PilotName_Localised") or evt.get("PilotName") or ""
                ship  = evt.get("Ship_Localised") or evt.get("Ship") or ""
                key   = f"{pilot}|{ship}"
                if key in self._tts_spoken_ships:
                    return ""
                now = time.monotonic()
                if now < self._tts_ship_cooldown_until:
                    return ""
                self._tts_spoken_ships.add(key)
                self._tts_ship_cooldown_until = now + 6.0
                return CombatPhrases.ship_targeted(
                    ship, rank, power, is_enemy, wanted, bounty, is_high_value, engage_risk
                )

            if event_type == "FSSBodySignals":
                body = evt.get("BodyName") or ""
                if body in self._tts_spoken_signal_bodies:
                    return ""
                self._tts_spoken_signal_bodies.add(body)
                thargoid = (getattr(state, "thargoid_signals", {}) or {}).get(body, 0)
                if thargoid > 0:
                    return ExplorationPhrases.thargoid_signals(body, thargoid)
                guardian = (getattr(state, "guardian_signals", {}) or {}).get(body, 0)
                if guardian > 0:
                    return ExplorationPhrases.guardian_signals(body, guardian)
                # Bio and geo signals deliberately don't get a voice callout
                # during system discovery — the Exploration card already
                # shows a persistent BIO/GEO count on the body, so the voice
                # cue was redundant noise (per user request).
                human = (getattr(state, "human_signals", {}) or {}).get(body, 0)
                if human > 0:
                    return ExplorationPhrases.human_signals(body, human)

            if event_type == "FSSAllBodiesFound":
                # The game can genuinely emit this more than once for the
                # same system (e.g. multi-star systems re-confirming
                # completeness as distant bodies resolve) — announce once
                # per system, not once per event.
                system_address = evt.get("SystemAddress") or getattr(state, "system_address", None)
                if isinstance(system_address, int):
                    if system_address in self._tts_fss_complete_systems:
                        return ""
                    self._tts_fss_complete_systems.add(system_address)
                count = int(evt.get("Count") or evt.get("BodyCount") or getattr(state, "system_body_count", None) or 0)
                if count:
                    return ExplorationPhrases.fss_complete(count)

            if event_type == "Bounty":
                reward  = evt.get("TotalReward") or evt.get("Reward") or 0
                faction = evt.get("VictimFaction") or ""
                if reward:
                    return CombatPhrases.bounty(reward, faction)

            if event_type == "FactionKillBond":
                reward  = evt.get("Reward") or 0
                faction = evt.get("AwardingFaction") or ""
                if reward:
                    return CombatPhrases.kill_bond(reward, faction)

            if event_type == "Interdicted":
                return CombatPhrases.interdiction()

            if event_type == "EscapeInterdiction":
                return CombatPhrases.escape_interdiction()

            if event_type == "Scanned":
                scan_type = str(evt.get("ScanType") or "").capitalize()
                return StatusPhrases.scan_complete(scan_type)

            if event_type == "CodexEntry":
                if evt.get("IsNewEntry"):
                    name = evt.get("Name_Localised") or evt.get("Name") or ""
                    return ExplorationPhrases.codex_entry(name)

            if event_type == "MissionCompleted":
                reward  = evt.get("Reward") or 0
                faction = evt.get("Faction") or ""
                if reward:
                    return StatusPhrases.mission_complete(reward, faction)

        except Exception:
            pass
        return ""

    def _start_voice_commands(self):
        if self._voice_cmd_thread and self._voice_cmd_thread.isRunning():
            return
        self._voice_cmd_worker = VoiceCommandListener(self._voice_cmd_models_dir)
        # Push current ship commands into the listener before starting
        self._sync_ship_commands_to_listener()
        if self._voice_cmd_thread is not None:
            self._voice_cmd_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._voice_cmd_thread = QThread()
        self._voice_cmd_worker.moveToThread(self._voice_cmd_thread)
        self._voice_cmd_thread.started.connect(self._voice_cmd_worker.run)
        self._voice_cmd_worker.command_detected.connect(self._on_voice_command)
        self._voice_cmd_worker.ship_command_detected.connect(self._on_ship_voice_command)
        self._voice_cmd_worker.listener_ready.connect(self._on_voice_listener_ready)
        self._voice_cmd_worker.trigger_heard.connect(self._on_voice_trigger_heard)
        self._voice_cmd_worker.command_unrecognised.connect(self._on_voice_unrecognised)
        self._voice_cmd_thread.start()
        log.info("Voice commands started")

    def _sync_ship_commands_to_listener(self):
        if not self._voice_cmd_worker:
            return
        cmds    = self.voice_commands_panel.active_commands()
        trigger = self.voice_commands_panel.trigger_word()
        self._voice_cmd_worker.update_ship_commands(cmds, trigger)
        self._voice_cmd_worker.set_nav_trigger_word(self.voice_commands_panel.nav_trigger_word())
        self._voice_cmd_worker.set_input_device(self.voice_commands_panel.input_device())
        self._voice_cmd_worker.set_push_to_talk(
            self.cfg.push_to_talk_enabled, self.cfg.push_to_talk_key,
        )

    def _on_voice_commands_config_changed(self):
        """Called when the user edits the Voice Commands panel."""
        new_device = self.voice_commands_panel.input_device()
        mic_changed = (
            self._voice_cmd_worker is not None
            and getattr(self._voice_cmd_worker, "_input_device_name", None) != new_device
        )
        self._sync_ship_commands_to_listener()
        if mic_changed and self.cfg.voice_commands_enabled:
            log.info("Microphone selection changed — restarting voice commands")
            self._stop_voice_commands()
            self._start_voice_commands()
        self.tts.set_output_device(self.voice_commands_panel.output_device())

    def _stop_voice_commands(self):
        if self._voice_cmd_worker:
            self._voice_cmd_worker.stop()
        if self._voice_cmd_thread:
            self._voice_cmd_thread.quit()
            self._voice_cmd_thread.wait(10000)   # dropping a still-running QThread is a Qt fatal
        self._voice_cmd_worker = None
        self._voice_cmd_thread = None
        log.info("Voice commands stopped")

    def _populate_voice_combo(self):
        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        for _, vname in self.tts.get_available_voices():
            self.voice_combo.addItem(vname)
        self.voice_combo.setCurrentIndex(int(getattr(self.cfg, "tts_voice_index", 0)))
        self.voice_combo.blockSignals(False)

    def _on_eddn_contribute_toggled(self, checked: bool):
        self.cfg.eddn_contribute_enabled = bool(checked)
        self.cfg_store.save(self.cfg)

    def _push_label(self, service: str) -> QLabel:
        return self.raven_status_label if service == RAVEN else self.edsm_status_label

    def _push_third_party(self, evt: dict):
        """Live journal events to Raven Colonial / EDSM, only for the commander the key belongs to."""
        if self._replaying:
            return
        cmdr = self.state.commander
        if (self.cfg.raven_push_enabled and self._raven_pusher and cmdr == self._push_names.get(RAVEN)
                and evt.get("event") in ("ColonisationConstructionDepot", "ColonisationContribution")):
            self._raven_pusher.submit(evt, self.state.system_address)
        if (self.cfg.edsm_push_enabled and self._edsm_pusher and cmdr == self._push_names.get(EDSM)
                and evt.get("event") != "Status"):
            coords = (self.state.system_x, self.state.system_y, self.state.system_z)
            self._edsm_pusher.submit(with_transient(evt, self.state.system, coords,
                                                    self.state.station_name, self.state.ship_id))

    def _restart_pusher(self, service: str):
        attr = "_raven_pusher" if service == RAVEN else "_edsm_pusher"
        old = getattr(self, attr)
        if old:
            old.stop(wait=False)   # a send can sit in a 15 s request; never block the UI thread
        setattr(self, attr, None)
        saved = load_key(self.db, service)
        if saved is None and self.db.execute(
                "SELECT 1 FROM push_credentials WHERE service = ?", (service,)).fetchone():
            self._push_label(service).setText("Saved key can't be read on this PC, enter it again")
        elif saved:
            self._push_label(service).setText(f"Key saved for CMDR {saved[0]}")
            (self.raven_key_edit if service == RAVEN else self.edsm_key_edit).setPlaceholderText(
                "••••••••••••  saved — paste a new key to replace")
        enabled = self.cfg.raven_push_enabled if service == RAVEN else self.cfg.edsm_push_enabled
        if not (enabled and saved):
            return
        name, key = saved
        self._push_names[service] = name
        on_status = lambda msg: self._push_status.emit(service, msg)
        if service == RAVEN:
            pusher = RavenColonialPusher(key, name, on_status)
        else:
            pusher = EdsmPusher(self.cfg.edsm_commander_name, key, "EDChronicle", APP_VERSION, on_status)
            pusher.set_game(*self._game_build)
        pusher.start()
        setattr(self, attr, pusher)

    def _on_push_toggled(self, service: str, checked: bool):
        setattr(self.cfg, "raven_push_enabled" if service == RAVEN else "edsm_push_enabled", bool(checked))
        self.cfg_store.save(self.cfg)
        self._restart_pusher(service)

    def _on_push_key_check(self, service: str, save: bool):
        """Save/Test: the key check is network-only on a worker; the DB write stays on the UI thread."""
        running = self._push_checks.get(service)
        if running and running[0].isRunning():
            return
        key = (self.raven_key_edit if service == RAVEN else self.edsm_key_edit).text().strip()
        if not key:
            return
        if service == EDSM and save and not self.state.commander:
            self._push_label(service).setText("Start the game first so the commander is known")
            return
        if service == RAVEN:
            check = lambda: raven_colonial_push.check_key(key)
        else:
            cmdr = self.edsm_name_edit.text().strip()
            check = lambda: edsm_push.check_key(cmdr, key)
        self._push_label(service).setText("Checking key…")
        worker = _PushKeyCheckWorker(service, save, key, check)
        thread = QThread()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_push_key_checked)
        worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)
        self._push_checks[service] = (thread, worker)
        thread.start()

    def _on_push_key_checked(self, service: str, save: bool, key: str, result):
        if not result:
            self._push_label(service).setText("Key not accepted")
            return
        name = result if service == RAVEN else self.state.commander
        if not save:
            self._push_label(service).setText(f"Key OK for CMDR {name}")
            return
        if service == EDSM:
            self.cfg.edsm_commander_name = self.edsm_name_edit.text().strip()
            self.cfg_store.save(self.cfg)
        save_key(self.db, service, name, key)
        (self.raven_key_edit if service == RAVEN else self.edsm_key_edit).clear()
        self._push_label(service).setText(f"Linked to CMDR {name}")
        self._restart_pusher(service)

    def _on_market_radius_changed(self, value: int):
        self.cfg.market_search_radius_ly = int(value)
        self.cfg_store.save(self.cfg)

    def _on_bgs_limit_tier_changed(self, value: int):
        self.cfg.bgs_limit_tier_score = int(value)
        self.cfg_store.save(self.cfg)

    def _on_bgs_limit_bounties_changed(self, value_millions: int):
        self.cfg.bgs_limit_bounties_cr = int(value_millions) * 1_000_000
        self.cfg_store.save(self.cfg)

    def _on_bgs_limit_exploration_changed(self, value_millions: int):
        self.cfg.bgs_limit_exploration_cr = int(value_millions) * 1_000_000
        self.cfg_store.save(self.cfg)

    def _on_bgs_population_targets_toggled(self, checked: bool):
        self.cfg.bgs_population_targets = bool(checked)
        self.cfg_store.save(self.cfg)

    def _allies(self) -> frozenset:
        return _allies_of(self)

    def _refresh_allies_field(self):
        """Shows the allies actually in effect for the current pledge."""
        pledged = (getattr(self.state, "pp_power", None) or "").strip()
        self._allies_field_pledge = pledged
        configured = getattr(self.cfg, "pp_allied_powers", None)
        if configured is None:
            allies = _allies_of(self)
            names = [p for p in ZYADA_COALITION if p.lower() in allies]  # game spellings
            self.allied_powers_mode_label.setText("(automatic — follows your pledge)")
        else:
            names = configured
            self.allied_powers_mode_label.setText("(custom list)")
        self.allied_powers_edit.setText(", ".join(names))
        self._allies_edit_dirty = False

    def _on_allied_powers_edited(self):
        if not self._allies_edit_dirty:
            return
        text = self.allied_powers_edit.text()
        self.cfg.pp_allied_powers = [p.strip() for p in text.split(",") if p.strip()]
        self.engine.allied_powers_config = self.cfg.pp_allied_powers
        self.cfg_store.save(self.cfg)
        self._refresh_allies_field()

    def _on_allied_powers_reset(self):
        self.cfg.pp_allied_powers = None
        self.engine.allied_powers_config = None
        self.cfg_store.save(self.cfg)
        self._refresh_allies_field()

    def _on_always_on_top_changed(self, checked: bool):
        self.cfg.always_on_top = bool(checked)
        self.cfg_store.save(self.cfg)
        flags = self.windowFlags()
        if checked:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()

    def _on_voice_commands_toggled(self, checked: bool):
        self.cfg.voice_commands_enabled = checked
        self.cfg_store.save(self.cfg)
        if checked:
            self._start_voice_commands()
        else:
            self._stop_voice_commands()

    def _ptt_key_button_label(self) -> str:
        key = str(getattr(self.cfg, "push_to_talk_key", "f9") or "f9")
        return f"Key: {key}"

    def _on_push_to_talk_toggled(self, checked: bool):
        self.cfg.push_to_talk_enabled = bool(checked)
        self.cfg_store.save(self.cfg)
        if self._voice_cmd_worker:
            self._voice_cmd_worker.set_push_to_talk(
                self.cfg.push_to_talk_enabled, self.cfg.push_to_talk_key,
            )

    def _on_set_ptt_key_clicked(self):
        if self._ptt_capturing:
            return
        self._ptt_capturing = True
        self.ptt_key_btn.setText("Press a key... (Esc to cancel)")
        from PyQt6.QtWidgets import QApplication
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, event):
        if self._ptt_capturing and event.type() == QEvent.Type.KeyPress:
            self._finish_ptt_capture(event.key())
            return True
        return super().eventFilter(obj, event)

    def _finish_ptt_capture(self, qt_key: int) -> None:
        from PyQt6.QtWidgets import QApplication
        QApplication.instance().removeEventFilter(self)
        self._ptt_capturing = False

        if qt_key == Qt.Key.Key_Escape:
            self.ptt_key_btn.setText(self._ptt_key_button_label())
            return

        _REJECTED_KEYS = {
            Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt,
            Qt.Key.Key_Meta, Qt.Key.Key_AltGr,
        }
        if qt_key in _REJECTED_KEYS:
            self.ptt_key_btn.setText("Can't use a bare modifier key — try again")
            log.warning("Push-to-talk key capture rejected a bare modifier key")
            return

        key_name = QKeySequence(qt_key).toString()
        # keyboard's own name normalization handles case/spacing for the
        # overwhelming majority of keys directly from Qt's toString() output
        # (verified: letters, digits, F-keys, Tab/Space/arrows/Home/End/
        # PageUp/PageDown/Insert/Delete/Backspace/Return/Escape/CapsLock/
        # NumLock/Print/Pause/Menu all pass through as-is). One confirmed
        # exception needs an explicit override; anything else unexpected is
        # caught by the validation call below rather than silently accepted.
        _PTT_KEY_OVERRIDES = {"ScrollLock": "scroll lock"}
        key_name = _PTT_KEY_OVERRIDES.get(key_name, key_name)

        import keyboard
        try:
            keyboard.is_pressed(key_name)
        except Exception:
            self.ptt_key_btn.setText(f"'{key_name}' isn't supported — try a different key")
            log.warning("Push-to-talk key capture: '%s' rejected by keyboard library", key_name)
            return

        self.cfg.push_to_talk_key = key_name
        self.cfg_store.save(self.cfg)
        self.ptt_key_btn.setText(self._ptt_key_button_label())
        if self._voice_cmd_worker:
            self._voice_cmd_worker.set_push_to_talk(
                self.cfg.push_to_talk_enabled, self.cfg.push_to_talk_key,
            )

    def _feedback_volume(self) -> float:
        """Voice-command feedback volume from the Voice Cmds panel slider —
        independent of the main voice and comms volumes."""
        try:
            return float(self.voice_commands_panel.feedback_volume())
        except Exception:
            return 0.5

    def _feedback_tts_scale(self) -> float:
        """Scale factor so feedback phrases play at the feedback volume
        regardless of the main voice volume the TTS engine applies."""
        main_vol = float(getattr(self.cfg, "tts_volume", 0.6))
        if main_vol <= 0:
            return 0.0
        return self._feedback_volume() / main_vol

    def _play_radio_click(self, end: bool = False):
        """Play a PTT-style radio click as the voice-command cue tone.
        Replaces a pure sine-tone beep that read as sharp/piercing through
        headphones even with a fade envelope — winsound.Beep was avoided
        for the same reason (raw square wave, ignores volume control) but
        the tone itself was still the problem.

        Not the shared NPC-comms click (edc/audio/_comms_edge_proc.py):
        that one is deliberately mid-band-only (600-2400Hz) and held to 70%
        headroom so it doesn't compete with the TTS line that follows it
        there — both of those made it read as thin/papery as a standalone
        cue with nothing else playing. This version widens the band down
        into the low-mids and layers in a short decaying low-frequency
        "thump" for actual body, at full configured volume.

        end=True uses a close-click (with a brief static tail) for
        "didn't understand"/"can't do that" cues; end=False (open click,
        just a punch) for "trigger heard, listening now"."""
        def _worker():
            try:
                import numpy as np
                from scipy.signal import butter, sosfilt
                from edc.audio.play_proc import play

                sr  = 22050
                vol = self._feedback_volume()

                n = int(sr * 0.045)
                t = np.linspace(0, 1, n, endpoint=False)
                env = np.exp(-t * 70.0) * (1.0 - np.exp(-t * 700.0))
                click = np.random.normal(0, 1.0, n).astype("float32") * env.astype("float32")
                sos = butter(4, [150, 3000], btype="band", fs=sr, output="sos")
                click = sosfilt(sos, click).astype("float32")

                # Low-frequency punch layered under the click's front edge —
                # this is what was missing: the band-passed noise alone has
                # snap but no weight.
                punch_n = int(sr * 0.025)
                pt = np.arange(punch_n) / sr
                punch_env = np.exp(-pt * 140.0)
                punch = (np.sin(2 * np.pi * 110.0 * pt) * punch_env).astype("float32")
                click[:punch_n] += punch * 0.9

                click = np.tanh(click * 4.0).astype("float32")
                peak = float(np.max(np.abs(click)))
                if peak > 0:
                    click = click / peak * float(vol)

                if end:
                    n_tail = int(sr * 0.08)
                    t_tail = np.linspace(0, 1, n_tail, endpoint=False)
                    tail_env = np.exp(-t_tail * 6.0)
                    tail = np.random.normal(0, 1.0, n_tail).astype("float32") * tail_env.astype("float32")
                    sos2 = butter(3, [300, 3000], btype="band", fs=sr, output="sos")
                    tail = sosfilt(sos2, tail).astype("float32") * float(vol) * 0.28
                    click = np.concatenate([click, tail])

                pcm = (np.clip(click, -1.0, 1.0) * 32767).astype(np.int16).tobytes()

                play(pcm, "SIGNED16", 1, sr, self.voice_commands_panel.output_device(), buffer_ms=40)
            except Exception:
                log.exception("_play_radio_click failed")

        import threading
        threading.Thread(target=_worker, daemon=True).start()

    def _on_voice_listener_ready(self):
        self._voice_ready = True
        self._maybe_announce_online()

    def notify_startup_complete(self):
        """Called from app.py once the launch sequence has run (splash closed,
        window shown, data load and watchers kicked off)."""
        self._startup_complete = True
        self._maybe_announce_online()

    def _maybe_announce_online(self):
        """Speak the one-time startup cue only when everything is actually up.
        Spoken via TTS rather than winsound.Beep: Beep is a raw system tone that
        ignores volume settings entirely, which made startup jarringly loud.
        Half the main voice volume so startup stays unobtrusive."""
        if self._online_announced or not self._startup_complete:
            return
        voice_enabled = bool(getattr(self.cfg, "voice_commands_enabled", False))
        if voice_enabled and not self._voice_ready:
            return
        self._online_announced = True
        self.tts.speak(StatusPhrases.systems_online(), priority=5, volume_scale=self._feedback_tts_scale())

    def _on_journal_shutdown(self):
        """Game closed cleanly (journal Shutdown event). The app stays
        open — the user may still want it for reviewing data or making
        improvements. All speech stops immediately and completely
        silently: drain + interrupt the main Commander Assist channel
        (clear()) and the NPC comms channel (stop_comms()). No spoken
        notice — game shutdown should be inaudible."""
        log.info("Elite Dangerous closed — app staying open; silencing all TTS")
        try:
            self.tts.clear()
        except Exception:
            log.exception("Failed to clear main TTS channel on game shutdown")
        try:
            self.tts.stop_comms()
        except Exception:
            log.exception("Failed to stop comms TTS channel on game shutdown")

    def _on_voice_trigger_heard(self):
        """Trigger word heard. No audio cue — removed per user request: the
        click read as too sharp, and since trigger detection also fires on
        Vosk *partial* results (accepted early for responsiveness, not just
        the more reliable final result), it could play on a brief mis-hear
        of background/game audio as the trigger word, not just a real one."""
        pass

    def _on_voice_unrecognised(self):
        """Trigger word was heard but the phrase matched nothing — closing
        click (with static tail) so the user knows to just retry instead of
        wondering if the system hung.

        Only played when push-to-talk is enabled. Holding the PTT key is a
        deliberate "I'm trying a command now" gesture, so an unrecognised
        result there is real feedback. Without PTT (always-listening/auto
        mode), trigger detection also accepts Vosk's early partial results
        for responsiveness — background game audio/dialogue misheard as
        the trigger word is common, and since nothing deliberate preceded
        it, the click just reads as a harsh, unexplained noise (confirmed
        via user report) rather than useful feedback."""
        if not getattr(self.cfg, "push_to_talk_enabled", False):
            return
        self._play_radio_click(end=True)

    def _on_voice_command(self, tab_name: str):
        row = self._sidebar_row_by_name.get(tab_name)
        if row is None:
            return
        self.sidebar.setCurrentRow(row)

    def _on_ship_voice_command(self, phrase: str):
        """Dispatch a recognised ship voice command via pydirectinput."""
        from edc.core.ship_command_dispatcher import game_window_focused
        if not game_window_focused():
            # Keystrokes land in whatever window has focus — sending them while
            # the game isn't foreground would type into our own UI (arrow keys
            # move the sidebar = "menu changed by itself") or another app.
            log.info("Ship command '%s' skipped — Elite Dangerous is not the focused window", phrase)
            self._play_radio_click(end=True)
            return
        cmds = self.voice_commands_panel.active_commands()
        for cmd in cmds:
            if cmd.get("phrase", "").lower() == phrase.lower():
                binding = cmd.get("_binding")
                repeat  = int(cmd.get("repeat", 1))
                if binding:
                    import threading
                    threading.Thread(
                        target=self._ship_dispatcher.dispatch,
                        args=(binding, repeat),
                        daemon=True,
                    ).start()
                    log.info("Ship command fired: '%s' → %s (×%d)", phrase, cmd.get("action"), repeat)
                    confirm = cmd.get("confirm", "").strip()
                    if confirm:
                        self.tts.speak(confirm, priority=3, volume_scale=self._feedback_tts_scale())
                return

    def _on_tts_enabled_changed(self, checked: bool):
        try:
            self.cfg.tts_enabled = bool(checked)
            self.tts.load_from_config(self.cfg)
            self.cfg_store.save(self.cfg)
        except Exception:
            log.exception("Setting not saved")

    def _on_main_voice_changed(self, idx: int):
        try:
            self.cfg.tts_voice_index = idx
            self.cfg_store.save(self.cfg)
        except Exception:
            log.exception("Setting not saved")

    def _test_main_voice(self):
        idx = self.voice_combo.currentIndex()
        self.tts.speak_test("Main voice active. How do I sound, Commander?", idx)

    def _on_tts_volume_changed(self, val: int):
        try:
            self.tts_vol_label.setText(f"{val}%")
            self.cfg.tts_volume = val / 100.0
            self.tts.load_from_config(self.cfg)
            self.cfg_store.save(self.cfg)
        except Exception:
            log.exception("Setting not saved")

    def _on_comms_volume_changed(self, val: int):
        try:
            self.comms_vol_label.setText(f"{val}%")
            self.cfg.comms_volume = val / 100.0
            self.tts.load_from_config(self.cfg)
            self.cfg_store.save(self.cfg)
        except Exception:
            log.exception("Setting not saved")

    def _on_comms_enabled_changed(self, checked: bool):
        try:
            self.cfg.comms_enabled = bool(checked)
            self.tts.load_from_config(self.cfg)
            self.cfg_store.save(self.cfg)
        except Exception:
            log.exception("Setting not saved")

    def _handle_combat_quip(self, event_type: str, evt: dict):
        if not getattr(self.cfg, "tts_enabled", False):
            return
        now = time.monotonic()
        if now < self._commander_quip_cooldown_until:
            return

        pledged = (getattr(self.state, "pp_power", None) or "").strip()
        ctrl    = (getattr(self.state, "system_controlling_power", None) or "").strip()
        system_powers = [p.strip() for p in (getattr(self.state, "system_powers", []) or [])]
        pp_state = getattr(self.state, "system_powerplay_state", None)
        squadron_faction = squadron_faction_name(getattr(self.state, "factions", None))

        def _wording(reason: str, wanted: bool, bounty, power: str) -> str:
            """Picks which phrase pool fits, once _callout_reason() has
            already decided a quip is warranted at all -- presentation
            only, not a gating decision."""
            if wanted and isinstance(bounty, int) and bounty >= 500_000:
                return CombatPhrases.wanted_target_scan()
            # reason == "enemy" also covers plain LegalStatus Hostile/Enemy
            # and a Wanted-rank match -- neither implies any PowerPlay
            # stake here, so this must independently re-check we actually
            # have PP presence in this system before using the PP wording
            # (confirmed live: a Li Yong-Rui CZ ship got "enemy of the
            # cause" phrasing in a system our pledged power had zero
            # presence in, purely because its power differed from ours).
            if (
                reason == "enemy" and is_rival_power(power, pledged, _allies_of(self))
                and in_my_pp_space(pledged, ctrl, system_powers, pp_state)
            ):
                return CombatPhrases.powerplay_enemy_scan()
            return CombatPhrases.high_value_contact_scan()

        quip = ""
        if event_type == "ReceiveText":
            from_raw = evt.get("From") or ""
            if "$npc_name_decorate" not in from_raw:
                return
            # Parse pilot name from "$npc_name_decorate:#name=X;"
            pilot_name = ""
            if "#name=" in from_raw:
                pilot_name = from_raw.split("#name=", 1)[1].rstrip(";").strip()
            if not pilot_name:
                return
            contacts = getattr(self.state, "combat_contacts", {}) or {}
            contact = next(
                (c for c in contacts.values()
                 if isinstance(c, dict) and c.get("Pilot") == pilot_name),
                None,
            )
            if not contact:
                return
            player_combat_rank = (getattr(self.state, "ranks", None) or {}).get("Combat")
            reason = _callout_reason(
                bool(contact.get("Hostile")), bool(contact.get("Enemy")), bool(contact.get("Wanted")),
                contact.get("Power", ""), contact.get("Faction", ""),
                pledged, squadron_faction, ctrl, system_powers, pp_state,
                pilot_rank=contact.get("Rank", ""), player_combat_rank=player_combat_rank,
                ship_has_weapons=getattr(self.state, "ship_has_weapons", None),
                allies=_allies_of(self),
            )
            if reason is not None:
                quip = CombatPhrases.npc_challenge()
        elif event_type == "ShipTargeted":
            if not evt.get("TargetLocked") or int(evt.get("ScanStage", 0) or 0) < 3:
                return
            power  = (evt.get("Power") or "").strip()
            legal  = str(evt.get("LegalStatus") or "").strip().lower()
            wanted = legal == "wanted"
            hostile = legal == "hostile"
            legal_enemy = legal == "enemy"
            bounty = evt.get("Bounty")
            faction = evt.get("Faction") or ""
            pilot_rank = str(evt.get("PilotRank") or "").strip()
            player_combat_rank = (getattr(self.state, "ranks", None) or {}).get("Combat")
            reason = _callout_reason(
                hostile, legal_enemy, wanted, power, faction, pledged, squadron_faction,
                ctrl, system_powers, pp_state,
                pilot_rank=pilot_rank, player_combat_rank=player_combat_rank,
                ship_has_weapons=getattr(self.state, "ship_has_weapons", None),
                allies=_allies_of(self),
            )
            if reason is not None:
                quip = _wording(reason, wanted, bounty, power)

        if not quip:
            return
        self._commander_quip_cooldown_until = now + 30.0
        if event_type == "ReceiveText":
            QTimer.singleShot(2000, lambda q=quip: self.tts.speak(q, priority=3))
        else:
            self.tts.speak(quip, priority=3)

    def _handle_comms_tts(self, evt: dict):
        if not getattr(self.cfg, "comms_enabled", False):
            return
        channel = evt.get("Channel") or ""
        if channel in ("squadron", "wing", "squadronleader"):
            msg = (evt.get("Message_Localised") or evt.get("Message") or "").strip()
            if not msg or msg.startswith("$"):
                return
            from_name = evt.get("From_Localised") or evt.get("From") or "Squadron"
            label = "Wing" if channel == "wing" else "Squadron"
            self.tts.speak_squadron(f"{label}, {from_name}: {msg}")
            return
        if channel == "player":
            # Direct/private tell — notify only, don't read the content out
            # (unlike squadron/local chatter, a private message may not be
            # meant for whoever's in earshot).
            msg = (evt.get("Message_Localised") or evt.get("Message") or "").strip()
            if not msg or msg.startswith("$"):
                return
            from_name = evt.get("From_Localised") or evt.get("From") or "a commander"
            self.tts.speak(f"Commander, private message from {from_name}.", priority=6)
            return
        if channel in ("friend", "direct", "voicechat"):
            return
        msg = (evt.get("Message_Localised") or evt.get("Message") or "").strip()
        if not msg or msg.startswith("$"):
            return
        self.tts.speak_comms(msg)

    def _announce_loaded_system_bodies(self):
        if not getattr(self.cfg, "tts_enabled", False):
            return
        events = getattr(self.cfg, "tts_events", {}) or {}
        bodies = getattr(self.state, "bodies", {}) or {}
        if not bodies:
            return

        # Confirmed live: this fired for a ship with no Detailed Surface
        # Scanner fitted at all -- nothing to actually act on the callout
        # with. Same "unknown vs confirmed absent" posture as the
        # ship_has_weapons check elsewhere: suppress only on a confirmed
        # False (a real Loadout already seen this session with no DSS),
        # not on None (no Loadout event yet).
        if events.get("Scan", False) and getattr(self.state, "ship_has_dss", None) is not False:
            threshold = int(getattr(self.cfg, "min_planet_value_100k", 5) or 5) * 100_000
            hv_count = sum(
                1 for rec in bodies.values()
                if isinstance(rec, dict)
                and isinstance(rec.get("EstimatedValue"), int)
                and rec["EstimatedValue"] >= threshold
                and not rec.get("DSSMapped", False)
            )
            if hv_count > 0:
                self.tts.speak(ExplorationPhrases.valuable_bodies_summary(hv_count), priority=5)

        if events.get("FSSBodySignals", False):
            bio_signals   = getattr(self.state, "bio_signals",   {}) or {}
            geo_signals   = getattr(self.state, "geo_signals",   {}) or {}
            human_signals = getattr(self.state, "human_signals", {}) or {}
            bio_bodies   = sum(1 for v in bio_signals.values()   if int(v or 0) > 0)
            geo_bodies   = sum(1 for v in geo_signals.values()   if int(v or 0) > 0)
            human_bodies = sum(1 for v in human_signals.values() if int(v or 0) > 0)
            if bio_bodies or geo_bodies or human_bodies:
                self.tts.speak(
                    ExplorationPhrases.signals_summary(bio_bodies, geo_bodies, human_bodies),
                    priority=5
                )
                # Mark all signal bodies as announced so FSSBodySignals doesn't repeat them
                for body in bio_signals:
                    if int(bio_signals.get(body) or 0) > 0:
                        self._tts_spoken_signal_bodies.add(body)
                for body in geo_signals:
                    if int(geo_signals.get(body) or 0) > 0:
                        self._tts_spoken_signal_bodies.add(body)
                for body in human_signals:
                    if int(human_signals.get(body) or 0) > 0:
                        self._tts_spoken_signal_bodies.add(body)

    def _tts_priority(self, event_type: str) -> int:
        """Lower number = higher urgency."""
        PRIORITIES = {
            "Interdicted":        1,
            "EscapeInterdiction": 1,
            "UnderAttack":        1,
            "ShipTargeted":       2,
            "Scanned":            2,
            "Scan":               3,
            "ScanOrganic":        3,
            "SellOrganicData":    3,
            "StartJump":          4,
            "FSDJump":            4,
            "Location":           4,
            "LoadGame":           4,
            "SAASignalsFound":    5,
            "FSSBodySignals":     5,
            "FSSSignalDiscovered": 5,
            "SAAScanComplete":    6,
            "Disembark":          3,
            "FSSAllBodiesFound":  6,
            "Bounty":             6,
            "FactionKillBond":    6,
            "CodexEntry":         8,
            "MissionCompleted":   8,
        }
        return PRIORITIES.get(event_type, 5)

    def _schedule_hud_refresh(self):
        """Coalesce multiple rapid journal events into a single UI refresh."""
        try:
            if self._hud_refresh_pending:
                return
            self._hud_refresh_pending = True

            # 75ms feels "live" but avoids thrashing during FSS/DSS bursts.
            self._hud_refresh_timer.start(75)
        except Exception:
            # Worst case: fall back to immediate refresh
            self._hud_refresh_pending = False
            try:
                self._refresh_hud()
            except Exception:
                log.exception("UI refresh error (fallback)")

    def _do_hud_refresh(self):
        """Timer callback for the debounced HUD refresh."""
        self._hud_refresh_pending = False
        try:
            self._refresh_hud()
        except Exception:
            log.exception("UI refresh error")

    def _derive_pp_action(self, pledged, ctrl, pp_state, powers):
        return self.powerplay_panel.derive_pp_action(
            pledged, ctrl, pp_state, powers
        )

    def _format_poi_line(self, poi: Dict[str, Any]) -> str:
        """One-line, low-noise POI formatting for HUD."""
        try:
            title = fmt.text(poi.get("title") or "POI", default="POI")
            body = fmt.text(poi.get("body") or "", default="")
            note = fmt.text(poi.get("note") or "", default="")
            cat = fmt.text(poi.get("category") or "", default="")
            bits = []
            if cat:
                bits.append(cat)
            bits.append(title)
            if body:
                bits.append(f"@ {body}")
            line = " — ".join([" ".join(bits[:2]).strip(), " ".join(bits[2:]).strip()]).strip(" —")
            if note:
                line = f"{line} — {note}"
            return line.strip()
        except Exception:
            return ""

    def _format_farm_line(self, farm: Dict[str, Any]) -> str:
        """One-line, low-noise farming formatting for HUD."""
        try:
            name = fmt.text(farm.get("name") or "Farming", default="Farming")
            body = fmt.text(farm.get("body") or "", default="")
            method = fmt.text(farm.get("method") or "", default="")
            mats = farm.get("key_materials") or farm.get("materials") or []
            mats_txt = ""
            if isinstance(mats, list):
                top = [fmt.text(x, default="") for x in mats][:2]
                top = [x for x in top if x]
                if top:
                    mats_txt = ", ".join(top)
            bits = [name]
            if body:
                bits.append(f"@ {body}")
            if method:
                bits.append(method)
            line = " — ".join([b for b in bits if b])
            if mats_txt:
                line = f"{line} (e.g. {mats_txt})"
            return line.strip()
        except Exception:
            return ""

    def _maybe_add_system_intel_hints(self, lines: List[str]) -> None:
        """Add POI/Farming hints once per system change (non-spammy)."""
        try:
            sys_name = fmt.text(getattr(self.state, "system", None), default="").strip()
            sys_addr = getattr(self.state, "system_address", None)
            addr_key = str(sys_addr) if isinstance(sys_addr, int) else ""
            if not sys_name:
                return

            system_key = f"{sys_name}|{addr_key}"
            if system_key == self._last_intel_system_key:
                return
            self._last_intel_system_key = system_key

            pois = self.external_intel.get_pois(sys_name, sys_addr if isinstance(sys_addr, int) else None) or []
            farms = self.farming_locations.get_for_system(sys_name) if sys_name else []

            poi_lines = []
            if isinstance(pois, list):
                for p in pois[:3]:
                    if isinstance(p, dict):
                        s = self._format_poi_line(p)
                        if s:
                            poi_lines.append(s)

            farm_lines = []
            if isinstance(farms, list):
                for f in farms[:2]:
                    if isinstance(f, dict):
                        s = self._format_farm_line(f)
                        if s:
                            farm_lines.append(s)

            if poi_lines:
                lines.append(f"📌 POI: {poi_lines[0]}")
                for extra in poi_lines[1:]:
                    lines.append(f"   ↳ {extra}")

            if farm_lines:
                lines.append(f"⛏️ Farming: {farm_lines[0]}")
                for extra in farm_lines[1:]:
                    lines.append(f"   ↳ {extra}")
        except Exception:
            log.exception("Failed to add system intel hints")

    @staticmethod
    def _megaship_conflict_hud_suffix(system_conflicts) -> str:
        war = active_system_war(system_conflicts)
        if not war:
            return ""
        return f" — ⚠ {war[0]}: {html.escape(war[1])} vs {html.escape(war[2])}, expect hostiles"

    def _refresh_hud(self):
        # Keep Settings' allies field in step with a pledge change (cheap check).
        if (getattr(self.state, "pp_power", None) or "").strip() != getattr(self, "_allies_field_pledge", None) \
                and hasattr(self, "allied_powers_edit") and not self.allied_powers_edit.hasFocus():
            self._refresh_allies_field()
        parts = []
        lines = []
        hud_colours = {}  # line -> colour: the CG and PP lines stand out from the rest
        self._pp_action_text = ""
        action_state = self._compute_action_state()
        if (
            self.state.commander
            or self.state.ship
            or self.state.credits is not None
            or self.state.system
        ):
            parts.append(f"CMDR {self.state.commander or '?'}")
        if self.state.ship:
            # state.ship stores the internal symbol ('krait_mkii') — the
            # journal's Commander/LoadGame events never localise it. Pretty
            # display via the FDevIDs ship table; raw symbol as fallback.
            ship_display = self.ship_names.display_name(self.state.ship) or self.state.ship
            parts.append(f"Ship: {ship_display}")
        if self.state.credits is not None:
            parts.append(f"Credits: {fmt.credits(self.state.credits, default='?')}")
        if self.state.system:
            if getattr(self.state, "in_hyperspace", False):
                sc = getattr(self.state, "jump_star_class", None)
                if sc:
                    parts.append(f"Jumping to: {self.state.system} ({sc})")
                else:
                    parts.append(f"Jumping to: {self.state.system}")
            else:
                parts.append(f"System: {self.state.system}")

        if self.state.pp_power:
            # Keep it compact
            pr = self.state.pp_rank if self.state.pp_rank is not None else "?"
            me = self.state.pp_merits if self.state.pp_merits is not None else "?"
            parts.append(f"PP: {self.state.pp_power} (R{pr} M{me})")
        if self.state.last_event:
            parts.append(f"Last: {self.state.last_event}")
        if parts:
            lines.append(" | ".join(parts))

        # PowerPlay: one-line "what can I do here?" hint (only if pledged and PP context exists)
        try:
            pledged = getattr(self.state, "pp_power", None)
            ctrl = getattr(self.state, "system_controlling_power", None)
            pp_state = getattr(self.state, "system_powerplay_state", None) or ""
            getattr(self.state, "system_powerplay_reinforcement", None)
            getattr(self.state, "system_powerplay_undermining", None)
            getattr(self.state, "system_powerplay_control_progress", None)
            powers = getattr(self.state, "system_powers", None) or []

            action = self._derive_pp_action(pledged, ctrl, pp_state, powers)
            if action:
                self._pp_action_text = f"PP Action: {action}"
        except Exception:
            pass

        # Ensure PowerPlay tab updates whenever HUD refreshes
        try:
            self._refresh_powerplay()
        except Exception:
            pass

        # ---- Update session tracker ----
        try:
            kills = getattr(self.state, "session_kills", 0)
            combat_session = int(getattr(self.state, "combat_session_collected", 0) or 0)
            combat_unsold = int(getattr(self.state, "combat_unsold_total", 0) or 0)

            exploration_session = int(getattr(self.state, "exploration_session_collected_est", 0) or 0)
            exploration_unsold = int(getattr(self.state, "exploration_unsold_total_est", 0) or 0)

            exo_session = int(getattr(self.state, "exobiology_session_collected_est", 0) or 0)
            exo_unsold = int(getattr(self.state, "exobiology_unsold_total_est", 0) or 0)

            pp_merits_session = int(
                getattr(self.state, "pp_merits_session", 0) or 0
            )
            pp_cell = f"<span style='color:#DDA0DD;'>PP Merits: +{pp_merits_session:,}</span>" if pp_merits_session > 0 else ""

            # Two-column grid instead of one tall stacked column — was pushing
            # everything below the header down by 8 lines' worth of height.
            self.session_panel.setText(
                "<table cellspacing='0' cellpadding='0' style='margin-top:2px;'>"
                f"<tr><td style='padding-right:14px;'>Session</td><td></td></tr>"
                f"<tr><td style='padding-right:14px;'>Kills: {kills}</td><td>{pp_cell}</td></tr>"
                f"<tr><td style='padding-right:14px;color:#FF8C66;'>Combat: {combat_session:,} cr</td>"
                f"<td style='color:#FFB199;'>Combat Unsold: {combat_unsold:,} cr</td></tr>"
                f"<tr><td style='padding-right:14px;color:#87CEFA;'>Exploration: {exploration_session:,} cr</td>"
                f"<td style='color:#B7E3FF;'>Expl. Unsold: {exploration_unsold:,} cr</td></tr>"
                f"<tr><td style='padding-right:14px;color:#7CFC98;'>Exobio: {exo_session:,} cr</td>"
                f"<td style='color:#BDFCC9;'>Exo Unsold: {exo_unsold:,} cr</td></tr>"
                "</table>"
            )

        except Exception:
            pass

        # ---- Update route tracker ----
        try:
            if not getattr(self.state, "in_hyperspace", False):
                route_target = getattr(self.state, "route_target_system", None)
                route_star_class = getattr(self.state, "route_target_star_class", None)
                route_jumps = getattr(self.state, "route_remaining_jumps", None)

                target_txt = route_target if isinstance(route_target, str) and route_target.strip() else "-"
                star_label, star_color = self._get_star_class_label_and_color(route_star_class)
                jumps_txt = str(route_jumps) if isinstance(route_jumps, int) else "-"

                if star_label:
                    next_line = (
                        f"Next: {target_txt} "
                        f"(<span style='color:{star_color};'>{star_label}</span>)"
                    )
                else:
                    next_line = f"Next: {target_txt}"

                self.route_panel.setText(
                    "Route<br>"
                    f"{next_line}<br>"
                    f"Jumps: {jumps_txt}"
                )
        except Exception:
            pass

        # PowerPlay status + action (ONLY if PP context exists in this system)
        try:
            pledged = self.state.pp_power
            ctrl = getattr(self.state, "system_controlling_power", None)
            pp_state = getattr(self.state, "system_powerplay_state", None)
            pw = getattr(self.state, "system_powers", None) or []
            prog = getattr(self.state, "system_powerplay_conflict_progress", None) or {}

            has_pp_context = bool(ctrl or pp_state or pw or prog)

            if pledged and has_pp_context:
                # --- Status line (HUD only) ---
                if ctrl == "Unoccupied":
                    ptxt = ", ".join([p for p in pw[:3] if isinstance(p, str)])
                    extra = f" | Powers: {ptxt}" if ptxt else ""
                    lines.append(f"🟡 PP: Neutral ({ctrl}) — {pp_state or 'Active'}{extra}")
                elif ctrl and ctrl == pledged:
                    lines.append(f"🟢 PP: Friendly space ({ctrl}) — {pp_state or 'Active'}")
                elif ctrl and not is_rival_power(ctrl, pledged, _allies_of(self)):
                    lines.append(f"🔵 PP: Allied ({ctrl}) — {pp_state or 'Active'}")
                elif ctrl and ctrl != pledged:
                    lines.append(f"🔴 PP: Enemy-Controlled ({ctrl}) — {pp_state or 'Active'} (caution)")
                else:
                    ptxt = ", ".join([p for p in pw[:3] if isinstance(p, str)])
                    extra = f" | Powers: {ptxt}" if ptxt else ""
                    lines.append(f"🟡 PP: {pp_state or 'Active'}{extra}")
                hud_colours[lines[-1]] = POWER_COLOURS.get(ctrl, "#E0E0E0")

                # --- Action hint (Overview only) ---
                s = str(pp_state or "").lower()
                friendly = bool(ctrl and ctrl == pledged)
                enemy = bool(ctrl and ctrl != "Unoccupied" and is_rival_power(ctrl, pledged, _allies_of(self)))

                action = None
                if "stronghold" in s or "fortified" in s:
                    if friendly:
                        action = "Fortify"
                    elif enemy:
                        action = "Enemy Stronghold"
                elif "contested" in s or "conflict" in s:
                    action = "Conflict ongoing"
                elif "unoccupied" in s:
                    if pledged in pw:
                        action = "Unoccupied"

                if action:
                    # Keep formatting consistent with the earlier PP action text.
                    if not self._pp_action_text:
                        self._pp_action_text = f"PP Action: {action}"
        except Exception:
            pass

        cgs = getattr(self.state, "community_goals", {}) or {}
        active = []
        for _cgid, rec in cgs.items():
            if not isinstance(rec, dict):
                continue
            if rec.get("IsComplete"):
                continue
            if rec.get("Title"):
                active.append(rec)
        if active:
            # Prefer the most recently joined CG if present
            prefer = getattr(self.state, "last_cg_joined", None)
            chosen = None
            if isinstance(prefer, int):
                chosen = cgs.get(prefer)
            if not isinstance(chosen, dict) or not chosen.get("Title") or chosen.get("IsComplete"):
                chosen = active[0]

            title = chosen.get("Title", "Community Goal")
            sysn = chosen.get("SystemName")
            mkt = chosen.get("MarketName")
            exp = chosen.get("Expiry")
            tier = chosen.get("TierReached")
            top = chosen.get("TopTierName")
            pc = chosen.get("PlayerContribution")

            loc = " — ".join([x for x in [sysn, mkt] if x])
            "/".join([x for x in [tier, top] if x])
            pc_txt = f"{pc:,}" if isinstance(pc, int) else "?"

            # Convert expiry timestamp to "Ends in Xd Yh"
            ends_txt = ""
            try:
                if isinstance(exp, str) and exp.endswith("Z"):
                    from datetime import datetime, timezone

                    expiry_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
                    now = datetime.now(timezone.utc)
                    remaining = expiry_dt - now

                    if remaining.total_seconds() > 0:
                        days = remaining.days
                        hours = int((remaining.seconds) / 3600)
                        if days > 0:
                            ends_txt = f"{days}d {hours}h"
                        else:
                            ends_txt = f"{hours}h"
            except Exception:
                ends_txt = ""

            percentile = chosen.get("PlayerPercentileBand")
            percentile_txt = f"Top {percentile}%" if isinstance(percentile, int) else ""
        
            bits = [f"CG: {title}"]
            if loc:
                bits.append(loc)
            bits.append(f"You {pc_txt}")
            if percentile_txt:
                bits.append(percentile_txt)
            if ends_txt:
                bits.append(f"Ends in {ends_txt}")
            lines.append(" | ".join(bits))
            hud_colours[lines[-1]] = CG_COLOUR

        # One-line "action hints" (what's worth doing in THIS system)
        try:
            min_100k = int(getattr(self.cfg, "min_planet_value_100k", 5) or 5)
        except Exception:
            min_100k = 5
        min_value = min_100k * 100_000
        max(300_000, int(min_value * 0.20))

        try:
            exo_m = int(getattr(self.cfg, "exo_high_value_m", 2) or 2)
        except Exception:
            exo_m = 2
        exo_min = exo_m * 1_000_000

        # keep labels in sync
        try:
            self.exo_min_label.setText(f"{exo_m}M")
        except Exception:
            pass

        if action_state["exploration"]:
            lines.append(action_state["exploration"])

        if action_state["rings"]:
            lines.append(action_state["rings"])

        # _compute_action_state() is the single authority for all exobiology
        # Action lines (including "possible high-value exo genus") — this
        # used to also recompute the exact same high-value-genus check
        # independently here, producing two near-identical lines back to
        # back (one saying "DSS confirmed", one not, for the same bodies).
        if action_state["exobiology"]:
            lines.extend(action_state["exobiology"])

        # Only count "high value exo" when we have ScanOrganic-derived records (values may exist)
        exo_incomplete = 0
        exo_hv_incomplete = 0
        for _k, rec in (self.state.exo or {}).items():
            if not isinstance(rec, dict):
                continue
            last = (rec.get("LastScanType") or "").upper()
            if last == "CODEX":
                continue
            if rec.get("Complete"):
                continue
            exo_incomplete += 1
            base_v = rec.get("BaseValue")
            pot_v = rec.get("PotentialValue")
            hv = base_v if isinstance(base_v, int) else (pot_v if isinstance(pot_v, int) else None)
            if isinstance(hv, int) and hv >= exo_min:
                exo_hv_incomplete += 1

        if exo_incomplete:
            lines.append(f"🔬 Action: {exo_hv_incomplete} high-value exo incomplete (≥ {exo_m}M) | {exo_incomplete} exo incomplete")

        # Journal-derived system signals (NonBodyCount + discovered signal list)
        try:
            total = getattr(self.state, "system_body_count", None)
            # state.bodies includes both personally-scanned bodies and ones
            # backfilled from Spansh/DB cache -- resolved_body_ids only
            # counts personal Scan events, which under-counts (and can read
            # 0-1) for an already-catalogued system nobody's individually
            # scanned yet. "known" here means genuinely known (from any
            # source), not "personally scanned by you".
            known = len(getattr(self.state, "bodies", {}) or {})
            resolved = len(getattr(self.state, "resolved_body_ids", set()) or set())
            # Always shown (not just while incomplete) -- matches the
            # Exploration tab's persistent progress line (per user request).
            # Mirrors exploration_panel.py's exact fix: once every body's
            # data is already known (Spansh/DB backfill, typically a
            # pre-discovered system honked at Progress=1.0), lead with
            # that instead of resolved/total -- otherwise a fully known
            # system reads as "still need to FSS" even though nothing is
            # actually missing (confirmed live: this exact Overview line
            # still showed "1/25 resolved" after the Exploration tab was
            # already fixed to read "All 25 bodies known" -- same bug,
            # separate duplicated display).
            if isinstance(total, int) and total > 0:
                if known >= total:
                    fss_note = f" — {resolved}/{total} revealed in your own FSS scan" if resolved < total else ""
                    lines.append(f"🔎 Intel: All {total} bodies known{fss_note}")
                else:
                    extra = f" — {known} known via Spansh/DB" if known > resolved else ""
                    lines.append(
                        f"🔎 Intel: {resolved}/{total} bodies resolved (FSS){extra}"
                    )
        except Exception:
            pass

        # Low-noise “POI-like” cues: surface only when we have discovered notable phenomena / megaships (journal-derived)
        try:
            sigs = getattr(self.state, "system_signals", None) or []
            phen = 0
            mega = 0
            gen_ships = []
            tour = 0
            for s in sigs:
                if not isinstance(s, dict):
                    continue
                if s.get("Category") == "Phenomena":
                    phen += 1
                if s.get("Category") == "Megaship":
                    name = s.get("SignalName") or ""
                    mega_key = MegashipTracker.key(getattr(self.state, "system_address", None), name)
                    if not self.megaship_tracker.has_seen(mega_key):
                        # Generation Ships are lore-named Megaships, worth
                        # calling out by name rather than folding into the
                        # generic count (per user request).
                        if "generation ship" in name.lower():
                            gen_ships.append(name)
                        else:
                            mega += 1
                if s.get("Category") == "TouristBeacon":
                    tour += 1
            if phen:
                # No count here -- Frontier's FSSSignalDiscovered gives no
                # distinguishing field for multiple phenomena sources in the
                # same system (no BodyID, no coordinates), so our dedup can
                # collapse genuinely separate sources into one tracked
                # signal. A number here would misleadingly imply an exact
                # count; this is presence-only ("detected"), not a tally.
                lines.append("✨ Action: Stellar phenomena detected")
            if mega:
                suffix = self._megaship_conflict_hud_suffix(getattr(self.state, "system_conflicts", None))
                lines.append(f"🚢 Action: Megaship signals discovered ({mega}){suffix}")
            if gen_ships:
                lines.append(f"🚀 Action: Generation Ship discovered: {', '.join(gen_ships)}")
            if tour:
                lines.append(f"✨ Action: Tourist Beacon discovered ({tour})")
        except Exception:
            pass

        # Geological (journal-derived; useful for material farming)
        try:
            geo_bodies = 0
            for _b, n in (getattr(self.state, "geo_signals", None) or {}).items():
                if isinstance(n, int) and n > 0:
                    geo_bodies += 1
            if geo_bodies:
                lines.append(f"🪨 Action: Geological signals on {geo_bodies} bodies")
        except Exception:
            pass

        # Materials shortlist (journal-derived; requires landable + Geo; improves “what do I land on first?”)
        try:
            mat_targets = 0
            mat_scanned = 0
            for _body, rec in (self.state.bodies or {}).items():
                if not isinstance(rec, dict):
                    continue
                landable = rec.get("Landable")
                if landable is not True:
                    continue
                geo = rec.get("GeoSignals", 0) or 0
                if not (isinstance(geo, int) and geo > 0):
                    continue
                mat_targets += 1

                mats = rec.get("Materials") or {}
                if isinstance(mats, dict) and any(isinstance(v, (int, float)) for v in mats.values()):
                    mat_scanned += 1

            if mat_targets > 0:
                if mat_scanned > 0:
                    lines.append(f"⛏️ Action: Materials shortlist ready ({mat_scanned}/{mat_targets} targets scanned)")
                else:
                    lines.append(f"⛏️ Action: Materials targets available ({mat_targets} landable geo) — scan bodies")
        except Exception:
            pass

        # Low-inventory RAW mats available in THIS system (journal-derived; requires Scan.Materials)
        try:
            low_threshold = 25
            inv_raw = getattr(self.state, "materials_raw", {}) or {}
            low_raw = set()
            if isinstance(inv_raw, dict):
                for k, v in inv_raw.items():
                    if isinstance(k, str) and isinstance(v, int) and v <= low_threshold:
                        low_raw.add(k.strip().lower())

            avail_keys = []
            if low_raw:
                for _body, rec in (self.state.bodies or {}).items():
                    if not isinstance(rec, dict):
                        continue
                    if rec.get("Landable") is not True:
                        continue
                    geo = rec.get("GeoSignals", 0) or 0
                    if not (isinstance(geo, int) and geo > 0):
                        continue
                    mats = rec.get("Materials") or {}
                    if not isinstance(mats, dict):
                        continue
                    for mk, pct in mats.items():
                        if not isinstance(mk, str) or not isinstance(pct, (int, float)):
                            continue
                        mk2 = mk.strip().lower()
                        if mk2 in low_raw and mk2 not in avail_keys:
                            avail_keys.append(mk2)

            if avail_keys:
                mats_loc = getattr(self.state, "materials_localised", {}) or {}
                names = []
                for key in avail_keys[:4]:
                    disp = mats_loc.get(key) if isinstance(mats_loc, dict) else None
                    disp = disp or key.replace("_", " ").title()
                    names.append(disp)
                tail = "…" if len(avail_keys) > 4 else ""
                lines.append(f"🧩 Action: Low RAW mats available in-system ({', '.join(names)}{tail})")
        except Exception:
            pass

        # Low materials inventory (journal-derived; independent of any planner)
        try:
            low_threshold = 25
            total_zero = 0
            total_low = 0
            for src_name in ("materials_raw", "materials_manufactured", "materials_encoded"):
                src = getattr(self.state, src_name, {}) or {}
                if not isinstance(src, dict):
                    continue
                for _k, v in src.items():
                    if not isinstance(v, int):
                        continue
                    if v == 0:
                        total_zero += 1
                    if v <= low_threshold:
                        total_low += 1
            if total_low > 0:
                lines.append(f"🧰 Action: Low materials stock (≤{low_threshold}) — {total_low} items ({total_zero} zero)")
        except Exception:
            pass

        # System-entry advisory hints (POIs + farming), once per system change
        self._maybe_add_system_intel_hints(lines)

        # Mirror only the action lines into Overview (clickable links to tabs)
        try:
            contact_lines = []
            action_lines = []
            intel_lines = []
            seen = set()
            has_pp_action = False
            # PP enemy scan alerts (Overview only)
            # Contact Alert
            try:
                for alert in (getattr(self.state, "pp_enemy_alerts", None) or []):
                    if not isinstance(alert, str):
                        continue
                    msg = alert
                    if msg and msg not in seen:
                        seen.add(msg)
                        contact_lines.append(
                            f'<span style="color:#FF4444;">⚠ {msg}</span>'
                        )
            except Exception:
                pass

            for ln in (lines or []):
                if not isinstance(ln, str) or not ln.strip():
                    continue
                if ln in seen:
                    continue
                seen.add(ln)
                ll = ln.lower()
                if "action:" in ll:
                    action_lines.append(ln)
                elif "intel:" in ll or "poi:" in ll:
                    intel_lines.append(ln)

            # PP action line
            pp_txt = getattr(self, "_pp_action_text", "") or ""
            if pp_txt:
                has_pp_action = True

            final_lines = []
            if contact_lines:
                final_lines.extend(contact_lines[:3])
            if action_lines:
                final_lines.extend(action_lines[:6])
            if intel_lines:
                final_lines.extend(intel_lines[:4])
            if has_pp_action:
                final_lines.append(pp_txt)
            exo_txt = high_value_line(
                self._exo_predictions(), int(getattr(self.cfg, "exo_overview_alert_m", 30) or 30)
            )
            if exo_txt:
                final_lines.append(exo_txt)

            self._animate_overview_update("<br>".join(final_lines))
        except Exception:
            pass

        # Suppress Action/Intel/POI lines from HUD -- they're mirrored into
        # the Overview panel's action box already (final_lines above), so
        # showing them here too just duplicates the same line twice on screen.
        clean_lines = [
            ln for ln in lines
            if "Action:" not in ln and "Intel:" not in ln and "POI:" not in ln
        ]
        self.hud.setText("<br>".join(
            f'<span style="color:{hud_colours[ln]}; font-weight:bold;">{html.escape(ln)}</span>'
            if ln in hud_colours else html.escape(ln) for ln in clean_lines) if clean_lines else "Not connected")
        self._refresh_system_card()
        self._refresh_exploration()
        self._refresh_exobiology()
        self._refresh_powerplay()
        self._refresh_bounty_status()
        self._refresh_fine_status()
        self._refresh_squadron_station()
        self._refresh_combat()
        self._refresh_squadron()
        self._refresh_intel()
        self._refresh_materials_inventory()
        self._refresh_engineering()
        self._refresh_fleet_carrier()
        self._refresh_mining()
        self._refresh_market()
        self.player_faction_panel.update_reference_state(self.state)

    def _animate_overview_update(self, html: str):
        self.overview_panel.animate_overview_update(html)

    def _refresh_materials_inventory(self):
        self.materials_panel.refresh(self.state, self.item_catalog)

    def _refresh_engineering(self):
        self.engineering_panel.refresh(self.state)

    def _refresh_fleet_carrier(self):
        self.fleet_carrier_panel.refresh(self.state)

    def _refresh_mining(self):
        radius = int(getattr(self.cfg, "market_search_radius_ly", 100) or 100)
        self.mining_panel.refresh(self.state, radius)

    def _refresh_market(self):
        radius = int(getattr(self.cfg, "market_search_radius_ly", 100) or 100)
        self.market_panel.refresh(self.state, radius)
        self.trade_route_panel.refresh(self.state)

    def _refresh_player_faction(self):
        self.player_faction_panel.refresh(self.state)

    def _on_mining_sell_search_requested(self, commodity_name: str):
        self.sidebar.setCurrentRow(self._market_tab_row)
        self.market_panel.search_for(commodity_name)

    def _on_squadron_buy_search_requested(self, commodity_name: str):
        self.sidebar.setCurrentRow(self._market_tab_row)
        self.market_panel.search_for(commodity_name, mode="buy")

    def _refresh_intel(self):
        """The two Intel queries take ~2.5s each on a real database, so they
        load on a background thread when the system changes, or at most
        every 5 minutes; the panel renders the last result (measured
        2026-10-02: they ran on the UI thread every 30s while in game)."""
        now = time.monotonic()
        system_address = getattr(self.state, "system_address", None)
        due = (system_address != self._intel_data_system
               or now - self._odyssey_candidates_cache_time >= 300.0)
        if due and not (self._intel_thread and self._intel_thread.isRunning()):
            self._intel_data_system = system_address
            self._odyssey_candidates_cache_time = now
            records = getattr(self.farming_locations, "_records", []) or []
            names = [str(r.get("system")) for r in records if isinstance(r, dict) and r.get("system")]
            self._intel_worker = _IntelDataWorker(self.repo.db.db_path, names)
            if self._intel_thread is not None:
                self._intel_thread.wait()
            self._intel_thread = QThread()
            self._intel_worker.moveToThread(self._intel_thread)
            self._intel_thread.started.connect(self._intel_worker.run)
            self._intel_worker.finished.connect(self._on_intel_data)
            self._intel_worker.finished.connect(self._intel_thread.quit, Qt.ConnectionType.DirectConnection)
            self._intel_thread.start()
        self.intel_panel.refresh(
            self.state, self.farming_locations, self._odyssey_candidates_cache
        )

    def _on_intel_data(self, candidates, live_rows, coords) -> None:
        self._odyssey_candidates_cache = candidates
        self.intel_panel.set_nearby_farming_data(coords, live_rows)
        self.intel_panel.refresh(self.state, self.farming_locations, candidates)

    def _refresh_combat(self):
        self.combat_panel.refresh(self.state)

    def _refresh_squadron(self):
        self.colonisation_panel.refresh(self.state)

    def _start_if_candidates_load(self, key) -> None:
        if self._if_thread and self._if_thread.isRunning():
            return  # the key is re-checked on the next refresh after it lands
        self._if_worker = _FacilitatorCandidatesWorker(self.repo.db.db_path, key)
        if self._if_thread is not None:
            self._if_thread.wait()
        self._if_thread = QThread()
        self._if_worker.moveToThread(self._if_thread)
        self._if_thread.started.connect(self._if_worker.run)
        self._if_worker.finished.connect(self._on_facilitator_candidates)
        self._if_worker.finished.connect(self._if_thread.quit, Qt.ConnectionType.DirectConnection)
        self._if_thread.start()

    def _on_facilitator_candidates(self, key, candidates) -> None:
        self._if_candidates = candidates
        self._if_candidates_key = key
        self._schedule_hud_refresh()

    def _refresh_bounty_status(self):
        """
        If a bounty is currently outstanding (CommitCrime with no matching
        PayBounties yet), find the closest station we've personally
        confirmed offers Interstellar Factors, excluding any station owned
        by an issuing faction — that station can't clear the bounty.

        A bounty 7+ days old goes DORMANT (see bounty_scanner.py) and is
        only payable at a station the issuing faction controls, never at
        Interstellar Factors — so a dormant bounty must never produce an
        IF suggestion (confirmed live: the game's own IF menu shows
        nothing for one, so recommending a station for it is just wrong).
        """
        active = getattr(self.state, "active_bounties", None) or {}
        if not active:
            self.state.closest_interstellar_factors = None
            return
        last_commit = getattr(self.state, "bounty_last_commit", None) or {}
        payable = {
            faction: amount for faction, amount in active.items()
            if (fmt.bounty_age_days(last_commit.get(faction) or "") or 0) < 7
        }
        if not payable:
            self.state.closest_interstellar_factors = None
            return
        x, y, z = self.state.system_x, self.state.system_y, self.state.system_z
        if not all(isinstance(v, (int, float)) for v in (x, y, z)):
            return
        payable_key = frozenset(payable.keys())
        if self._if_candidates_key != payable_key:
            # The candidates query took 2.7s on the UI thread at startup
            # (stall detector, 2026-10-02) -- load it in the background; the
            # distance pick below runs once it arrives.
            self._start_if_candidates_load(payable_key)
            return
        try:
            self.state.closest_interstellar_factors = self.repo.closest_facilitator_from_candidates(
                self._if_candidates, x, y, z, exclude_factions=list(payable.keys())
            )
        except Exception:
            log.exception("Failed to find closest Interstellar Factors station")

    def _refresh_fine_status(self):
        """
        Fines are the opposite of bounties: paid at ANY station the issuing
        faction controls, no danger, no need to avoid it (confirmed against
        the Elite Dangerous wiki -- unlike a bounty, there's no "turn
        yourself in" risk or Interstellar Factors markup). So this looks
        for the closest station controlled BY each fine-issuing faction,
        not one excluding it.
        """
        active = getattr(self.state, "active_fines", None) or {}
        if not active:
            self.state.closest_fine_stations = {}
            return
        x, y, z = self.state.system_x, self.state.system_y, self.state.system_z
        if not all(isinstance(v, (int, float)) for v in (x, y, z)):
            return
        # ~126ms per faction; only changes with the system or the fines.
        key = (getattr(self.state, "system_address", None), frozenset(active))
        if key == getattr(self, "_fine_stations_key", None):
            return
        self._fine_stations_key = key
        stations = {}
        for faction in active:
            try:
                stations[faction] = self.repo.find_closest_station_for_faction(x, y, z, faction)
            except Exception:
                log.exception("Failed to find closest station for fine-issuing faction %s", faction)
        self.state.closest_fine_stations = stations

    def _on_market_flush_tick(self) -> None:
        """
        Pops the buffered EDDN data (cheap, main-thread dict ops) and hands
        it to a background worker for the actual writes — see
        _EddnFlushWorker for why this moved off the main thread. The WAL
        checkpoint is a separate, much longer-cadence timer — see
        _on_wal_checkpoint_tick / _WalCheckpointWorker.

        Also skips a tick while the WAL checkpoint worker is running --
        confirmed live: this flush's own executemany() write and a
        concurrent net.wal_checkpoint(TRUNCATE) landing at the same
        moment (the two timers are on independent, uncoordinated
        schedules -- 45s vs 5min -- so they periodically coincide) both
        exceeded the 30s busy_timeout, one throwing "database is locked"
        outright. The two timer callbacks are both main-thread QTimer
        slots (never run concurrently with each other), so checking the
        other worker's QThread.isRunning() here is race-free.
        """
        if self._flush_thread and self._flush_thread.isRunning():
            return  # previous flush still running — next tick will catch up
        if self._wal_checkpoint_thread and self._wal_checkpoint_thread.isRunning():
            return  # checkpoint in progress — avoid colliding on the same file
        buffers = self.eddn_market_cache.pop_buffers()
        if not any(buffers):
            return

        self._flush_worker = _EddnFlushWorker(self.repo.db.db_path, *buffers)
        if self._flush_thread is not None:
            self._flush_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._flush_thread = QThread()
        self._flush_worker.moveToThread(self._flush_thread)
        self._flush_thread.started.connect(self._flush_worker.run)
        self._flush_worker.finished.connect(self._on_eddn_flush_finished)
        self._flush_worker.finished.connect(self._flush_thread.quit, Qt.ConnectionType.DirectConnection)
        self._flush_thread.start()

    def _on_eddn_flush_finished(self) -> None:
        # This flush may have written new codex_species_sightings rows
        # (other commanders') for the current system -- force
        # _compute_action_state()'s cache to refetch on its next call
        # rather than staying stale until some unrelated event happens to
        # trigger a refresh.
        self._codex_sightings_cache_system = None

        # It may also have overwritten the current system's faction_snapshots
        # row with a fresher (later data_timestamp) reading from another
        # commander's journal -- save_faction_snapshot()'s own freshness
        # guard already only accepts it if it's genuinely later in game
        # time, so there's no separate staleness check needed here. Without
        # this push it sat correct-but-unseen in the DB until the ~20-min
        # timer, tab switch, or next arrival -- confirmed live 2026-09-24
        # (Ekono: EDDN landed a fresher influence 24 minutes after arrival,
        # card never repainted). Same zero-network-cost re-read as the
        # journal-arrival path.
        system_address = getattr(self.state, "system_address", None)
        if isinstance(system_address, int):
            try:
                self.player_faction_panel.refresh_single_system(system_address)
            except Exception:
                log.exception("Failed to refresh current system after EDDN flush")
            try:
                self.player_faction_panel.notify_faction_snapshot_saved(system_address)
            except Exception:
                log.exception("Failed to notify Faction Expansion tracker after EDDN flush")
        self._notify_bgs_activity()

    def _notify_bgs_activity(self) -> None:
        # Hint first: it links tasks to the system just arrived in, so the
        # BGS Tasks window's refresh below already sees the link.
        self._refresh_bgs_task_hint()
        self._refresh_new_system_alert()
        self._refresh_expansion_watch()
        try:
            self.player_faction_panel.notify_bgs_activity()
        except Exception:
            log.exception("Failed to refresh BGS Tasks window")

    def _refresh_bgs_task_hint(self) -> None:
        """Overview HUD line for the squadron BGS task(s) in the current
        system -- see docs/superpowers/specs/2026-09-26-bgs-tasks-tracker-design.md."""
        system_address = getattr(self.state, "system_address", None)
        system_name = getattr(self.state, "system", None)
        text = ""
        if isinstance(system_address, int):
            try:
                if isinstance(system_name, str) and system_name:
                    self.repo.resolve_bgs_tasks_for_system(system_address, system_name)
                since = getattr(self.player_faction_panel, "_latest_known_tick", None) or "1970-01-01T00:00:00Z"
                views = build_task_views(
                    self.repo, since, bgs_limits(self.cfg), system_address=system_address,
                    pledged=(getattr(self.state, "pp_power", None) or "").strip(),
                    pp_activities=getattr(self, "pp_activities", None),
                    edsm_powerplay=getattr(self, "edsm_powerplay", None),
                    eddn_powerplay=getattr(self, "eddn_powerplay", None),
                    cargo=cargo_by_name(getattr(self.state, "cargo_inventory", None)),
                    last_collect=getattr(self.state, "pp_last_collect", None),
                    collect_system=getattr(self.state, "pp_collect_system", None),
                    collect_batch=getattr(self.state, "pp_collect_batch", None),
                    deliveries=getattr(self.state, "pp_deliveries", None),
                )
                text = hud_line(views)
            except Exception:
                log.exception("Failed to build BGS task hint")
        self.overview_panel.set_bgs_task_hint(text)

    def _refresh_new_system_alert(self, force: bool = False) -> None:
        """Overview line when the squadron faction appeared in a new system
        in the last 3 days (Expansion Forecast spec, section 4)."""
        # Check if we've cached this recently and should skip re-computing
        if not force:
            last_at = getattr(self, "_new_system_alert_at", None)
            last_text = getattr(self, "_new_system_alert_text", None)
            interval = getattr(self, "_NEW_SYSTEM_ALERT_INTERVAL_S", 600)
            if last_at is not None and time.monotonic() - last_at < interval:
                # Still within throttle window; re-send cached text without re-querying
                if last_text is not None:
                    self.overview_panel.set_new_system_alert(last_text)
                return

        running = getattr(self, "_new_system_alert_thread", None)
        if running is not None and running.isRunning():
            # a forced check asked for newer data than the running one read
            self._new_system_alert_rerun = force or getattr(self, "_new_system_alert_rerun", False)
            return
        self._start_new_system_alert_worker()

    def _start_new_system_alert_worker(self) -> None:
        self._new_system_alert_worker = _NewSystemAlertWorker(
            self.repo.db.db_path, getattr(self.player_faction_panel, "_faction_name", None))
        if getattr(self, "_new_system_alert_thread", None) is not None:
            self._new_system_alert_thread.wait()  # old-thread teardown race -- see main_window.py's _start_spansh_enrich docstring
        self._new_system_alert_thread = QThread()
        self._new_system_alert_worker.moveToThread(self._new_system_alert_thread)
        self._new_system_alert_thread.started.connect(self._new_system_alert_worker.run)
        self._new_system_alert_worker.finished.connect(self._on_new_system_alert_finished)
        self._new_system_alert_worker.finished.connect(self._new_system_alert_thread.quit, Qt.ConnectionType.DirectConnection)
        self._new_system_alert_thread.start()

    def _on_new_system_alert_finished(self, text: str) -> None:
        # Cache for throttling
        self._new_system_alert_at = time.monotonic()
        self._new_system_alert_text = text
        self.overview_panel.set_new_system_alert(text)
        if getattr(self, "_new_system_alert_rerun", False):
            self._new_system_alert_rerun = False
            self._refresh_new_system_alert(force=True)

    def _refresh_expansion_watch(self) -> None:
        """Point the EDDN listener at the Expansion Forecast's candidate systems, so
        their faction lists are recorded live (re-read with the new-system check)."""
        try:
            names = self.repo.get_experiment_systems()
            self._experiment_addresses = set(self.repo.get_system_addresses_for_names(names).values()) if names else set()
        except Exception:
            log.exception("Failed to read BGS test systems")
        worker = getattr(self, "_eddn_worker", None)
        if worker is None:
            return
        try:
            worker.set_watched_systems(self.repo.get_expansion_candidate_addresses())
            worker.set_experiment_systems(getattr(self, "_experiment_addresses", set()))
        except Exception:
            log.exception("Failed to update the EDDN expansion-candidate watch")

    def _record_own_test_system_visit(self, evt: dict) -> None:
        """Our own jump/dock in a BGS test system, with the event's own timestamp:
        our EDDN uploads carry the same one, so the Experiment Log can subtract
        them from the EDDN visits and count only other commanders."""
        addr = evt.get("SystemAddress")
        if addr in getattr(self, "_experiment_addresses", set()) and isinstance(evt.get("timestamp"), str):
            try:
                self.repo.record_bgs_visit(addr, evt["timestamp"], evt.get("event") or "", "journal")
            except Exception:
                log.exception("Failed to record own BGS test-system visit")

    def _on_wal_checkpoint_tick(self) -> None:
        """See _WalCheckpointWorker for why this is split off the 45s
        market-flush cadence onto its own, much longer timer.

        Also skips a tick while the EDDN flush worker is running -- see
        _on_market_flush_tick's matching check for why (confirmed live
        collision between these two independently-scheduled timers)."""
        if self._wal_checkpoint_thread and self._wal_checkpoint_thread.isRunning():
            return  # previous checkpoint still running — next tick will catch up
        if self._flush_thread and self._flush_thread.isRunning():
            return  # EDDN flush in progress — avoid colliding on the same file
        if self._market_save_thread and self._market_save_thread.isRunning():
            return
        if self._spansh_save_thread and self._spansh_save_thread.isRunning():
            return
        self._wal_checkpoint_worker = _WalCheckpointWorker(self.repo.db.db_path)
        if self._wal_checkpoint_thread is not None:
            self._wal_checkpoint_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._wal_checkpoint_thread = QThread()
        self._wal_checkpoint_worker.moveToThread(self._wal_checkpoint_thread)
        self._wal_checkpoint_thread.started.connect(self._wal_checkpoint_worker.run)
        self._wal_checkpoint_worker.finished.connect(self._wal_checkpoint_thread.quit, Qt.ConnectionType.DirectConnection)
        self._wal_checkpoint_thread.start()

    def _on_coords_backfill_tick(self) -> None:
        if self._coords_backfill_thread and self._coords_backfill_thread.isRunning():
            return
        try:
            overview = self.repo.get_player_faction_overview()
            faction_name = overview["faction_name"] if overview else None
        except Exception:
            log.exception("Failed to load squadron faction name for coords backfill")
            return
        if not faction_name:
            return

        self._coords_backfill_worker = _CoordsBackfillWorker(self.repo.db.db_path, faction_name)
        if self._coords_backfill_thread is not None:
            self._coords_backfill_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._coords_backfill_thread = QThread()
        self._coords_backfill_worker.moveToThread(self._coords_backfill_thread)
        self._coords_backfill_thread.started.connect(self._coords_backfill_worker.run)
        self._coords_backfill_worker.finished.connect(self._on_coords_backfill_finished)
        self._coords_backfill_worker.finished.connect(self._coords_backfill_thread.quit, Qt.ConnectionType.DirectConnection)
        self._coords_backfill_thread.start()

    def _on_coords_backfill_finished(self, backfilled: int) -> None:
        if backfilled:
            log.info("Coords backfill sweep: filled in %d missing system(s)", backfilled)

    def _on_eddn_feed_source(self, src: str) -> None:
        # a bound method, not a lambda: queued onto the UI thread
        self._eddn_off = src in ("off", "hub_silent")
        self._service_health_labels["EDDN"].setText(
            {"hub": "● EDDN via EDDataHub", "off": "● EDDN off", "hub_silent": "● EDDN (EDDataHub silent)"}.get(src, "● EDDN"))
        if self._eddn_off:
            self._service_health_labels["EDDN"].setStyleSheet("color: #555555; font-size: 10px;")
            self._service_health_labels["EDDN"].setToolTip(
                "No EDDN data: EDDataHub's relay is silent"
                if src == "hub_silent" else
                "Not listening: no EDDataHub relay set (eddn_relay_url)")
        else:
            self._on_service_health_tick()

    def _on_service_health_tick(self) -> None:
        for name, lbl in self._service_health_labels.items():
            if name == "BGS Tick" and getattr(self, "_hub_active", False):
                continue    # greyed while EDDataHub supplies the ticks (_set_hub_status)
            if name == "EDDN" and getattr(self, "_eddn_off", False):
                continue    # greyed: not listening (_on_eddn_feed_source)
            if service_health.status(name) == "issue":
                lbl.setStyleSheet("color: #FF6B6B; font-size: 10px;")  # red -- matches this app's existing "problem" color convention
                lbl.setToolTip(service_health.detail(name))
            else:
                lbl.setStyleSheet("color: #6BCB77; font-size: 10px;")
                lbl.setToolTip("")

    def _start_server_status_check(self) -> None:
        if self._server_status_thread and self._server_status_thread.isRunning():
            return
        self._server_status_worker = _ServerStatusWorker()
        if self._server_status_thread is not None:
            self._server_status_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._server_status_thread = QThread()
        self._server_status_worker.moveToThread(self._server_status_thread)
        self._server_status_thread.started.connect(self._server_status_worker.run)
        self._server_status_worker.finished.connect(self._on_server_status_checked)
        self._server_status_worker.finished.connect(self._server_status_thread.quit, Qt.ConnectionType.DirectConnection)
        self._server_status_thread.start()

    def _on_server_status_checked(self, status: str | None, message: str | None) -> None:
        if status is None:
            # Check failed (network error, etc.) -- grey, not red: this
            # means "couldn't reach Frontier's status endpoint," not
            # "Frontier's servers are confirmed down," a real distinction
            # worth not blurring into a false alarm.
            self._server_status_label.setStyleSheet("color: #888888; font-size: 10px;")
            self._server_status_label.setToolTip("Couldn't reach the status endpoint.")
            return
        ok = status.strip().lower() == "good"
        color = "#6BCB77" if ok else "#FF6B6B"
        self._server_status_label.setStyleSheet(f"color: {color}; font-size: 10px;")
        self._server_status_label.setToolTip(f"{status}{': ' + message if message else ''}")

    def _start_galnet_refresh(self) -> None:
        if self._galnet_thread and self._galnet_thread.isRunning():
            return
        self._galnet_worker = _GalnetNewsWorker()
        if self._galnet_thread is not None:
            self._galnet_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._galnet_thread = QThread()
        self._galnet_worker.moveToThread(self._galnet_thread)
        self._galnet_thread.started.connect(self._galnet_worker.run)
        self._galnet_worker.finished.connect(self._on_galnet_refreshed)
        self._galnet_worker.finished.connect(self._galnet_thread.quit, Qt.ConnectionType.DirectConnection)
        self._galnet_thread.start()

    def _on_galnet_refreshed(self, headlines: list[tuple[str, str | None]]) -> None:
        headlines = self._app_notices + [h for h in headlines if h not in self._app_notices]
        if not headlines:
            return
        self._galnet_headlines = headlines
        self._galnet_headline_index = 0
        self._show_galnet_headline()

    def _rotate_galnet_headline(self) -> None:
        if len(self._galnet_headlines) <= 1:
            return
        self._galnet_headline_index = (self._galnet_headline_index + 1) % len(self._galnet_headlines)
        self._show_galnet_headline()

    def _show_galnet_headline(self) -> None:
        title, url = self._galnet_headlines[self._galnet_headline_index]
        title = html.escape(title or "")
        if url and url.startswith("https://"):   # only web links; the label opens them in the browser
            self._galnet_label.setText(
                f'📰 <a href="{html.escape(url)}" style="color:#FFB347; text-decoration:none;">{title}</a>')
        else:
            self._galnet_label.setText(f"📰 {title}")
        self._galnet_label.setToolTip(title)

    def _on_bgs_tick_check_tick(self) -> None:
        if self._bgs_tick_thread and self._bgs_tick_thread.isRunning():
            return  # previous check still running -- next timer firing will catch up
        self._bgs_tick_worker = _BgsTickCheckWorker(self.repo.db.db_path,
                                                    str(getattr(self.cfg, "eddatahub_url", "") or ""))
        if self._bgs_tick_thread is not None:
            self._bgs_tick_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._bgs_tick_thread = QThread()
        self._bgs_tick_worker.moveToThread(self._bgs_tick_thread)
        self._bgs_tick_thread.started.connect(self._bgs_tick_worker.run)
        self._bgs_tick_worker.finished.connect(lambda _t, w=self._bgs_tick_worker: self._set_hub_status(w.hub_ok))
        self._bgs_tick_worker.finished.connect(self._on_bgs_tick_check_finished)
        self._bgs_tick_worker.finished.connect(self._bgs_tick_thread.quit, Qt.ConnectionType.DirectConnection)
        self._bgs_tick_thread.start()

    def _set_hub_status(self, ok: bool) -> None:
        """Status bar: EDDataHub green while it supplies the ticks, and the app's own
        "BGS Tick" detection greyed out then; grey hub and live own detection when not."""
        self._hub_active = ok
        if ok:
            self._hub_label.setStyleSheet("color: #6BCB77; font-size: 10px;")
            self._hub_label.setToolTip("EDDataHub connected: BGS ticks come from it")
            lbl = self._service_health_labels.get("BGS Tick")
            if lbl is not None:
                lbl.setStyleSheet("color: #555555; font-size: 10px;")
                lbl.setToolTip("Own tick detection standing by: EDDataHub supplies the ticks")
        else:
            self._hub_label.setStyleSheet("color: #888888; font-size: 10px;")
            self._hub_label.setToolTip("EDDataHub not reachable: BGS ticks from the app's own EDDN detection")
            self._on_service_health_tick()

    def _on_bgs_tick_check_finished(self, tick_iso) -> None:
        if tick_iso and getattr(self, "_eddn_worker", None) is not None:
            self._eddn_worker.tick_detector.set_last_tick(tick_iso)
        self.player_faction_panel.set_latest_known_tick(tick_iso)
        self.player_faction_panel.maybe_refresh_for_tick(tick_iso)

    def _on_eddn_tick_detected(self, tick_iso: str) -> None:
        """Our own EDDN tick detector fired: store it like a tick.edcd.io tick --
        unless EDDataHub is supplying the ticks (then it's only logged)."""
        if getattr(self, "_hub_active", False):
            log.info("Own EDDN tick detection fired at %s; ignored, EDDataHub supplies the ticks", tick_iso)
            return
        log.info("BGS tick detected from EDDN at %s", tick_iso)
        try:
            self.repo.record_bgs_tick(tick_iso, source="eddn")
        except Exception:
            log.exception("Failed to record EDDN-detected tick")
        self._on_bgs_tick_check_finished(tick_iso)

    def _maybe_refresh_colonisation_candidates(self) -> None:
        system_name = getattr(self.state, "system", None)
        if not system_name or system_name == self._colonisation_candidates_system:
            return
        if self._colonisation_candidates_thread and self._colonisation_candidates_thread.isRunning():
            return  # a fetch is already in flight -- next real system change will retry
        self._colonisation_candidates_worker = _ColonisationCandidatesWorker(
            system_name, self._get_completed_colony_names()
        )
        if self._colonisation_candidates_thread is not None:
            self._colonisation_candidates_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._colonisation_candidates_thread = QThread()
        self._colonisation_candidates_worker.moveToThread(self._colonisation_candidates_thread)
        self._colonisation_candidates_thread.started.connect(self._colonisation_candidates_worker.run)
        self._colonisation_candidates_worker.finished.connect(self._on_colonisation_candidates_finished)
        self._colonisation_candidates_worker.finished.connect(self._colonisation_candidates_thread.quit, Qt.ConnectionType.DirectConnection)
        self._colonisation_candidates_thread.start()

    def _on_sidebar_row_changed(self, row: int) -> None:
        stack_index = self._sidebar_row_to_stack_index.get(row)
        if stack_index is not None:
            self.stack.setCurrentIndex(stack_index)

    def _get_completed_colony_names(self) -> list[str]:
        depots = self.repo.get_colonisation_depots()
        names = {d["system_name"] for d in depots if d.get("complete")}
        return sorted(names)

    def _on_colonisation_candidates_finished(self, system_name: str, result: dict) -> None:
        self._colonisation_candidates_system = system_name
        self.colonisation_panel.set_colonisation_candidates(system_name, result)

    def _on_check_colonisation_eligibility_clicked(self, system_name: str) -> None:
        if not system_name.strip():
            return
        if self._colonisation_check_thread and self._colonisation_check_thread.isRunning():
            return  # a check is already in flight -- ignore rapid double-clicks
        self._colonisation_check_worker = _ColonisationEligibilityCheckWorker(
            system_name.strip(), self._get_completed_colony_names()
        )
        if self._colonisation_check_thread is not None:
            self._colonisation_check_thread.wait()  # old-thread teardown race -- see _start_spansh_enrich's docstring
        self._colonisation_check_thread = QThread()
        self._colonisation_check_worker.moveToThread(self._colonisation_check_thread)
        self._colonisation_check_thread.started.connect(self._colonisation_check_worker.run)
        self._colonisation_check_worker.finished.connect(self.colonisation_panel.set_eligibility_check_result)
        self._colonisation_check_worker.finished.connect(self._colonisation_check_thread.quit, Qt.ConnectionType.DirectConnection)
        self._colonisation_check_thread.start()

    def _refresh_squadron_station(self):
        """
        Closest known station to redeem bonds at — combat bonds/bounty
        vouchers only credit a faction's BGS influence when redeemed at a
        station it actually controls: the faction fought for in this
        session's conflict zones (the Combat tab's CZ card is the only reader).
        Looked up once per system/faction change (~126ms per faction),
        not on every HUD refresh.
        """
        factions = sorted(f for f, t in (getattr(self.state, "cz_kills", None) or {}).items() if any(t.values()))
        if not factions:
            self.state.closest_squadron_station = None
            return
        x, y, z = self.state.system_x, self.state.system_y, self.state.system_z
        if not all(isinstance(v, (int, float)) for v in (x, y, z)):
            return
        key = (getattr(self.state, "system_address", None), tuple(factions))
        if key == getattr(self, "_squadron_station_key", None):
            return
        self._squadron_station_key = key
        found = []
        for faction in factions:
            try:
                s = self.repo.find_closest_station_for_faction(x, y, z, faction, bonds=True)
            except Exception:
                log.exception("Failed to find closest station for %s", faction)
                continue
            if s:
                found.append(s)
        self.state.closest_squadron_station = min(found, key=lambda s: s["distance_ly"]) if found else None

    def _refresh_powerplay(self):
        self.powerplay_panel.refresh(self.state, self.pp_activities)

    def _codex_sightings(self) -> dict:
        system_address = getattr(self.state, "system_address", None)
        if not isinstance(system_address, int):
            return {}
        if self._codex_sightings_cache_system != system_address:
            self._codex_sightings_cache = self.repo.get_codex_species_sightings_for_system(system_address)
            self._codex_sightings_cache_system = system_address
        return self._codex_sightings_cache

    def _exo_predictions(self) -> dict:
        try:
            return predict_system(self.state, self.exo_rules, self.exo_values, self._codex_sightings())
        except Exception:
            log.exception("Exobiology prediction failed")
            return {}

    def _refresh_exobiology(self):
        self.exobiology_panel.refresh(
            self.state, self.cfg, self.exo_values, canonn_poi=self._canonn_poi,
            exo_predictions=self._exo_predictions(),
        )

    def _open_planet_detail(self, body_name: str):
        rec = self.state.bodies.get(body_name)
        if not isinstance(rec, dict):
            return
        from edc.ui.planet_detail_dialog import PlanetDetailDialog
        dlg = PlanetDetailDialog(body_name, rec, self.state, self)
        dlg.exec()

    def _open_odyssey_storage_detail(self, category: str):
        from edc.ui.odyssey_storage_dialog import OdysseyStorageDialog
        dlg = OdysseyStorageDialog(category, self.state, self.odyssey_engineering, self)
        dlg.exec()

    def _refresh_exploration(self):
        spansh_rings = self._spansh_rings_by_system.get(
            getattr(self.state, "system_address", None)
        ) or []
        # Diagnostic timing -- rebuilding a QFrame card per body runs on the
        # UI thread, and a system with a large Spansh-backfilled body count
        # is a plausible source of a felt "short freeze" on arrival/enrichment.
        # Temporary: remove once the freeze reported 2026-08-27 is diagnosed.
        _t0 = time.perf_counter()
        self.exploration_panel.refresh(
            self.state, self.cfg, self.planet_values, spansh_rings=spansh_rings, edastro_poi=self.edastro_poi,
            exo_predictions=self._exo_predictions(),
        )
        _elapsed_ms = (time.perf_counter() - _t0) * 1000
        if _elapsed_ms > 100:
            log.warning(
                "_refresh_exploration took %.0fms for %d bodies",
                _elapsed_ms, len(self.state.bodies),
            )

    def _refresh_materials_shortlist(self):
        self.exploration_panel._refresh_materials_shortlist(self.state)

    def _refresh_system_card(self):
        self.overview_panel.refresh(self.state)

    def _clear_all_panels(self):
        """Re-renders all system-specific UI panels from current state --
        called on confirmed system arrival (Location/FSDJump), not on
        StartJump, so a cancelled/interrupted jump never wipes the display
        for a system never actually left."""
        try:
            self.overview_panel.refresh(self.state)
        except Exception:
            log.exception("Panel refresh failed: overview")
        try:
            self.exploration_panel.refresh(
                self.state, self.cfg, self.planet_values,
                exo_predictions=self._exo_predictions(),
            )
        except Exception:
            log.exception("Panel refresh failed: exploration")
        try:
            self.exobiology_panel.refresh(
                self.state, self.cfg, self.exo_values, canonn_poi=self._canonn_poi,
                exo_predictions=self._exo_predictions(),
            )
        except Exception:
            log.exception("Panel refresh failed: exobiology")
        try:
            self.combat_panel.refresh(self.state)
        except Exception:
            log.exception("Panel refresh failed: combat")
        try:
            self.powerplay_panel.refresh(self.state, self.pp_activities)
        except Exception:
            log.exception("Panel refresh failed: powerplay")
        try:
            self.intel_panel.refresh(
                self.state, self.farming_locations
            )
        except Exception:
            log.exception("Panel refresh failed: intel")

    def _compute_action_state(self):
        """
        Single authority for all 'Action:' decisions.
        Returns a dict with preformatted action strings or None.
        """
        out = {
            "exploration": None,
            "exobiology": [],
            "rings": None,
        }

        try:
            min_100k = int(getattr(self.cfg, "min_planet_value_100k", 5) or 5)
            if min_100k < 0:
                min_100k = 0
            min_value = min_100k * 100_000

            exo_m = int(getattr(self.cfg, "exo_high_value_m", 2) or 2)
            exo_min = exo_m * 1_000_000
        except Exception:
            return out

        hv_unmapped = 0
        tf_unmapped = 0
        bio_need_dss = 0

        genus_max = {}
        if self.exo_values:
            for rec in self.exo_values.by_species.values():
                g = rec.genus
                v = rec.base_value
                if isinstance(g, str) and isinstance(v, int):
                    genus_max[g] = max(v, genus_max.get(g, 0))

        # Species are deterministic per body — if another commander (or us,
        # via our own EDDN publish loopback) already logged a biology
        # CodexEntry here, we know the exact species and value before ever
        # personally running a DSS, unlike the generic genus-range guess
        # below that's all we have for a body nobody's reported yet.
        system_address = getattr(self.state, "system_address", None)
        codex_sightings = self._codex_sightings()
        confirmed_species: list[tuple[str, Optional[int]]] = []
        confirmed_bodies = 0

        for _body, rec in (self.state.bodies or {}).items():
            if not isinstance(rec, dict):
                continue

            est = rec.get("EstimatedValue")
            # DSSMapped can be stale/missing for bodies whose original
            # SAAScanComplete event lived in a journal file that no longer
            # exists on disk -- WasMapped is re-stamped on every later Scan
            # of an already-mapped body, so it's the more durable signal
            # (mirrors the identical fix in exploration_panel.py).
            dss_mapped = bool(rec.get("DSSMapped", False)) or bool(rec.get("WasMapped", False)) or bool(rec.get("BioGenuses"))
            tf = bool(rec.get("Terraformable", False))

            bio = rec.get("BioSignals", 0) or 0
            gen = rec.get("BioGenuses", []) or []

            if tf and not dss_mapped:
                tf_unmapped += 1

            if isinstance(est, int) and est >= min_value and not dss_mapped:
                hv_unmapped += 1

            if isinstance(bio, int) and bio > 0 and not gen:
                sightings = codex_sightings.get(rec.get("BodyID"))
                if sightings:
                    confirmed_bodies += 1
                    for sighting in sightings:
                        species_name = sighting["species_name"]
                        value = self.exo_values.get_value(species_name) if self.exo_values else None
                        confirmed_species.append((species_name, value))
                else:
                    bio_need_dss += 1

        if hv_unmapped > 0 or tf_unmapped > 0:
            out["exploration"] = (
                f"🌍 Action: {hv_unmapped} bodies worth mapping (FSS) | {tf_unmapped} TF unmapped"
            )

        if confirmed_species:
            parts = [
                f"{name} (~{value / 1_000_000:.1f}M)" if isinstance(value, int) else name
                for name, value in confirmed_species[:3]
            ]
            more = len(confirmed_species) - 3
            suffix = f" +{more} more" if more > 0 else ""
            out["exobiology"].append(
                f"🔬 Action: {confirmed_bodies} bod{'y' if confirmed_bodies == 1 else 'ies'} "
                f"EDDN-confirmed before DSS — {', '.join(parts)}{suffix} — worth landing to scan"
            )

        # Rings with no hotspot data anywhere — checked against Spansh
        # (community/EDDN) once per system via _maybe_start_ring_hotspot_check(),
        # but Spansh's snapshot goes stale the moment you personally DSS a
        # ring yourself: EDDN->Spansh ingestion lags (observed: even minutes
        # after a real scan, Spansh still showed it as ungathered), so a
        # ring this commander has already scanned this session must also be
        # excluded here even if Spansh hasn't caught up yet.
        spansh_rings = self._spansh_rings_by_system.get(system_address) or []
        personally_scanned = {
            name for name, rec in (self.state.rings or {}).items()
            if isinstance(rec, dict) and rec.get("system_address") == system_address and rec.get("scanned")
        }
        ring_gaps = [
            r for r in spansh_rings
            if not r.get("signals") and r.get("ring_name") not in personally_scanned
        ]
        if ring_gaps:
            out["rings"] = (
                f"💍 Action: {len(ring_gaps)} ring{'s' if len(ring_gaps) != 1 else ''} here "
                f"missing hotspot data anywhere (Spansh/EDDN) — DSS it to be first to report"
            )

        dss_hv = 0
        for _body, rec in (self.state.bodies or {}).items():
            gen = rec.get("BioGenuses", []) or []
            for g in gen:
                if genus_max.get(g, 0) >= exo_min:
                    dss_hv += 1
                    break

        # One combined line for "genus not yet known" vs "genus known and
        # high-value" — these used to be two separate bullet lines with
        # near-identical wording (only "DSS confirmed" distinguishing
        # them), which read as duplicate/overlapping notifications even
        # though they describe disjoint sets of bodies (unscanned vs
        # already-scanned).
        if bio_need_dss > 0 or dss_hv > 0:
            bits = []
            if bio_need_dss > 0:
                bits.append(f"{bio_need_dss} unidentified — DSS/map to reveal genus")
            if dss_hv > 0:
                bits.append(f"{dss_hv} DSS-confirmed high-value (≥ {exo_m}M)")
            out["exobiology"].append(f"🔬 Action: Exobiology — {' | '.join(bits)}")

        return out

    def _append(self, text: str):
        self.log_box.append(text)
        # Keep the UI log bounded (long play sessions otherwise grow unbounded).
        try:
            doc = self.log_box.document()
            max_blocks = 2000
            excess = doc.blockCount() - max_blocks
            if excess > 0:
                cur = QTextCursor(doc)
                cur.movePosition(QTextCursor.MoveOperation.Start)
                # Remove oldest blocks first
                for _ in range(excess):
                    cur.select(QTextCursor.SelectionType.BlockUnderCursor)
                    cur.removeSelectedText()
                    cur.deleteChar()  # remove the newline after the block
        except Exception:
            pass
