"""
Shared helper for Stage 2 journey-field padding.

Both `orchestrator_tools.py` and `plan_composer_agent.py` call
`pad_journey_fields()` after generating a full itinerary to ensure:
- departure_day (with first_dinner recommendation) is always present
- return_day is always present
- budget_summary is always present
- Every full-day entry has a date (departure_date + day_number, since Day 0 = departure day)
- Every full-day entry has a schedule with at least placeholder slots
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

_DATE_FORMATS = ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%m/%d/%Y")

_PLACEHOLDER_MEAL = {
    "name": "Local restaurant (ask hotel for recommendations)",
    "cuisine": "Local",
    "price_range": "$$",
    "description": "Your hotel concierge can suggest the best nearby options.",
    "meal_type": "dinner",
    "time": "7:00 PM",
    "address": "Near your hotel",
}

_PLACEHOLDER_BREAKFAST = {**_PLACEHOLDER_MEAL, "meal_type": "breakfast", "time": "8:00 AM",
                           "name": "Hotel breakfast or nearby café"}
_PLACEHOLDER_LUNCH = {**_PLACEHOLDER_MEAL, "meal_type": "lunch", "time": "12:30 PM",
                      "name": "Local lunch spot (explore the neighbourhood)"}
_PLACEHOLDER_ACTIVITY = {
    "name": "Free exploration",
    "type": "outdoor",
    "description": "Explore the local area at your own pace.",
    "time_start": "10:00 AM",
    "duration_minutes": 120,
    "cost_adult": 0,
    "address": "City centre",
    "tips": [],
}


def _portable_date(dt: datetime) -> str:
    """Return a human-readable date like 'Saturday, October 5, 2026' (no platform-specific format codes)."""
    return dt.strftime("%A, %B ") + str(dt.day) + ", " + str(dt.year)


def _ensure_schedule(day_d: dict) -> bool:
    """
    Ensure day_d has a schedule dict with all 5 slots populated.
    Missing slots get placeholder content so the UI always has something to render.
    Returns True if any change was made.
    """
    changed = False
    if not isinstance(day_d.get("schedule"), dict):
        day_d["schedule"] = {}
        changed = True
    s = day_d["schedule"]

    if not s.get("breakfast"):
        s["breakfast"] = {"restaurant": _PLACEHOLDER_BREAKFAST}
        changed = True
    if not s.get("morning_activity"):
        s["morning_activity"] = {**_PLACEHOLDER_ACTIVITY, "time_start": "9:30 AM", "name": "Morning exploration"}
        changed = True
    if not s.get("lunch"):
        s["lunch"] = {"restaurant": _PLACEHOLDER_LUNCH}
        changed = True
    if not s.get("afternoon_activity"):
        s["afternoon_activity"] = {**_PLACEHOLDER_ACTIVITY, "time_start": "2:00 PM", "name": "Afternoon exploration"}
        changed = True
    if not s.get("evening"):
        s["evening"] = {"restaurant": _PLACEHOLDER_MEAL}
        changed = True
    return changed


def pad_journey_fields(d: dict) -> bool:
    """
    Mutate the raw itinerary dict ``d`` in place to guarantee that:
    - Each full-day entry has a ``date`` string.
      Day N is departure_date + N days (departure day is Day 0, so Day 1 = departure_date + 1).
    - Each full-day entry has a complete 5-slot ``schedule``.
    - ``departure_day`` is present, including a first_dinner recommendation.
    - ``return_day`` is present.
    - ``budget_summary`` is present.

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
    hotel_name = hotel.get("name") or "your hotel"

    # Parse departure date
    dep_dt = None
    for fmt in _DATE_FORMATS:
        try:
            dep_dt = datetime.strptime(dep_date_raw, fmt)
            break
        except Exception:
            continue

    # 1. Fill missing day dates and ensure 5-slot schedules
    # Departure day = Day 0 = dep_dt; full-activity Day N = dep_dt + N days
    for day_d in d.get("days", []):
        if not day_d.get("date") and dep_dt is not None:
            day_num = day_d.get("day_number", 1)
            day_d["date"] = _portable_date(dep_dt + timedelta(days=day_num))
            changed = True
        if _ensure_schedule(day_d):
            changed = True

    # 2. Pad departure_day with first_dinner always populated
    if not d.get("departure_day"):
        d["departure_day"] = {
            "date": dep_date_raw or "Departure day",
            "home_to_airport_time": "7:00 AM",
            "flight_departure": "Check your booking for departure time",
            "flight_arrival": "Check your booking for arrival time",
            "flight_duration": "",
            "hotel_check_in": f"Check-in at {hotel_name} — typically 3:00 PM",
            "first_dinner": {**_PLACEHOLDER_MEAL, "name": f"Dinner near {hotel_name}"},
            "notes": "Allow extra time for check-in and transit from airport.",
        }
        changed = True
        logger.debug("pad_journey_fields: created fallback departure_day")
    elif not d["departure_day"].get("first_dinner"):
        d["departure_day"]["first_dinner"] = {**_PLACEHOLDER_MEAL, "name": f"Dinner near {hotel_name}"}
        changed = True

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
