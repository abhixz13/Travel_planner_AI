"""
Shared helper for Stage 2 journey-field padding.

Both `orchestrator_tools.py` and `plan_composer_agent.py` call
`pad_journey_fields()` after generating a full itinerary to ensure
departure_day, return_day, budget_summary, and day dates are always present.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

_DATE_FORMATS = ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%m/%d/%Y")


def _portable_date(dt: datetime) -> str:
    """Return a human-readable date like 'Saturday, October 5, 2026' (no platform-specific format codes)."""
    return dt.strftime("%A, %B ") + str(dt.day) + ", " + str(dt.year)


def pad_journey_fields(d: dict) -> bool:
    """
    Mutate the raw itinerary dict ``d`` in place to guarantee that:
    - Each full-day entry has a ``date`` string derived from metadata.departure_date.
    - ``departure_day`` is present (with sensible defaults if the model omitted it).
    - ``return_day`` is present (with sensible defaults if the model omitted it).
    - ``budget_summary`` is present (heuristic estimates as a last resort).

    Returns True if any field was added/changed, False otherwise.
    """
    changed = False
    meta = d.get("metadata") or {}
    dep_date_raw = meta.get("departure_date", "")
    ret_date_raw = meta.get("return_date", "")
    nights = meta.get("duration_days", len(d.get("days", [])))
    hotels = d.get("accommodation_options") or [{}]
    hotel = hotels[0] if hotels else {}
    hotel_price = hotel.get("price_per_night", 0) or 0

    # 1. Fill missing day dates from departure_date
    dep_dt = None
    for fmt in _DATE_FORMATS:
        try:
            dep_dt = datetime.strptime(dep_date_raw, fmt)
            break
        except Exception:
            continue

    for day_d in d.get("days", []):
        if not day_d.get("date") and dep_dt is not None:
            offset = (day_d.get("day_number", 1) - 1)
            day_d["date"] = _portable_date(dep_dt + timedelta(days=offset))
            changed = True

    # 2. Pad departure_day
    if not d.get("departure_day"):
        d["departure_day"] = {
            "date": dep_date_raw or "Departure day",
            "home_to_airport_time": "7:00 AM",
            "flight_departure": "Check your booking for departure time",
            "flight_arrival": "Check your booking for arrival time",
            "flight_duration": "",
            "hotel_check_in": f"Check-in at {hotel.get('name', 'your hotel')} — typically 3:00 PM",
            "first_dinner": None,
            "notes": "Allow extra time for check-in and transit from airport.",
        }
        changed = True
        logger.debug("pad_journey_fields: created fallback departure_day")

    # 3. Pad return_day
    if not d.get("return_day"):
        d["return_day"] = {
            "date": ret_date_raw or "Return day",
            "hotel_checkout": "11:00 AM",
            "last_breakfast": None,
            "airport_transfer": "Allow ~90 min transfer time to airport",
            "flight_departure": "Check your booking for return departure time",
            "flight_arrival": "Check your booking for arrival time",
            "flight_duration": "",
            "notes": "Pack the night before for an easy morning checkout.",
        }
        changed = True
        logger.debug("pad_journey_fields: created fallback return_day")

    # 4. Pad budget_summary (heuristic estimates as last resort)
    if not d.get("budget_summary"):
        accom_total = hotel_price * nights
        d["budget_summary"] = {
            "accommodation_total": accom_total,
            "activity_cost_estimate": nights * 80,
            "transport_cost_estimate": 0,
            "meals_cost_estimate": nights * 120,
            "grand_total_min": accom_total + nights * 150,
            "grand_total_max": accom_total + nights * 350,
            "currency": "USD",
            "notes": "Estimates only; actual costs depend on choices made.",
        }
        changed = True
        logger.debug("pad_journey_fields: created heuristic budget_summary")

    return changed
