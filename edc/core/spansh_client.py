# EDChronicle — Copyright © 2026 CMDR B0B R0GERS
# Licensed under the GNU General Public License v3.0 or later (GPL-3.0-or-later).
# See the LICENSE file in the project root for full terms.

"""Spansh API client for PowerPlay system search."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import requests

log = logging.getLogger(__name__)

_SEARCH_URL        = "https://spansh.co.uk/api/systems/search"
_BODIES_SEARCH_URL = "https://spansh.co.uk/api/bodies/search"
_DUMP_URL          = "https://spansh.co.uk/api/dump/{}"
_STATIONS_SEARCH_URL = "https://spansh.co.uk/api/stations/search"
_TIMEOUT    = 15
_BODIES_TIMEOUT = 30
# Spansh's station types minus fleet carriers (from COVAS NEXT's list, checked live
# 2026-12-05: without it ~40% of nearby Steel sellers near Sol were carriers).
_STATION_TYPES = ["Asteroid base", "Coriolis Starport", "Dodec Starport", "Mega ship", "Ocellus Starport",
                  "Orbis Starport", "Outpost", "Planetary Outpost", "Planetary Port", "Settlement"]


def find_sellers(commodity: str, x: float, y: float, z: float, radius_ly: float,
                 max_age_days: int = 21, size: int = 50) -> List[Dict[str, Any]]:
    """Nearest stations Spansh lists with `commodity` (in-game display name, e.g.
    'Muon Imager') in stock, within radius_ly of (x, y, z) -- a fallback for
    commodities our own EDDN market data has no seller for. Rows in
    Repository.search_market_buy_prices' shape, nearest first, plus
    source="Spansh". Request shape from COVAS NEXT's station finder, response
    fields checked live 2026-12-05. [] on any error."""
    body = {
        "filters": {
            "type": {"value": _STATION_TYPES},
            "market": [{"name": commodity, "supply": {"value": ["1", "999999999"], "comparison": "<=>"}}],
            "market_updated_at": {"comparison": "<=>", "value": [f"now-{max_age_days}d", "now"]},
            "distance": {"min": "0", "max": str(radius_ly)},
        },
        "reference_coords": {"x": x, "y": y, "z": z},
        "sort": [{"distance": {"direction": "asc"}}],
        "size": size,
        "page": 0,
    }
    try:
        resp = requests.post(_STATIONS_SEARCH_URL, json=body, timeout=_TIMEOUT)
        resp.raise_for_status()
        results = resp.json().get("results") or []
    except Exception as exc:
        log.warning("Spansh seller search failed for %r: %s", commodity, exc)
        return []
    out = []
    for s in results:
        entry = next((m for m in (s.get("market") or [])
                      if (m.get("commodity") or "").lower() == commodity.lower()), None)
        if not entry or not entry.get("supply"):
            continue
        pad = ("L" if s.get("large_pads") else "M" if s.get("medium_pads") else
               "S" if s.get("small_pads") else "?")
        out.append({"market_id": s.get("market_id"), "station_name": s.get("name"),
                    "station_type": s.get("type"), "system_name": s.get("system_name"),
                    "buy_price": entry.get("buy_price"), "stock": entry["supply"],
                    "last_updated": s.get("market_updated_at"), "distance_ly": float(s.get("distance") or 0.0),
                    "pad_size": pad, "pad_known": pad != "?", "source": "Spansh"})
    return out



def fetch_system_stations(system_address: int) -> List[Dict[str, Any]]:
    """Every station and Odyssey settlement Spansh lists for a system, with
    its owner, in net.station_info's shape -- our own station list only
    knows stations someone docked at over EDDN, which misses most surface
    settlements (HIP 114880: 9 known vs 63 on Spansh, 2026-10-18).
    station_services keeps only what the BGS cards need (market, black
    market); last_visited is Spansh's updateTime. [] on any error."""
    try:
        resp = requests.get(_DUMP_URL.format(system_address), timeout=_TIMEOUT)
        resp.raise_for_status()
        system = resp.json().get("system") or {}
    except Exception as exc:
        log.warning("Spansh station dump failed for %s: %s", system_address, exc)
        return []
    raw = list(system.get("stations") or [])
    for body in system.get("bodies") or []:
        raw += list(body.get("stations") or [])
    out = []
    for s in raw:
        faction = s.get("controllingFaction")
        if not (isinstance(s.get("id"), int) and s.get("name") and faction) or faction == "FleetCarrier":
            continue
        pads = s.get("landingPads") or {}
        services = s.get("services") or []
        out.append({
            "market_id": s["id"], "station_name": s["name"], "system_name": system.get("name"),
            "station_type": s.get("type"), "pads_small": pads.get("small"), "pads_medium": pads.get("medium"),
            "pads_large": pads.get("large"),
            "station_services": json.dumps([tag for svc, tag in (("Market", "commodities"), ("Black Market", "blackmarket"))
                                            if svc in services]),
            "station_faction": faction, "last_visited": s.get("updateTime"),
        })
    return out


# Best mining reserve tiers, worth prioritising over Common/Low/Depleted.
_GOOD_RESERVE_LEVELS = ["Pristine", "Major"]


def fetch_controlling_power(system_name: str) -> Optional[str]:
    """Live single-system lookup for a system's current controlling Power.

    EDSM's daily PowerPlay dump only covers systems that have (or recently
    had) a power's presence, and misses plenty of real systems entirely
    (confirmed live: a system with LIVE journal-confirmed enemy control had
    zero rows anywhere in EDSM's dump). Spansh's own system database is
    populated from EDDN traffic same as everything else it serves and
    reliably carries "controlling_power" for any system with one, so this
    is a fallback for exactly the systems EDSM's dump doesn't know about --
    not a bulk/cached source, called per system name from a worker thread.
    """
    try:
        resp = requests.post(
            _SEARCH_URL,
            json={"filters": {"name": {"value": system_name}}, "size": 1, "page": 0},
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []
    except Exception as exc:
        log.error("Spansh controlling-power lookup failed for %r: %s", system_name, exc)
        return None
    if not results or not isinstance(results[0], dict):
        return None
    return results[0].get("controlling_power") or None


@dataclass
class MiningRingResult:
    system_name:   str
    body_name:     str
    ring_name:     str
    ring_type:     str
    reserve_level: str
    distance:      float
    material:      str
    hotspot_count: int


@dataclass
class SpanshSystem:
    name:              str
    distance:          float
    controlling_power: str
    pp_state:          str
    powers:            List[str] = field(default_factory=list)
    station_types:     List[str] = field(default_factory=list)
    station_services:  List[str] = field(default_factory=list)
    id64:              Optional[int] = None
    x:                 Optional[float] = None
    y:                 Optional[float] = None
    z:                 Optional[float] = None
    population:        Optional[int] = None

    def all_powers(self) -> List[str]:
        """Deduplicated list: controlling power first, then any additional powers."""
        seen: set = set()
        result: List[str] = []
        for p in ([self.controlling_power] + self.powers):
            if p and p not in seen:
                seen.add(p)
                result.append(p)
        return result

    def has_megaship(self) -> bool:
        return any("megaship" in t.lower() for t in self.station_types)

    def has_settlement(self) -> bool:
        return any("settlement" in t.lower() for t in self.station_types)

    def has_starport(self) -> bool:
        return any(
            kw in t.lower()
            for t in self.station_types
            for kw in ("starport", "coriolis", "orbis", "ocellus")
        )

    def has_vista_genomics(self) -> bool:
        return "vista genomics" in (s.lower() for s in self.station_services)

    def has_universal_cartographics(self) -> bool:
        return "universal cartographics" in (s.lower() for s in self.station_services)

    def facility_summary(self) -> str:
        tags = []
        if self.has_megaship():
            tags.append("Megaship")
        if self.has_settlement():
            tags.append("Settlement")
        if self.has_starport():
            tags.append("Starport")
        if not tags:
            tags.append("Outpost" if self.station_types else "—")
        return ", ".join(tags)


class SpanshClient:
    """
    Thin wrapper around the Spansh system-search API.

    All methods are synchronous — call from a worker thread, never the UI thread.
    """

    def search_pp_systems(
        self,
        power:    str,
        mission:  str,    # "reinforcement" | "undermining" | "acquisition" | "all"
        ref_x:    float,
        ref_y:    float,
        ref_z:    float,
        range_ly: int = 100,
        facility: str = "any",    # "any" | "megaship" | "settlement" | "vista_genomics" | "universal_cartographics"
        pp_state: str = "any",    # "any" | "stronghold" | "fortified" | "exploited" | "expansion" | "contested" | "uncontrolled"
        size:     Optional[int] = None,
    ) -> Tuple[List[SpanshSystem], str]:
        """
        Returns (results, error).  error is "" on success.
        Results are sorted by distance ascending, already filtered to range_ly.
        """
        filters: dict = {}

        if mission == "reinforcement":
            filters["controlling_power"] = {"value": power, "comparison": "="}
        # acquisition, undermining, all — no server-side power filter; post-filter below.
        # Without one, Spansh's distance-sorted top-`size` can be entirely
        # consumed by the searcher's own dense home territory before ever
        # reaching a relevant candidate a bit farther out (confirmed live:
        # 0 undermining results within 100 ly of a Stronghold system, even
        # though the closest actual rival-controlled system was only
        # 22.6 ly away -- the default 50 closest systems of ANY kind never
        # reached that far in that dense a region). Request more when the
        # caller hasn't asked for a specific size; reinforcement doesn't
        # need this since its server-side filter already excludes
        # everything irrelevant before the size cap ever applies.
        if size is None:
            size = 50 if mission == "reinforcement" else 250

        body = {
            "filters":          filters,
            "reference_coords": {"x": ref_x, "y": ref_y, "z": ref_z},
            "sort":             [{"distance": {"direction": "asc"}}],
            "size":             size,
            "page":             0,
        }

        try:
            resp = requests.post(_SEARCH_URL, json=body, timeout=_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            log.error("Spansh request failed: %s", exc)
            return [], str(exc)
        except ValueError:
            log.error("Spansh returned non-JSON response")
            return [], "Invalid response from Spansh"

        raw_results = data.get("results") or []
        if not isinstance(raw_results, list):
            log.warning("Unexpected Spansh response shape: %s", list(data.keys()))
            return [], f"Unexpected response shape. Keys: {list(data.keys())}"

        out: List[SpanshSystem] = []
        for sys in raw_results:
            if not isinstance(sys, dict):
                continue

            name       = sys.get("name") or ""
            dist       = sys.get("distance") or 0.0
            ctrl_power = sys.get("controlling_power") or ""
            sys_state  = sys.get("power_state") or ""
            raw_powers = sys.get("power") or []
            powers     = [str(p) for p in raw_powers if p] if isinstance(raw_powers, list) else []
            id64       = sys.get("id64") if isinstance(sys.get("id64"), int) else None
            population = sys.get("population") if isinstance(sys.get("population"), int) else None

            def _coord(key: str) -> Optional[float]:
                v = sys.get(key)
                return float(v) if isinstance(v, (int, float)) else None

            sys_x, sys_y, sys_z = _coord("x"), _coord("y"), _coord("z")

            # Distance guard
            try:
                dist = float(dist)
            except (TypeError, ValueError):
                dist = 0.0
            if dist > range_ly:
                continue

            # Mission post-filters
            if mission == "reinforcement" and not ctrl_power:
                continue
            if mission == "undermining":
                if not ctrl_power or ctrl_power == power:
                    continue
            if mission == "acquisition":
                state_lower = sys_state.lower()
                # Expansion state where another power is controlling = their expansion, not ours
                if state_lower == "expansion" and ctrl_power and ctrl_power != power:
                    continue
                is_acq = (not ctrl_power) or (state_lower in ["uncontrolled", "expansion", "contested"])
                if not is_acq:
                    continue

            raw_stations = sys.get("stations") or []
            station_types = [
                s.get("type") or ""
                for s in raw_stations
                if isinstance(s, dict) and s.get("type")
            ]
            station_services = [
                svc
                for s in raw_stations
                if isinstance(s, dict)
                for svc in (s.get("services") or [])
                if isinstance(svc, str)
            ]

            # PP state filter
            if pp_state != "any" and sys_state.lower() != pp_state.lower():
                continue

            # Facility filter
            candidate = SpanshSystem(
                name=name,
                distance=dist,
                controlling_power=ctrl_power,
                pp_state=sys_state,
                powers=powers,
                station_types=station_types,
                station_services=station_services,
                id64=id64,
                population=population,
                x=sys_x, y=sys_y, z=sys_z,
            )
            if facility == "megaship"   and not candidate.has_megaship():
                continue
            if facility == "settlement" and not candidate.has_settlement():
                continue
            if facility == "vista_genomics" and not candidate.has_vista_genomics():
                continue
            if facility == "universal_cartographics" and not candidate.has_universal_cartographics():
                continue

            out.append(candidate)

        return out, ""

    def fetch_system_id64(self, system_name: str) -> Tuple[Optional[int], str]:
        """Resolves a system's id64 by name -- needed to chain into
        fetch_system_rings(), which requires id64 and has no name-only
        fallback (unlike fetch_system_bodies). Returns (id64, error);
        id64 is None on any failure or if Spansh has no record."""
        body = {"filters": {"name": {"value": system_name}}, "size": 1, "page": 0}
        try:
            resp = requests.post(_SEARCH_URL, json=body, timeout=_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            log.error("Spansh id64 lookup failed: %s", exc)
            return None, str(exc)
        except ValueError:
            return None, "Invalid response from Spansh"

        results = data.get("results") or []
        if not results:
            return None, f"System not found on Spansh: {system_name!r}"

        id64 = results[0].get("id64")
        return (id64 if isinstance(id64, int) else None), ""

    def fetch_system_bodies(self, system_name: str, system_address: int | None = None) -> Tuple[List[dict], str, Dict[str, Any]]:
        """
        Returns (body_list, error, system_info).  Each body dict has:
          name, planet_class, distance_ls, estimated_value, landable (int|None),
          plus physical stats and was_mapped/updated_at (Spansh's own last-visit
          signal, used to estimate footfall likelihood before a personal scan).
        Uses id64 filter when system_address is provided (exact match); falls back to name search.

        system_info carries whatever Spansh knows about the system itself
        (not any one body) -- is_being_colonised/is_colonised (whether
        someone's already claimed it, the main thing a colonisation
        candidate finder needs to flag), controlling_minor_faction,
        population, security, allegiance, government, primary_economy,
        secondary_economy. Empty dict if the system lookup itself failed.
        Confirmed live against Spansh's real systems/search response.
        """
        if isinstance(system_address, int):
            body = {
                "filters": {"id64": {"value": system_address, "comparison": "="}},
                "sort":    [{"distance": {"direction": "asc"}}],
                "size":    1,
                "page":    0,
            }
        else:
            # Confirmed live: including the "sort by distance" clause here
            # makes Spansh silently ignore the name filter entirely (count
            # comes back as a generic 10000, nearest-to-Sol system returned
            # regardless of the name given) -- sorting by distance only
            # makes sense relative to a coordinate reference, which a bare
            # name filter doesn't have. Drop it for the name-only path.
            # "comparison": "=" on the name filter has the same silent-
            # ignore effect, so it's omitted too. Name-only lookup was
            # previously unreachable code (every caller always had a real
            # system_address) until the colonisation candidate detail
            # dialog started using it.
            body = {
                "filters": {"name": {"value": system_name}},
                "size":    1,
                "page":    0,
            }
        try:
            resp = requests.post(_SEARCH_URL, json=body, timeout=_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            log.error("Spansh body fetch failed: %s", exc)
            return [], str(exc), {}
        except ValueError:
            return [], "Invalid response from Spansh", {}

        results = data.get("results") or []
        if not results:
            return [], f"System not found on Spansh: {system_name!r}", {}

        sys_data = results[0]

        system_info = {
            "is_being_colonised":       bool(sys_data.get("is_being_colonised")),
            "is_colonised":             bool(sys_data.get("is_colonised")),
            "controlling_minor_faction": sys_data.get("controlling_minor_faction") or "",
            "population":               sys_data.get("population"),
            "security":                 sys_data.get("security") or "",
            "allegiance":               sys_data.get("allegiance") or "",
            "government":               sys_data.get("government") or "",
            "primary_economy":          sys_data.get("primary_economy") or "",
            "secondary_economy":        sys_data.get("secondary_economy") or "",
        }

        raw_bodies = sys_data.get("bodies") or []

        out: List[dict] = []
        for b in raw_bodies:
            if not isinstance(b, dict):
                continue
            name = b.get("name") or ""
            if not name:
                continue
            planet_class = b.get("subtype") or ""
            distance_ls  = b.get("distance_to_arrival") or 0.0
            est_value    = b.get("estimated_mapping_value") or b.get("estimated_scan_value") or 0
            landmarks    = b.get("landmarks") or []
            landable: int | None = None
            if b.get("type") == "Planet":
                landable = 1 if landmarks else 0
            try:
                distance_ls = float(distance_ls)
            except (TypeError, ValueError):
                distance_ls = 0.0

            # Physical stats — convert Spansh units to journal-compatible units
            # gravity: Spansh stores in G → journal stores in m/s²
            _g = b.get("gravity")
            gravity_ms2 = float(_g) * 9.80665 if isinstance(_g, (int, float)) else None
            # radius: Spansh stores in km → journal stores in m
            _r = b.get("radius")
            radius_m = float(_r) * 1000.0 if isinstance(_r, (int, float)) else None
            _em = b.get("earth_masses")
            mass_em = float(_em) if isinstance(_em, (int, float)) else None
            _t = b.get("surface_temperature")
            surface_temperature = float(_t) if isinstance(_t, (int, float)) else None
            # surface_pressure: Spansh stores in Pa (same as journal)
            _p = b.get("surface_pressure")
            surface_pressure = float(_p) if isinstance(_p, (int, float)) else None
            atmosphere_type = b.get("atmosphere_type") or None
            volcanism = b.get("volcanism_type") or None
            _tl = b.get("is_rotational_period_tidally_locked")
            tidal_lock = int(bool(_tl)) if isinstance(_tl, bool) else None
            _wm = b.get("was_mapped")
            was_mapped = int(bool(_wm)) if isinstance(_wm, bool) else None
            updated_at = b.get("update_time") or None

            out.append({
                "name":               name,
                "planet_class":       planet_class,
                "distance_ls":        distance_ls,
                "estimated_value":    int(est_value),
                "landable":           landable,
                "surface_gravity":    gravity_ms2,
                "radius":             radius_m,
                "mass_em":            mass_em,
                "surface_temperature": surface_temperature,
                "surface_pressure":   surface_pressure,
                "atmosphere_type":    atmosphere_type,
                "volcanism":          volcanism,
                "tidal_lock":         tidal_lock,
                "was_mapped":         was_mapped,
                "updated_at":         updated_at,
            })

        return out, "", system_info

    def search_mining_rings(
        self,
        material: str,
        ref_x: float,
        ref_y: float,
        ref_z: float,
        range_ly: int = 100,
        reserve_levels: List[str] | None = None,
        candidate_size: int = 500,
    ) -> Tuple[List["MiningRingResult"], str]:
        """
        Finds rings containing a hotspot for `material`, sorted by distance.

        Spansh's bodies/search does not appear to support server-side
        filtering by ring hotspot material (extensively tested — every
        filter shape tried returns an unfiltered/capped result). This
        works around that by server-side filtering on reserve_level
        (confirmed working) sorted by distance, fetching up to
        `candidate_size` candidates, then matching the material client-side.

        Limitation: only the closest `candidate_size` good-reserve ring
        bodies are scanned, so a rare material near the edge of a large
        range_ly could be missed if it falls outside that window.

        Returns (results, error). error is "" on success.
        """
        levels = reserve_levels if reserve_levels else _GOOD_RESERVE_LEVELS
        body = {
            "filters":          {"reserve_level": {"value": levels}},
            "reference_coords": {"x": ref_x, "y": ref_y, "z": ref_z},
            "sort":             [{"distance": {"direction": "asc"}}],
            "size":             candidate_size,
            "page":             0,
        }
        try:
            resp = requests.post(_BODIES_SEARCH_URL, json=body, timeout=_BODIES_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            log.error("Spansh mining ring search failed: %s", exc)
            return [], str(exc)
        except ValueError:
            return [], "Invalid response from Spansh"

        raw_results = data.get("results") or []
        if not isinstance(raw_results, list):
            return [], f"Unexpected response shape. Keys: {list(data.keys())}"

        material_lower = material.strip().lower()
        out: List[MiningRingResult] = []
        for rec in raw_results:
            if not isinstance(rec, dict):
                continue
            dist = rec.get("distance")
            try:
                dist = float(dist)
            except (TypeError, ValueError):
                dist = 0.0
            if dist > range_ly:
                continue

            rings = rec.get("rings")
            if not isinstance(rings, list):
                continue
            for ring in rings:
                if not isinstance(ring, dict):
                    continue
                signals = ring.get("signals")
                if not isinstance(signals, list):
                    continue
                for sig in signals:
                    if not isinstance(sig, dict):
                        continue
                    sig_name = str(sig.get("name") or "")
                    if sig_name.strip().lower() != material_lower:
                        continue
                    out.append(MiningRingResult(
                        system_name=str(rec.get("system_name") or ""),
                        body_name=str(rec.get("name") or ""),
                        ring_name=str(ring.get("name") or ""),
                        ring_type=str(ring.get("type") or ""),
                        reserve_level=str(rec.get("reserve_level") or ""),
                        distance=dist,
                        material=sig_name,
                        hotspot_count=int(sig.get("count") or 0),
                    ))

        out.sort(key=lambda r: r.distance)
        return out, ""

    def fetch_system_rings(self, system_address: int) -> Tuple[List[dict], str, Dict[str, int]]:
        """
        Every ring in this system that Spansh knows about, with whatever
        community-reported hotspot signals it has (empty list if none — a
        genuine "nobody has DSS'd this and had it reach Spansh via EDDN" gap,
        distinct from this commander simply not having scanned it personally).

        Each entry: {"ring_name", "parent_body", "ring_type", "reserve_level",
        "signals": [{"name","count"}, ...]}. reserve_level (Pristine/Major/
        Common/Low/Depleted, or "" if unknown) is read from the ring's
        parent body record -- confirmed live: it's a sibling of "rings" on
        the body, not a per-ring field (same source search_mining_rings()
        already reads it from).

        Also returns body_mining_signals: body_name -> Planetary Mining
        Location signal count (Surface Mining, Update 4.4), read from the
        same per-body "signals" array this response already carries
        alongside ring data (confirmed live: {"count":3,"name":"Geological"}
        shape) -- one request covers both, no extra API call needed.

        Returns (rings, error, body_mining_signals). error is "" on success.
        """
        body = {
            "filters": {"system_id64": {"value": system_address, "comparison": "="}},
            "size":    500,
            "page":    0,
        }
        try:
            resp = requests.post(_BODIES_SEARCH_URL, json=body, timeout=_BODIES_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            log.error("Spansh ring fetch failed: %s", exc)
            return [], str(exc), {}
        except ValueError:
            return [], "Invalid response from Spansh", {}

        out: List[dict] = []
        body_mining_signals: Dict[str, int] = {}
        for rec in (data.get("results") or []):
            if not isinstance(rec, dict):
                continue
            body_name = str(rec.get("name") or "")
            reserve_level = str(rec.get("reserve_level") or "")
            for sig in (rec.get("signals") or []):
                if not isinstance(sig, dict):
                    continue
                sig_name = str(sig.get("name") or "").strip().lower()
                if body_name and "mining" in sig_name:
                    body_mining_signals[body_name] = int(sig.get("count") or 0)
            for ring in (rec.get("rings") or []):
                if not isinstance(ring, dict):
                    continue
                signals = []
                for sig in (ring.get("signals") or []):
                    if isinstance(sig, dict) and sig.get("name"):
                        signals.append({"name": str(sig.get("name")), "count": int(sig.get("count") or 0)})
                out.append({
                    "ring_name":     str(ring.get("name") or ""),
                    "parent_body":   str(rec.get("name") or ""),
                    "ring_type":     str(ring.get("type") or ""),
                    "reserve_level": reserve_level,
                    "signals":     signals,
                })
        return out, "", body_mining_signals
