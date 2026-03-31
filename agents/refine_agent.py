# agents/refine_agent.py
"""
RefineAgent — conflict-aware itinerary modification.

Inner ReAct agent with 4 tools:
  analyze_itinerary     → extract fixed time anchors (flights, checkout, activities)
  check_conflicts       → detect overlaps / flight-time / checkout violations
  search_alternative    → find a replacement activity via web search
  apply_change          → LLM applies a validated (conflict-free) change

Called by the `refine_itinerary` orchestrator tool.
"""
from __future__ import annotations

import json
import logging
import os
import re
import requests
from typing import Any, Dict, List

from datetime import datetime as _datetime

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

try:
    from langgraph.prebuilt import create_react_agent
except ImportError:
    create_react_agent = None

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SYSTEM PROMPT
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a careful travel itinerary editor. Your job is to apply user-requested
changes to an existing itinerary WITHOUT creating schedule conflicts.

WORKFLOW — always follow this order:
1. Call analyze_itinerary to get the full timeline with all fixed anchors.
2. Understand exactly what the user wants to change.
3. Call check_conflicts with the proposed change and the timeline.
4. IF no conflict: call apply_change and return a JSON response with
   {"status": "applied", "updated_itinerary": <full itinerary dict>, "summary": "..."}.
5. IF conflict detected:
   - DO NOT call apply_change.
   - Return {"status": "conflict_detected", "updated_itinerary": null,
     "summary": "...", "conflict": "<description>",
     "options": ["option A", "option B", "option C"]}.
6. IF the user wants to SWAP an activity (not just reschedule):
   - Call search_alternative to get fresh options.
   - Call check_conflicts on the top option.
   - If no conflict, call apply_change.

RULES:
- NEVER apply a change that overlaps with a flight departure (allow 2-hr airport buffer).
- NEVER apply a change that conflicts with hotel checkout time.
- ALWAYS preserve all other activities exactly as-is.
- For time-only shifts: only change time_start; cascade downstream times if needed.
- For activity swaps: replace content (name, description, duration) but keep the same slot.
- Your FINAL message MUST be valid JSON matching one of these shapes:
  {"status": "applied",            "updated_itinerary": {...}, "summary": "..."}
  {"status": "conflict_detected",  "updated_itinerary": null,  "summary": "...",
   "conflict": "...", "options": ["...", "...", "..."]}
  {"status": "needs_search",       "updated_itinerary": null,  "summary": "..."}
"""

# ---------------------------------------------------------------------------
# TOOLS
# ---------------------------------------------------------------------------


@tool
def analyze_itinerary(itinerary_json: str) -> str:
    """
    Parse the itinerary and extract a structured list of all FIXED TIME ANCHORS:
    flight departure time, hotel check-in/checkout, and each activity's
    start time + estimated duration. Returns a JSON array of timed events
    sorted chronologically so we know what constraints exist before any change.

    Example output:
    [
      {"day": 1, "time": "09:00", "label": "Zoo visit", "duration_min": 120, "type": "activity"},
      {"day": 3, "time": "11:00", "label": "Hotel checkout", "duration_min": null, "type": "fixed_anchor"},
      {"day": 3, "time": "17:30", "label": "Return flight departure", "duration_min": null, "type": "fixed_anchor"}
    ]
    """
    try:
        itinerary = json.loads(itinerary_json)
    except Exception:
        return json.dumps({"error": "Invalid JSON"})

    events: List[Dict[str, Any]] = []

    def _to_minutes(time_str: str) -> int:
        """Robustly convert time string (12h or 24h) to minutes since midnight."""
        if not time_str:
            return 0
        t = str(time_str).strip()
        # Try structured datetime parsing first (handles AM/PM + 24h correctly)
        for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M", "%H%M"):
            try:
                dt = _datetime.strptime(t.upper(), fmt)
                return dt.hour * 60 + dt.minute
            except ValueError:
                continue
        # Manual fallback for malformed strings
        upper = t.upper()
        is_pm = "PM" in upper
        is_am = "AM" in upper
        clean = re.sub(r"\s*(AM|PM)", "", upper).strip()
        parts = clean.split(":")
        try:
            h = int(parts[0])
            m = int(parts[1]) if len(parts) > 1 else 0
            if is_pm and h != 12:
                h += 12
            elif is_am and h == 12:
                h = 0
            return h * 60 + m
        except Exception:
            return 0

    # Support itinerary_components wrapper format
    if "itinerary_components" in itinerary and "transport_options" not in itinerary:
        components = itinerary["itinerary_components"]
        # Transport
        transport_opt = components.get("transport") or {}
        transport = [transport_opt] if isinstance(transport_opt, dict) and transport_opt else []
        # Metadata
        meta = components.get("metadata") or {}
        # Days — component registry format: {"day1": {"morning_slot": {...}}}
        days_raw = components.get("days") or {}
        raw_is_component_format = True
    else:
        # StructuredItinerary format: transport_options (list), days (list)
        transport = itinerary.get("transport_options", []) or []
        meta = itinerary.get("metadata", {}) or {}
        days_raw = itinerary.get("days", []) or []
        raw_is_component_format = False

    # Extract metadata anchors first (needed for return flight day)
    duration_days = meta.get("duration_days", 0)
    if duration_days:
        events.append({
            "day": duration_days,
            "time": "11:00",
            "label": "Hotel checkout",
            "duration_min": None,
            "type": "fixed_anchor",
            "sort_key": _to_minutes("11:00")
        })

    # Extract flight/transit anchors — BOTH outbound (day 1) and return (last day)
    for opt in (transport if isinstance(transport, list) else []):
        if not isinstance(opt, dict):
            continue
        mode = opt.get("mode", "").lower()
        is_transit = mode in ("flying", "train")

        # Outbound departure anchor (day 1)
        dep = opt.get("departure_time") or opt.get("depart_time") or opt.get("outbound_departure")
        if dep:
            events.append({
                "day": 1,
                "time": str(dep),
                "label": f"Outbound {mode} departure",
                "duration_min": None,
                "type": "fixed_anchor",
                "sort_key": _to_minutes(str(dep))
            })
        elif is_transit:
            # Assume a mid-morning departure if not specified
            events.append({
                "day": 1,
                "time": "09:00",
                "label": f"Outbound {mode} departure (assumed)",
                "duration_min": None,
                "type": "fixed_anchor",
                "sort_key": _to_minutes("09:00")
            })

        # Return departure anchor (last day) — must be BEFORE activities on that day
        if is_transit and duration_days >= 1:
            ret = (opt.get("return_departure_time") or opt.get("return_time")
                   or opt.get("return_flight_time") or opt.get("return_depart_time"))
            ret_time = str(ret) if ret else "17:00"  # Conservative 5 PM default
            events.append({
                "day": duration_days,
                "time": ret_time,
                "label": f"Return {mode} departure" + (" (assumed)" if not ret else ""),
                "duration_min": None,
                "type": "fixed_anchor",
                "sort_key": _to_minutes(ret_time)
            })

    # Extract daily activities — handle both formats
    if raw_is_component_format:
        # days_raw is dict: {"day1": {"morning_slot": {...}}, "day2": {...}}
        for day_key, day_data in (days_raw.items() if isinstance(days_raw, dict) else []):
            try:
                day_num = int(re.search(r"\d+", day_key).group())
            except Exception:
                day_num = 1
            if not isinstance(day_data, dict):
                continue
            for slot_name in ("morning", "afternoon", "evening"):
                slot_key_name = f"{slot_name}_slot"
                act = day_data.get(slot_key_name) or {}
                if not isinstance(act, dict) or not act:
                    continue
                time_start = act.get("time_start") or act.get("start_time") or ""
                duration = act.get("duration_minutes") or act.get("duration_min")
                if isinstance(duration, str):
                    m = re.search(r"\d+", duration)
                    duration = int(m.group()) if m else None
                events.append({
                    "day": day_num,
                    "time": str(time_start),
                    "label": act.get("name", slot_name),
                    "duration_min": duration,
                    "slot": slot_name,
                    "type": "activity",
                    "sort_key": _to_minutes(str(time_start))
                })
    else:
        # days_raw is list of day objects (StructuredItinerary format)
        if isinstance(days_raw, dict):
            days_raw = list(days_raw.values())
        for day_obj in days_raw:
            if not isinstance(day_obj, dict):
                continue
            day_num = day_obj.get("day_number", day_obj.get("day", 1))

            # Prefer new 5-slot schedule if present
            schedule = day_obj.get("schedule") if isinstance(day_obj.get("schedule"), dict) else None
            if schedule:
                # slot_name → content extractor (MealSlot containers have .restaurant or .activity)
                new_slots = [
                    ("breakfast",          schedule.get("breakfast") or {}),
                    ("morning_activity",   {"activity": schedule.get("morning_activity")} if schedule.get("morning_activity") else {}),
                    ("lunch",              schedule.get("lunch") or {}),
                    ("afternoon_activity", {"activity": schedule.get("afternoon_activity")} if schedule.get("afternoon_activity") else {}),
                    ("evening",            schedule.get("evening") or {}),
                ]
                for slot_name, slot_data in new_slots:
                    if not isinstance(slot_data, dict) or not slot_data:
                        continue
                    # MealSlot: try .restaurant first, then .activity
                    act = slot_data.get("activity") or slot_data.get("restaurant") or {}
                    if not isinstance(act, dict) or not act:
                        continue
                    time_start = act.get("time_start") or act.get("time") or act.get("start_time") or ""
                    duration = act.get("duration_minutes") or act.get("duration_min")
                    if isinstance(duration, str):
                        m = re.search(r"\d+", duration)
                        duration = int(m.group()) if m else None
                    events.append({
                        "day": day_num,
                        "time": str(time_start),
                        "label": act.get("name", slot_name),
                        "duration_min": duration,
                        "slot": slot_name,
                        "type": "activity",
                        "sort_key": _to_minutes(str(time_start))
                    })
            else:
                # Legacy 3-slot fallback
                for slot_key in ("morning", "afternoon", "evening"):
                    slot = day_obj.get(slot_key) or {}
                    if not isinstance(slot, dict):
                        continue
                    act = slot.get("activity") or slot.get("restaurant") or {}
                    if not isinstance(act, dict) or not act:
                        continue
                    time_start = act.get("time_start") or act.get("start_time") or ""
                    duration = act.get("duration_minutes") or act.get("duration_min")
                    if isinstance(duration, str):
                        m = re.search(r"\d+", duration)
                        duration = int(m.group()) if m else None
                    events.append({
                        "day": day_num,
                        "time": str(time_start),
                        "label": act.get("name", slot_key),
                        "duration_min": duration,
                        "slot": slot_key,
                        "type": "activity",
                        "sort_key": _to_minutes(str(time_start))
                    })

    events.sort(key=lambda e: (e.get("day", 0), e.get("sort_key", 0)))
    return json.dumps(events, default=str)


@tool
def check_conflicts(proposed_change_json: str, timeline_json: str) -> str:
    """
    Given a proposed change (new activity, time shift, or activity swap) and the
    current timeline (from analyze_itinerary), detect any schedule conflicts:
    - Activity end time exceeds a flight departure (requires 2-hr buffer)
    - Activity overlaps with hotel checkout
    - Two activities overlap in the same time window
    - Activity duration exceeds available slot time

    proposed_change_json: JSON with keys: day, time_start, duration_min, name
    timeline_json: JSON array from analyze_itinerary

    Returns JSON:
    {
      "has_conflict": true|false,
      "conflicts": [{"type": "...", "description": "..."}],
      "safe_alternatives": ["Move to 10am", "Move to Day 1 afternoon", ...]
    }
    """
    try:
        change = json.loads(proposed_change_json)
        timeline = json.loads(timeline_json)
    except Exception:
        return json.dumps({"has_conflict": False, "conflicts": [], "safe_alternatives": []})

    conflicts = []
    safe_alternatives = []

    def _time_to_min(t: str) -> int:
        """Robustly convert time string (12h or 24h) to minutes since midnight."""
        if not t:
            return 0
        ts = str(t).strip()
        for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M", "%H%M"):
            try:
                dt = _datetime.strptime(ts.upper(), fmt)
                return dt.hour * 60 + dt.minute
            except ValueError:
                continue
        upper = ts.upper()
        is_pm = "PM" in upper
        is_am = "AM" in upper
        clean = re.sub(r"\s*(AM|PM)", "", upper).strip()
        parts = clean.split(":")
        try:
            h = int(parts[0])
            m = int(parts[1]) if len(parts) > 1 else 0
            if is_pm and h != 12:
                h += 12
            elif is_am and h == 12:
                h = 0
            return h * 60 + m
        except Exception:
            return 0

    change_day = change.get("day", 1)
    change_start = _time_to_min(str(change.get("time_start", "09:00")))
    change_dur = int(change.get("duration_min") or 90)
    change_end = change_start + change_dur

    for anchor in timeline:
        if not isinstance(anchor, dict):
            continue
        anchor_day = anchor.get("day", 1)
        anchor_time_min = _time_to_min(str(anchor.get("time", "00:00")))

        if anchor.get("type") == "fixed_anchor":
            if anchor_day == change_day:
                label = anchor.get("label", "")
                # Match any transit departure anchor (flying, train, or legacy "flight" labels)
                is_transit_departure = any(
                    kw in label.lower() for kw in ("flight", "flying", "train", "depart")
                )
                if is_transit_departure:
                    buffer_end = anchor_time_min - 120  # 2-hr buffer
                    if change_end > buffer_end:
                        conflicts.append({
                            "type": "flight_conflict",
                            "description": (
                                f"Activity ending at {change_end // 60:02d}:{change_end % 60:02d} "
                                f"would conflict with {label} at {anchor.get('time')} "
                                f"(need to leave by {buffer_end // 60:02d}:{buffer_end % 60:02d})"
                            )
                        })
                        safe_alternatives.append(f"Move to earlier in Day {change_day} (before {buffer_end // 60:02d}:{buffer_end % 60:02d})")
                        safe_alternatives.append(f"Move to a different day that has no flight")

                elif "checkout" in label.lower():
                    if change_start < anchor_time_min and change_end > anchor_time_min:
                        conflicts.append({
                            "type": "checkout_conflict",
                            "description": (
                                f"Activity overlaps with {label} at {anchor.get('time')}"
                            )
                        })
                        safe_alternatives.append(f"Schedule after hotel checkout at {anchor.get('time')}")

        elif anchor.get("type") == "activity":
            if anchor_day == change_day and anchor.get("slot") != change.get("slot"):
                anchor_start = anchor_time_min
                anchor_dur = int(anchor.get("duration_min") or 90)
                anchor_end = anchor_start + anchor_dur
                # Check overlap
                if change_start < anchor_end and change_end > anchor_start:
                    conflicts.append({
                        "type": "overlap",
                        "description": (
                            f"Overlaps with '{anchor.get('label')}' "
                            f"({anchor.get('time')} for {anchor_dur} min)"
                        )
                    })
                    safe_alternatives.append(f"Move to after {anchor_end // 60:02d}:{anchor_end % 60:02d} on Day {change_day}")

    # Slot-capacity check: verify activity duration fits within the requested time slot window
    _slot_windows = {
        "morning":   (9 * 60,  12 * 60),   # 09:00 - 12:00 (180 min)
        "afternoon": (12 * 60, 17 * 60),   # 12:00 - 17:00 (300 min)
        "evening":   (17 * 60, 21 * 60),   # 17:00 - 21:00 (240 min)
    }
    slot = change.get("slot", "").lower()
    if slot in _slot_windows:
        slot_start, slot_end = _slot_windows[slot]
        # Use slot_start if activity starts before the slot opens
        effective_start = max(change_start, slot_start)
        effective_end = effective_start + change_dur
        if effective_end > slot_end:
            overtime = effective_end - slot_end
            avail = slot_end - slot_start
            conflicts.append({
                "type": "slot_capacity",
                "description": (
                    f"Activity ({change_dur} min) exceeds the {slot} slot window by {overtime} min "
                    f"(slot has {avail} min available, {slot_start // 60:02d}:00–{slot_end // 60:02d}:00)"
                )
            })
            safe_alternatives.append(
                f"Shorten activity to fit within {slot} slot ({avail} min available)"
            )
            # Suggest a neighboring slot with more room
            if slot == "morning":
                safe_alternatives.append("Move to afternoon slot (12:00–17:00, 300 min available)")
            elif slot in ("afternoon", "evening"):
                safe_alternatives.append("Split across two days or choose a shorter alternative")

    if not safe_alternatives and not conflicts:
        safe_alternatives = ["Change looks safe to apply"]

    return json.dumps({
        "has_conflict": bool(conflicts),
        "conflicts": conflicts,
        "safe_alternatives": list(dict.fromkeys(safe_alternatives))[:3]
    })


@tool
def search_alternative(destination: str, slot: str, constraints: str, exclude_names: str = "[]") -> str:
    """
    Search for a different activity for a given time slot and constraints.
    Used when the user wants to SWAP an activity, not just reschedule.

    destination: city/region name
    slot: "morning", "afternoon", or "evening"
    constraints: JSON string with trip purpose, pack type, preferences
    exclude_names: JSON array of activity names already in the itinerary

    Returns JSON list of {name, description, duration_minutes, cost_estimate}.
    """
    try:
        ctx = json.loads(constraints) if constraints else {}
        excluded = json.loads(exclude_names) if exclude_names else []
    except Exception:
        ctx = {}
        excluded = []

    purpose = ctx.get("purpose", "family trip")
    pack = ctx.get("pack", "family")
    query = f"{destination} {slot} activities {purpose} {pack}"

    results = []

    tavily_key = os.getenv("TAVILY_API_KEY")
    if tavily_key:
        try:
            r = requests.post(
                "https://api.tavily.com/search",
                json={"api_key": tavily_key, "query": query, "max_results": 5, "search_depth": "basic"},
                timeout=12,
            )
            data = r.json() if r.ok else {}
            for item in data.get("results", []):
                results.append(f"{item.get('title','')}: {item.get('content','')[:200]}")
        except Exception:
            pass

    serp_key = os.getenv("SERPAPI_API_KEY")
    if not results and serp_key:
        try:
            r = requests.get(
                "https://serpapi.com/search",
                params={"engine": "google", "q": query, "hl": "en", "gl": "us", "api_key": serp_key},
                timeout=12,
            )
            data = r.json() if r.ok else {}
            for item in data.get("organic_results", []):
                results.append(f"{item.get('title','')}: {item.get('snippet','')[:200]}")
        except Exception:
            pass

    if not results:
        return json.dumps([{
            "name": f"Explore {destination}",
            "description": f"Free-form exploration of {destination} during {slot}",
            "duration_minutes": 90,
            "cost_estimate": "Free"
        }])

    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.3)
    prompt = (
        f"Based on these search results for {slot} activities in {destination} for a {pack} ({purpose}):\n\n"
        + "\n".join(results[:5])
        + f"\n\nExclude these: {excluded}\n\n"
        "Return a JSON array of 3 activity options, each with keys: "
        "name, description, duration_minutes (integer), cost_estimate (string). "
        "Return ONLY valid JSON array."
    )
    try:
        resp = llm.invoke(prompt)
        text = resp.content.strip()
        match = re.search(r"\[.*\]", text, re.DOTALL)
        if match:
            options = json.loads(match.group(0))
            return json.dumps(options[:3])
    except Exception:
        pass

    return json.dumps([{
        "name": f"Alternative {slot} activity",
        "description": f"Suitable {slot} activity in {destination}",
        "duration_minutes": 90,
        "cost_estimate": "Check website"
    }])


@tool
def apply_change(itinerary_json: str, validated_change_json: str) -> str:
    """
    Apply a pre-validated (conflict-free) change to the itinerary.
    Uses a single LLM call to apply the edit while preserving all other activities.

    itinerary_json: the current complete itinerary as JSON
    validated_change_json: describes exactly what to change:
      {day, slot, field, new_value, ...} or full activity replacement

    Returns the complete updated itinerary JSON string.
    """
    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0)
    prompt = (
        "You are applying a specific change to a travel itinerary.\n\n"
        f"CURRENT ITINERARY:\n{itinerary_json}\n\n"
        f"CHANGE TO APPLY:\n{validated_change_json}\n\n"
        "Apply ONLY this change. Keep all other activities exactly the same.\n"
        "If changing a start time, update downstream activity times in the same day to avoid overlaps.\n"
        "Return the COMPLETE updated itinerary as valid JSON with the SAME structure as the input."
    )
    try:
        resp = llm.invoke(prompt)
        text = resp.content.strip()
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            updated = json.loads(match.group(0))
            return json.dumps(updated)
    except Exception as e:
        logger.error(f"apply_change error: {e}")
    return itinerary_json  # fallback: return unchanged


# ---------------------------------------------------------------------------
# AGENT
# ---------------------------------------------------------------------------

_REFINE_AGENT = None


def _build_refine_agent():
    global _REFINE_AGENT
    if _REFINE_AGENT is not None:
        return _REFINE_AGENT

    if create_react_agent is None:
        raise RuntimeError("langgraph.prebuilt.create_react_agent not available")

    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0)
    tools = [analyze_itinerary, check_conflicts, search_alternative, apply_change]

    try:
        _REFINE_AGENT = create_react_agent(
            llm,
            tools=tools,
            state_modifier=_SYSTEM_PROMPT,
        )
    except TypeError:
        _REFINE_AGENT = create_react_agent(llm, tools=tools)

    return _REFINE_AGENT


def run_refine_agent(itinerary: Dict[str, Any], change_request: str) -> Dict[str, Any]:
    """
    Entry point for the refine_itinerary orchestrator tool.

    Args:
        itinerary: Current itinerary dict (from session["itinerary"])
        change_request: User's natural-language change request

    Returns:
        Dict with keys: status, updated_itinerary, summary, conflict (opt), options (opt)
    """
    agent = _build_refine_agent()

    user_content = (
        f"Current itinerary:\n{json.dumps(itinerary, indent=2, default=str)}\n\n"
        f"Change request: {change_request}"
    )

    try:
        result = agent.invoke(
            # HumanMessage — correct input type for tool-calling ReAct agents
            {"messages": [HumanMessage(content=user_content)]},
            config={"recursion_limit": 20},
        )
        messages = result.get("messages", [])

        # Find last AI message with valid status JSON
        for msg in reversed(messages):
            content = getattr(msg, "content", "") or ""
            if not content:
                continue
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                    if "status" in parsed:
                        return parsed
                except Exception:
                    pass

        logger.warning("RefineAgent did not return a valid JSON status response")
        return {
            "status": "error",
            "updated_itinerary": None,
            "summary": "Could not parse agent response; itinerary unchanged. Please try rephrasing your request."
        }

    except Exception as e:
        logger.error(f"RefineAgent invocation failed: {e}", exc_info=True)
        return {
            "status": "error",
            "updated_itinerary": None,
            "summary": f"Refinement agent encountered an error: {str(e)}"
        }
