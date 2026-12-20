"""Diagnostics download."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant

from . import AromeConfigEntry

TO_REDACT = {CONF_LATITUDE, CONF_LONGITUDE}


def _no_location(error: Any) -> str | None:
    """Error text without the coordinates of the Open-Meteo address it may quote."""
    return re.sub(r"((?:latitude|longitude)=)[^&\s'\")]+", r"\1**REDACTED**", str(error)) if error else None


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: AromeConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data
    curve = data.curve if data else []
    return {
        "data": async_redact_data(dict(entry.data), TO_REDACT),
        "options": async_redact_data(dict(entry.options), TO_REDACT),
        "model": coordinator.model,
        "system": {
            "arrays": [vars(a) for a in coordinator.system.arrays],
            "inverter_kw": coordinator.system.inverter_kw,
            "shading": list(coordinator.system.shading),
        },
        "last_update": data.fetched_at.isoformat() if data else None,
        "stale": data.stale if data else None,
        "slots": len(curve),
        "first_slot": curve[0].start.isoformat() if curve else None,
        "last_slot": curve[-1].start.isoformat() if curve else None,
        "max_kw": max((s.kw for s in curve), default=None),
        "auto_correction": {
            "enabled": coordinator.auto_enabled,
            "manual_factors": list(coordinator.manual_shading),
            "factors_by_utc_slot": list(coordinator.correction.factors) if coordinator.correction else None,
            "days": coordinator.correction.days if coordinator.correction else None,
            "slot_minutes": coordinator.correction_minutes,
            "slots": coordinator.correction.slots if coordinator.correction else None,
            "updated": coordinator.correction_updated.isoformat() if coordinator.correction_updated else None,
            "last_error": _no_location(coordinator.correction_error),
        },
        "learning": _learning(coordinator),
    }


def _learning(coordinator) -> dict[str, Any] | None:
    learner = coordinator.learner
    if not learner:
        return None
    history = learner.history()
    # The day-by-day log is available with the get_history action.
    history.pop("records")
    history.pop("live_pending")
    history["evaluated_days"] = len(learner.records)
    history["last_error"] = _no_location(learner.error)
    history["live_error"] = _no_location(learner.live_error)
    return history
