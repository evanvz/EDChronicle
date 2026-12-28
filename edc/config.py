# EDChronicle — Copyright © 2026 CMDR B0B R0GERS
# Licensed under the GNU General Public License v3.0 or later (GPL-3.0-or-later).
# See the LICENSE file in the project root for full terms.

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import logging
from edc.utils.files import write_text_atomic

log = logging.getLogger("edc.config")

# Settings schema version (keep in sync with _migrate_settings)
SCHEMA_VERSION = 2

def default_app_dir() -> Path:
    """
    Portable-in-repo runtime directory.
    Stores settings/logs under the project root so it moves with the folder:
    """
    start = Path(__file__).resolve().parent

    # Walk upwards until we find a "project root" marker.
    markers = ("main.py", "requirements.txt", "pyproject.toml", ".git", "ProjectStructure.txt")
    for p in (start, *start.parents):
        if any((p / m).exists() for m in markers):
            return p

    # Fallback: local to this file.
    return start

@dataclass
class AppConfig:
    journal_dir: Optional[str] = None
    min_planet_value_100k: int = 1
    exo_high_value_m: int = 2
    exo_overview_alert_m: int = 30
    tts_enabled: bool = True
    tts_rate: int = 175
    tts_volume: float = 0.9
    tts_voice_index: int = 0
    tts_engine: str = "kokoro"   # "kokoro" or "phonon"
    phonon_voice_index: int = 0
    tts_events: dict = None
    comms_enabled: bool = True
    comms_voice_index: int = 1
    comms_volume: float = 0.35
    comms_rate: int = 210
    voice_commands_enabled: bool = True
    push_to_talk_enabled: bool = False
    push_to_talk_key: str = "f9"
    always_on_top: bool = False
    eddn_contribute_enabled: bool = True
    raven_push_enabled: bool = False
    edsm_push_enabled: bool = False
    edsm_commander_name: str = ""
    # the squadron's EDDataHub service (BGS ticks), e.g. http://172.16.10.197:8080.
    # Opt-in: empty by default, so a public install never trusts whatever answers on
    # a LAN address (it would replace and silence the app's own tick detection).
    eddatahub_url: str = ""
    # EDDataHub's raw EDDN pass-through, e.g. tcp://172.16.10.197:9500 -- read EDDN
    # through the squadron's server; the app never connects to EDDN itself
    eddn_relay_url: str = ""
    market_search_radius_ly: int = 100
    last_market_prune_date: Optional[str] = None
    search_indexes_ensured: bool = False
    # BGS Tasks tracker Boost limits per tick -- squadron guidance, not
    # Frontier numbers (Frontier publishes none).
    bgs_limit_tier_score: int = 25
    bgs_limit_bounties_cr: int = 20_000_000
    bgs_limit_exploration_cr: int = 20_000_000
    # Boost targets from SINC's per-population table when the system's
    # population is known; the three limits above are the fallback.
    bgs_population_targets: bool = True
    # PowerPlay powers treated as allies (never Undermining targets, never
    # "enemy" callouts). None = default: the rest of the ZYADA coalition
    # when pledged to one of its powers (edc.core.bgs_tasks.allied_powers).
    pp_allied_powers: Optional[list] = None

    def __post_init__(self):
        if self.tts_events is None:
            self.tts_events = {
                "StartJump": True,
                "FSDJump": True,
                "Location": True,
                "LoadGame": True,
                "Scan": True,
                "ScanOrganic": True,
                "SellOrganicData": True,
                "SAASignalsFound": True,
                "USSDrop": True,
                "FSSBodySignals": True,
                "SAAScanComplete": False,
                "Disembark": True,
                "FSSAllBodiesFound": True,
                "FSSSignalDiscovered": True,
                "UnderAttack": True,
                "ShipTargeted": True,
                "Bounty": True,
                "FactionKillBond": True,
                "Interdicted": True,
                "EscapeInterdiction": True,
                "Scanned": True,
                "CodexEntry": True,
                "MissionCompleted": False,
            }

def detect_journal_dir() -> Optional[str]:
    candidate = Path.home() / "Saved Games" / "Frontier Developments" / "Elite Dangerous"
    if candidate.exists():
        return str(candidate)
    return None

class ConfigStore:
    def __init__(self, app_dir: Path):
        # app_dir == project root (portable-in-repo)
        self.app_dir = Path(app_dir)
        self.settings_dir = self.app_dir / "settings"
        self.path = self.settings_dir / "settings.json"
        # Back-compat: older layouts may have used <project_root>/settings.json
        self.legacy_path = self.app_dir / "settings.json"

    @property
    def settings_path(self) -> Path:
        return self.path

    def ensure_dirs(self) -> None:
        self.settings_dir.mkdir(parents=True, exist_ok=True)

    def _migrate_settings(self, data: dict, from_version: int) -> tuple[dict, bool]:
        """
        Returns: (migrated_data, changed)

        v1 -> v2:
        - normalize min_planet_value_100k
        - add schema_version
        """
        changed = False

        if from_version < 2:
            # Back-compat for older key variants.
            # NOTE: historical builds used a double-underscore key in some cases.
            if "min_planet_value_100k" not in data and "min_planet_value__100k" in data:
                try:
                    # Legacy stored in "millions" (or similar). Existing behavior multiplied by 10.
                    # Keep the same conversion to avoid breaking existing installs.
                    data["min_planet_value_100k"] = int(data.get("min_planet_value__100k") or 0) * 10
                except Exception:
                    data["min_planet_value_100k"] = 10
                changed = True

            if "schema_version" not in data or int(data.get("schema_version") or 1) != 2:
                data["schema_version"] = 2
                changed = True

        return data, changed

    def load(self) -> AppConfig:
        read_path = self.path
        if (not read_path.exists()) and self.legacy_path.exists():
            read_path = self.legacy_path

        if not read_path.exists():
            log.info(
                "No settings file found. Using defaults. app_dir=%s settings_dir=%s settings_path=%s",
                str(self.app_dir),
                str(self.settings_dir),
                str(self.path),
            )
            return AppConfig()
        try:
            data = json.loads(read_path.read_text(encoding="utf-8"))
            schema_version = int(data.get("schema_version", 1) or 1)
            migrated, changed = self._migrate_settings(data, schema_version)

            # If we loaded from legacy_path OR we migrated, write back to the canonical settings path.
            # This prevents "saved but not loaded" confusion between multiple settings.json locations.
            if changed or (read_path == self.legacy_path):
                try:
                    self.ensure_dirs()
                    write_text_atomic(self.path, json.dumps(migrated, indent=2), encoding="utf-8")
                    log.info("Migrated settings written to %s (loaded from %s)", str(self.path), str(read_path))
                    read_path = self.path
                    data = migrated
                except Exception:
                    log.exception("Failed to write migrated settings.json; continuing with in-memory settings only.")

            # New key: min_planet_value_100k (units of 100k credits)
            v100k = data.get("min_planet_value_100k", None)
            if isinstance(v100k, (int, float)):
                min_100k = int(v100k or 0)
            else:
                # If a weird type got stored, fall back safely.
                min_100k = 1

            if min_100k < 0:
                min_100k = 0

            log.info("Loaded settings from %s", str(read_path))
            cfg = AppConfig(
                journal_dir=data.get("journal_dir"),
                min_planet_value_100k=min_100k,
                exo_high_value_m=int(data.get("exo_high_value_m", 2) or 2),
                exo_overview_alert_m=int(data.get("exo_overview_alert_m", 30) or 30),
                tts_enabled=bool(data.get("tts_enabled", False)),
                tts_rate=int(data.get("tts_rate", 175) or 175),
                tts_volume=float(data.get("tts_volume", 0.9) or 0.9),
                tts_voice_index=int(data.get("tts_voice_index", 0) or 0),
                tts_engine="phonon" if data.get("tts_engine") == "phonon" else "kokoro",
                phonon_voice_index=int(data.get("phonon_voice_index", 0) or 0),
                comms_enabled=bool(data.get("comms_enabled", False)),
                comms_voice_index=int(data.get("comms_voice_index", 1) or 1),
                comms_volume=float(data.get("comms_volume", 0.35) or 0.35),
                comms_rate=int(data.get("comms_rate", 210) or 210),
                voice_commands_enabled=bool(data.get("voice_commands_enabled", True)),
                push_to_talk_enabled=bool(data.get("push_to_talk_enabled", False)),
                push_to_talk_key=str(data.get("push_to_talk_key", "f9") or "f9"),
                always_on_top=bool(data.get("always_on_top", False)),
                eddn_contribute_enabled=bool(data.get("eddn_contribute_enabled", True)),
                raven_push_enabled=bool(data.get("raven_push_enabled", False)),
                edsm_push_enabled=bool(data.get("edsm_push_enabled", False)),
                edsm_commander_name=str(data.get("edsm_commander_name", "") or ""),
                eddatahub_url=str(data.get("eddatahub_url", "") or ""),
                eddn_relay_url=str(data.get("eddn_relay_url", "") or ""),
                market_search_radius_ly=int(data.get("market_search_radius_ly", 100) or 100),
                last_market_prune_date=data.get("last_market_prune_date"),
                search_indexes_ensured=bool(data.get("search_indexes_ensured", False)),
                bgs_limit_tier_score=int(data.get("bgs_limit_tier_score", 25) or 25),
                bgs_limit_bounties_cr=int(data.get("bgs_limit_bounties_cr", 20_000_000) or 20_000_000),
                bgs_limit_exploration_cr=int(data.get("bgs_limit_exploration_cr", 20_000_000) or 20_000_000),
                bgs_population_targets=bool(data.get("bgs_population_targets", True)),
                pp_allied_powers=(
                    [str(p) for p in data["pp_allied_powers"]]
                    if isinstance(data.get("pp_allied_powers"), list) else None
                ),
            )
            if isinstance(data.get("tts_events"), dict):
                cfg.tts_events.update(data["tts_events"])
            return cfg

        except Exception:
            log.exception("Failed to load settings.json, using defaults.")
            return AppConfig()

    def save(self, cfg: AppConfig) -> None:
        try:
            self.ensure_dirs()
            write_text_atomic(self.path,
                json.dumps(
                    {
                        "schema_version": SCHEMA_VERSION,
                        "journal_dir": cfg.journal_dir,
                        "min_planet_value_100k": int(getattr(cfg, "min_planet_value_100k", 1) or 1),
                        "exo_high_value_m": int(getattr(cfg, "exo_high_value_m", 2) or 2),
                        "exo_overview_alert_m": int(getattr(cfg, "exo_overview_alert_m", 30) or 30),
                        "tts_enabled": bool(getattr(cfg, "tts_enabled", False)),
                        "tts_rate": int(getattr(cfg, "tts_rate", 175) or 175),
                        "tts_volume": float(getattr(cfg, "tts_volume", 0.9) or 0.9),
                        "tts_voice_index": int(getattr(cfg, "tts_voice_index", 0) or 0),
                        "tts_engine": getattr(cfg, "tts_engine", "kokoro") or "kokoro",
                        "phonon_voice_index": int(getattr(cfg, "phonon_voice_index", 0) or 0),
                        "tts_events": getattr(cfg, "tts_events", {}),
                        "comms_enabled": bool(getattr(cfg, "comms_enabled", False)),
                        "comms_voice_index": int(getattr(cfg, "comms_voice_index", 1) or 1),
                        "comms_volume": float(getattr(cfg, "comms_volume", 0.35) or 0.35),
                        "comms_rate": int(getattr(cfg, "comms_rate", 210) or 210),
                        "voice_commands_enabled": bool(getattr(cfg, "voice_commands_enabled", True)),
                        "push_to_talk_enabled": bool(getattr(cfg, "push_to_talk_enabled", False)),
                        "push_to_talk_key": str(getattr(cfg, "push_to_talk_key", "f9") or "f9"),
                        "always_on_top": bool(getattr(cfg, "always_on_top", False)),
                        "eddn_contribute_enabled": bool(getattr(cfg, "eddn_contribute_enabled", True)),
                        "raven_push_enabled": bool(getattr(cfg, "raven_push_enabled", False)),
                        "edsm_push_enabled": bool(getattr(cfg, "edsm_push_enabled", False)),
                        "edsm_commander_name": str(getattr(cfg, "edsm_commander_name", "") or ""),
                        "eddatahub_url": str(getattr(cfg, "eddatahub_url", "") or ""),
                        "eddn_relay_url": str(getattr(cfg, "eddn_relay_url", "") or ""),
                        "market_search_radius_ly": int(getattr(cfg, "market_search_radius_ly", 100) or 100),
                        "last_market_prune_date": getattr(cfg, "last_market_prune_date", None),
                        "search_indexes_ensured": bool(getattr(cfg, "search_indexes_ensured", False)),
                        "bgs_limit_tier_score": int(getattr(cfg, "bgs_limit_tier_score", 25) or 25),
                        "bgs_limit_bounties_cr": int(getattr(cfg, "bgs_limit_bounties_cr", 20_000_000) or 20_000_000),
                        "bgs_limit_exploration_cr": int(getattr(cfg, "bgs_limit_exploration_cr", 20_000_000) or 20_000_000),
                        "bgs_population_targets": bool(getattr(cfg, "bgs_population_targets", True)),
                        "pp_allied_powers": getattr(cfg, "pp_allied_powers", None),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            log.info("Saved settings to %s", str(self.path))
        except Exception:
            log.exception("Failed to save settings.json")
