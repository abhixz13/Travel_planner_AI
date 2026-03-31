# agents/orchestrator_tools.py
"""
5 orchestrator tools for the OrchestratorAgent.

Tools communicate with the OrchestratorAgent's session via a ContextVar
(_session_ctx) set in OrchestratorAgent.chat() — they never carry the session
in their parameters.

Tools:
  extract_trip_info      → parse user messages, return structured trip fields
  search_destinations    → suggest concrete destinations for vague hints
  run_research           → parallel travel + accommodation + activities research
  compose_itinerary      → structured itinerary generation (Stage 1 or Stage 2)
  refine_itinerary       → conflict-aware itinerary modification
"""
from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import ContextVar
from typing import Any, Dict, List, Optional

from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Shared ContextVar — set by OrchestratorAgent.chat() before each turn
# ---------------------------------------------------------------------------

_session_ctx: ContextVar[Dict[str, Any]] = ContextVar("session", default={})


def get_session() -> Dict[str, Any]:
    return _session_ctx.get()


# ---------------------------------------------------------------------------
# TOOL 1: extract_trip_info
# ---------------------------------------------------------------------------


@tool
def extract_trip_info(recent_messages: str, existing_info: str = "{}") -> str:
    """
    Extract trip details from the user's recent messages.

    recent_messages: last 1-3 user messages concatenated (plain text)
    existing_info: JSON string of fields already extracted in previous turns

    Returns JSON:
    {
      "extracted": {origin, destination, departure_date, return_date,
                    trip_purpose, travel_pack, num_adults, kids_ages,
                    duration_days, destination_hint},
      "status": "complete" | "incomplete",
      "missing": ["field", ...],
      "confirmation_card": "markdown string (only when status=complete)"
    }
    """
    try:
        existing = json.loads(existing_info) if existing_info else {}
    except Exception:
        existing = {}

    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0)

    prompt = f"""Extract travel planning information from the user's messages.

EXISTING INFO (already extracted):
{json.dumps(existing, indent=2)}

USER MESSAGES:
{recent_messages}

Extract or UPDATE these fields (merge with existing, user's latest message takes priority):
- origin: departure city/location (e.g. "Seattle, WA")
- destination: specific city/place, or null if vague/unknown
- destination_hint: vague hint if no specific destination (e.g. "beach somewhere warm")
- departure_date: departure date string (e.g. "June 15, 2025")
- return_date: return date string
- duration_days: number (integer)
- trip_purpose: what they want to do (e.g. "family vacation with toddler")
- travel_pack: who is traveling (e.g. "family of 3", "couple", "solo")
- num_adults: integer number of adults
- kids_ages: string description of children ages (e.g. "2-year-old toddler")

REQUIRED fields to be "complete": origin, departure_date, return_date, trip_purpose, travel_pack
(destination OR destination_hint is OK — user may want suggestions)

Return ONLY valid JSON:
{{
  "extracted": {{...all fields, null for truly unknown...}},
  "status": "complete" | "incomplete",
  "missing": ["list of missing required field names"],
  "next_question": "single friendly question to ask for the first missing field (only when incomplete)"
}}"""

    try:
        resp = llm.invoke(prompt)
        text = resp.content.strip()
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            result = json.loads(match.group(0))
        else:
            result = {"extracted": existing, "status": "incomplete",
                      "missing": ["origin"], "next_question": "Where will you be traveling from?"}
    except Exception as e:
        logger.error(f"extract_trip_info LLM error: {e}")
        result = {"extracted": existing, "status": "incomplete",
                  "missing": ["origin"], "next_question": "Where will you be traveling from?"}

    extracted = result.get("extracted", {})

    # Persist into session
    session = get_session()
    if session:
        session["trip_info"] = {**session.get("trip_info", {}), **{k: v for k, v in extracted.items() if v is not None}}

    # Build confirmation card when complete
    if result.get("status") == "complete":
        ex = extracted
        dest_display = ex.get("destination") or ex.get("destination_hint") or "TBD"
        card = (
            "```\n"
            "╔══════════════════════════════════════════╗\n"
            "║           ✈  TRIP SUMMARY                ║\n"
            "╠══════════════════════════════════════════╣\n"
            f"║  From:        {(ex.get('origin') or 'TBD'):<28}║\n"
            f"║  To:          {dest_display:<28}║\n"
            f"║  Departure:   {(ex.get('departure_date') or 'TBD'):<28}║\n"
            f"║  Return:      {(ex.get('return_date') or 'TBD'):<28}║\n"
            f"║  Travelers:   {(ex.get('travel_pack') or 'TBD'):<28}║\n"
            f"║  Purpose:     {(ex.get('trip_purpose') or 'TBD'):<28}║\n"
            "╚══════════════════════════════════════════╝\n"
            "```"
        )
        result["confirmation_card"] = card

    return json.dumps(result)


# ---------------------------------------------------------------------------
# TOOL 2: search_destinations
# ---------------------------------------------------------------------------


@tool
def search_destinations(hint: str, trip_context: str, excluded: str = "[]") -> str:
    """
    Search for 3-5 concrete destination suggestions that match a vague hint.

    hint: vague destination request (e.g. "beach somewhere warm", "mountains near us")
    trip_context: JSON string with origin, purpose, travel_pack, dates
    excluded: JSON array of destination names already shown to avoid repetition

    Returns JSON list of {name, description, why_good_fit}.
    """
    try:
        ctx = json.loads(trip_context) if trip_context else {}
        excluded_list = json.loads(excluded) if excluded else []
    except Exception:
        ctx = {}
        excluded_list = []

    # Persist excluded list to session
    session = get_session()
    if session and excluded_list:
        shown = session.setdefault("shown_destinations", [])
        for d in excluded_list:
            if d not in shown:
                shown.append(d)

    from agents.destination_discovery_agent import _search_destinations, _batch_extract_destinations

    purpose = ctx.get('trip_purpose') or ctx.get('purpose', '')
    query = f"{hint} destination for {ctx.get('travel_pack','family')} from {ctx.get('origin','')} {purpose}"
    try:
        raw = _search_destinations(query, ctx, excluded=excluded_list)
        if raw:
            destinations = raw
        else:
            destinations = []
    except Exception as e:
        logger.error(f"search_destinations error: {e}")
        destinations = []

    # Fallback: use LLM if search failed
    if not destinations:
        llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.5)
        resp = llm.invoke(
            f"Suggest 4 specific travel destinations matching: '{hint}' "
            f"for {ctx.get('travel_pack','family')} from {ctx.get('origin','')}. "
            f"Exclude: {excluded_list}. "
            "Return JSON array of {name, description, why_good_fit}."
        )
        try:
            match = re.search(r"\[.*\]", resp.content, re.DOTALL)
            if match:
                destinations = json.loads(match.group(0))
        except Exception:
            destinations = [{"name": "Popular Destination", "description": hint, "why_good_fit": "Matches your request"}]

    # Track shown destinations
    if session:
        shown = session.setdefault("shown_destinations", [])
        for d in destinations:
            name = d.get("name", "")
            if name and name not in shown:
                shown.append(name)

    return json.dumps(destinations[:5])


# ---------------------------------------------------------------------------
# TOOL 3: run_research
# ---------------------------------------------------------------------------


@tool
def run_research(
    origin: str,
    destination: str,
    departure_date: str,
    return_date: str,
    purpose: str,
    pack: str,
    refinement_note: str = "",
) -> str:
    """
    Run travel options, accommodation, and activities research IN PARALLEL.

    Returns JSON:
    {
      "travel":        {recommendations: str, sources: list},
      "accommodation": {recommendations: str, sources: list},
      "activities":    {recommendations: str, sources: list}
    }

    refinement_note: optional constraint for accommodation (e.g. "cheaper hotels near beach")
    """
    from agents.travel_options_agent import find_travel_options
    from agents.accommodation_agent import find_accommodation
    from agents.activities_agent import find_activities

    # Build a minimal GraphState-compatible dict each agent can read
    def _make_state(refinement: str = "") -> Dict[str, Any]:
        base = {
            "messages": [],
            "extracted_info": {
                "origin": origin,
                "destination": destination,
                "departure_date": departure_date,
                "return_date": return_date,
                "trip_purpose": purpose,
                "travel_pack": pack,
                "num_adults": 2,
                "kids_ages": "",
                "destination_hint": "",
                "duration_days": _calc_duration(departure_date, return_date),
            },
            "current_plan": {},
            "tool_results": {},
            "ui_flags": {},
            "refinement_criteria": {},
            "itinerary_components": {
                "metadata": {}, "accommodation": None, "transport": None, "days": {}
            },
            "conversation_context": {},
        }
        if refinement:
            base["refinement_criteria"]["accommodation"] = {"user_request": refinement}
        return base

    def _calc_duration(dep: str, ret: str) -> int:
        try:
            from datetime import datetime
            for fmt in ("%B %d, %Y", "%Y-%m-%d", "%b %d, %Y", "%m/%d/%Y"):
                try:
                    d1 = datetime.strptime(dep.strip(), fmt)
                    d2 = datetime.strptime(ret.strip(), fmt)
                    return max(1, (d2 - d1).days)
                except ValueError:
                    pass
        except Exception:
            pass
        return 3  # safe default

    results: Dict[str, Any] = {}

    def _run_travel():
        s = _make_state()
        r = find_travel_options(s)
        return "travel", r or s.get("tool_results", {}).get("travel") or {"recommendations": "", "sources": []}

    def _run_accommodation():
        s = _make_state(refinement_note)
        r = find_accommodation(s)
        return "accommodation", r or s.get("tool_results", {}).get("stays") or {"recommendations": "", "sources": []}

    def _run_activities():
        s = _make_state()
        r = find_activities(s)
        return "activities", r or s.get("tool_results", {}).get("activities") or {"recommendations": "", "sources": []}

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {
            executor.submit(_run_travel): "travel",
            executor.submit(_run_accommodation): "accommodation",
            executor.submit(_run_activities): "activities",
        }
        for future in as_completed(futures):
            try:
                key, val = future.result()
                # Normalise: accommodation agent returns {"stays": {...}} or {"travel": {...}}
                if isinstance(val, dict):
                    if key == "accommodation" and "stays" in val:
                        val = val["stays"]
                    elif key == "travel" and "travel" in val:
                        val = val["travel"]
                    elif key == "activities" and "activities" in val:
                        val = val["activities"]
                results[key] = val if isinstance(val, dict) else {"recommendations": str(val), "sources": []}
            except Exception as e:
                key = futures[future]
                logger.error(f"run_research parallel error for {key}: {e}", exc_info=True)
                results[key] = {"recommendations": f"Research failed: {e}", "sources": []}

    # Fill missing keys
    for k in ("travel", "accommodation", "activities"):
        results.setdefault(k, {"recommendations": "", "sources": []})

    # Persist into session
    session = get_session()
    if session:
        session["research"] = results

    return json.dumps(results)


# ---------------------------------------------------------------------------
# TOOL 4: compose_itinerary
# ---------------------------------------------------------------------------


@tool
def compose_itinerary(trip_info: str, research: str, hotel_index: int = -1) -> str:
    """
    Generate a structured itinerary.

    hotel_index = -1 → Stage 1: transport options + 3 hotel choices (no daily activities).
    hotel_index 0/1/2 → Stage 2: full day-by-day itinerary using the selected hotel.

    trip_info: JSON with origin, destination, departure_date, return_date, purpose, pack, duration_days
    research:  JSON from run_research: {travel, accommodation, activities}

    Returns JSON:
    {
      "itinerary_components": {...},
      "display_message": "markdown string to show the user"
    }
    """
    from agents.plan_composer_agent import (
        _build_structured_prompt,
        _generate_with_retries,
        _register_structured_components,
        _gather_trip_facts,
    )
    from core.itinerary_renderer import render_itinerary
    from core.component_schemas import StructuredItinerary

    try:
        trip = json.loads(trip_info) if isinstance(trip_info, str) else trip_info
        res = json.loads(research) if isinstance(research, str) else research
    except Exception as e:
        return json.dumps({"error": f"Invalid JSON input: {e}", "display_message": "Error reading trip info."})

    session = get_session()
    hotel_selected = hotel_index >= 0

    # Build a GraphState-compatible dict for _gather_trip_facts and _build_structured_prompt
    state: Dict[str, Any] = {
        "messages": [],
        "extracted_info": {
            "origin": trip.get("origin", ""),
            "destination": trip.get("destination", ""),
            "destination_hint": trip.get("destination_hint", ""),
            "departure_date": trip.get("departure_date", ""),
            "return_date": trip.get("return_date", ""),
            "trip_purpose": trip.get("purpose", trip.get("trip_purpose", "")),
            "travel_pack": trip.get("pack", trip.get("travel_pack", "")),
            "duration_days": trip.get("duration_days", 3),
        },
        "current_plan": {
            "summary": {
                "origin": trip.get("origin", ""),
                "destination": trip.get("destination", ""),
                "duration_days": trip.get("duration_days", 3),
                "purpose": trip.get("purpose", trip.get("trip_purpose", "")),
                "pack": trip.get("pack", trip.get("travel_pack", "")),
                "dates": {
                    "departure": trip.get("departure_date", ""),
                    "return": trip.get("return_date", ""),
                },
            },
            "travel": res.get("travel"),
            "stays": res.get("accommodation"),
            "activities": res.get("activities"),
        },
        "itinerary_components": {
            "metadata": {},
            "accommodation": None,
            "transport": None,
            "days": {},
        },
        "ui_flags": {},
        "tool_results": {},
        "refinement_criteria": {},
        "conversation_context": {},
    }

    # If hotel_index >= 0, pick the specific hotel by index from Stage 1 results.
    # _pre_selected_hotel: plain dict used to override itinerary_components after generation.
    # _stage1_selected_option: raw AccommodationOption dict from Stage 1 structured data,
    #   used to patch itinerary_obj.accommodation_options before rendering + session storage.
    _pre_selected_hotel: Dict[str, Any] = {}
    _stage1_selected_option: Optional[Dict[str, Any]] = None
    if hotel_selected and session:
        session_itinerary = session.get("itinerary") or {}
        # Use the StructuredItinerary-format data stored by Stage 1
        structured = session_itinerary.get("structured") or {}
        accommodation_options = structured.get("accommodation_options") or []
        if accommodation_options:
            idx = min(hotel_index, len(accommodation_options) - 1)
            chosen = accommodation_options[idx]
            logger.info("Stage 2: user selected hotel_index=%d → %s", hotel_index, chosen.get("name", "?"))
            _stage1_selected_option = chosen  # Full AccommodationOption dict for schema patching
            _pre_selected_hotel = {
                "name": chosen.get("name", ""),
                "description": chosen.get("description", ""),
                "price_per_night": chosen.get("price_per_night", 0),
                "features": chosen.get("features", []),
                "location": chosen.get("location", ""),
                "alternatives": [],
                "selected": True,
            }
        else:
            # Fallback: component registry format
            components = session_itinerary.get("itinerary_components") or {}
            accommodation = components.get("accommodation") or {}
            all_options = [accommodation] + (accommodation.get("alternatives") or [])
            idx = min(hotel_index, len(all_options) - 1)
            chosen = all_options[idx]
            clean = {k: v for k, v in chosen.items()
                     if k not in ("alternatives", "selected", "component_id", "component_type", "registered_at")}
            _pre_selected_hotel = {**clean, "selected": True, "alternatives": []}

    try:
        facts, travel_r, stays_r, acts_r = _gather_trip_facts(state)
    except Exception as e:
        logger.error(f"compose_itinerary _gather_trip_facts error: {e}")
        return json.dumps({"error": str(e), "display_message": "Error gathering trip facts."})

    full_research = {
        "trip": facts,
        "travel": travel_r,
        "stays": stays_r,
        "activities": acts_r,
    }

    # For Stage 2, inject selected hotel hint into research so LLM knows which hotel to use
    if hotel_selected and _pre_selected_hotel:
        full_research["SELECTED_HOTEL"] = (
            f"The user has ALREADY chosen their hotel. "
            f"Use ONLY this hotel as the primary accommodation: "
            f"{_pre_selected_hotel.get('name')} — "
            f"{_pre_selected_hotel.get('description', '')}. "
            f"Price: {_pre_selected_hotel.get('price_range', '')}. "
            f"Do NOT suggest alternative hotels; set accommodation_options to contain just this one."
        )

    prompt = _build_structured_prompt(facts, full_research, hotel_selected=hotel_selected)

    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.5, max_tokens=5000)

    try:
        itinerary_obj: StructuredItinerary = _generate_with_retries(llm, prompt, max_retries=2)
    except Exception as e:
        logger.error(f"compose_itinerary generation error: {e}", exc_info=True)
        return json.dumps({"error": str(e), "display_message": "Failed to generate itinerary. Please try again."})

    # Safety: force days empty in Stage 1
    if not hotel_selected and itinerary_obj.days:
        logger.warning(f"LLM generated {len(itinerary_obj.days)} days in Stage 1 — clearing.")
        d = itinerary_obj.model_dump()
        d["days"] = []
        itinerary_obj = StructuredItinerary.model_validate(d)

    # Stage 2: patch itinerary_obj so the selected hotel is at accommodation_options[0].
    # This ensures render_itinerary() and session["itinerary"]["structured"] both reflect
    # the user's actual hotel choice rather than whatever the LLM happened to put first.
    if hotel_selected and _stage1_selected_option:
        try:
            d = itinerary_obj.model_dump()
            existing = d.get("accommodation_options") or []
            # Put the Stage 1 selected option first; fill remaining slots with whatever LLM gave
            others = [o for o in existing if o.get("name") != _stage1_selected_option.get("name")]
            merged = [_stage1_selected_option] + others
            # StructuredItinerary requires exactly 3 accommodation_options
            while len(merged) < 3:
                merged.append(_stage1_selected_option)
            d["accommodation_options"] = merged[:3]
            itinerary_obj = StructuredItinerary.model_validate(d)
            logger.info("Stage 2: itinerary_obj.accommodation_options[0] overridden with %s",
                        _stage1_selected_option.get("name", "?"))
        except Exception as patch_err:
            logger.warning("Could not patch itinerary_obj accommodation (non-fatal): %s", patch_err)

    # Stage 2 enforcement: ensure departure_day, return_day, budget_summary are present
    if hotel_selected and itinerary_obj.days:
        d = itinerary_obj.model_dump()
        changed = False

        meta = d.get("metadata", {})
        nights = meta.get("duration_days", len(d.get("days", [])))
        hotels = d.get("accommodation_options", [{}])
        hotel_price = hotels[0].get("price_per_night", 0) if hotels else 0
        dep_date = meta.get("departure_date", "")
        ret_date = meta.get("return_date", "")

        if not d.get("departure_day"):
            d["departure_day"] = {
                "date": dep_date or "Departure day",
                "home_to_airport_time": "7:00 AM",
                "flight_departure": "Check your booking for departure time",
                "flight_arrival": "Check your booking for arrival time",
                "flight_duration": "",
                "hotel_check_in": f"Check-in at {hotels[0].get('name', 'your hotel')} — typically 3:00 PM",
                "first_dinner": None,
                "notes": "Allow extra time for check-in and transit from airport.",
            }
            changed = True

        if not d.get("return_day"):
            d["return_day"] = {
                "date": ret_date or "Return day",
                "hotel_checkout": "11:00 AM",
                "last_breakfast": None,
                "airport_transfer": "Allow ~90 min transfer time to airport",
                "flight_departure": "Check your booking for return departure time",
                "flight_arrival": "Check your booking for arrival time",
                "flight_duration": "",
                "notes": "Pack the night before for an easy morning checkout.",
            }
            changed = True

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

        # Fill missing day.date values from metadata.departure_date
        from datetime import datetime as _dt2, timedelta as _td2
        meta_dep = dep_date
        dep_dt2 = None
        for fmt in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%m/%d/%Y"):
            try:
                dep_dt2 = _dt2.strptime(meta_dep, fmt)
                break
            except Exception:
                continue
        for day_d in d.get("days", []):
            if not day_d.get("date") and dep_dt2 is not None:
                offset = (day_d.get("day_number", 1) - 1)
                cal = dep_dt2 + _td2(days=offset)
                day_d["date"] = cal.strftime("%A, %B ") + str(cal.day)
                changed = True

        if changed:
            try:
                itinerary_obj = StructuredItinerary.model_validate(d)
                logger.info("Stage 2: padded departure_day/return_day/budget_summary")
            except Exception as pad_err:
                logger.warning("Could not pad journey fields (non-fatal): %s", pad_err)

    # Register components into the state dict
    _register_structured_components(state, itinerary_obj)

    # Stage 2: deterministically override accommodation component in registry too.
    # _register_structured_components puts itinerary_obj.accommodation_options[0] as primary;
    # after our patch above that is the selected hotel, but override explicitly for safety.
    if hotel_selected and _pre_selected_hotel:
        state["itinerary_components"]["accommodation"] = {
            **_pre_selected_hotel,
            "component_type": "accommodation",
        }
        logger.info("Stage 2: itinerary_components accommodation overridden with: %s",
                    _pre_selected_hotel.get("name", "?"))

    components = state["itinerary_components"]

    # Render markdown
    try:
        display_message = render_itinerary(itinerary_obj)
    except Exception as e:
        logger.error(f"render_itinerary error: {e}")
        display_message = "Your itinerary has been generated. Please continue the conversation for details."

    result = {
        "itinerary_components": components,
        "display_message": display_message,
    }

    # Persist into session — store BOTH component registry AND structured form
    if session is not None:
        session["itinerary"] = {
            "itinerary_components": components,
            # StructuredItinerary dict — used by RefineAgent for conflict analysis
            "structured": itinerary_obj.model_dump(),
        }

    return json.dumps(result, default=str)


# ---------------------------------------------------------------------------
# TOOL 5: refine_itinerary
# ---------------------------------------------------------------------------


@tool
def refine_itinerary(change_request: str, current_itinerary: str = "") -> str:
    """
    Intelligently apply a modification to the current itinerary.

    Reads the current itinerary from session context by default. An explicit
    current_itinerary JSON string may be provided to override the session value.
    Detects schedule conflicts BEFORE applying changes. If a conflict is found,
    returns options for the user to choose from rather than applying blindly.

    change_request: user's natural-language modification request
    current_itinerary: (optional) JSON string of the itinerary to modify;
                       if empty, the itinerary is read from the active session.

    Returns JSON:
    {
      "status": "applied" | "conflict_detected" | "needs_search" | "error",
      "updated_itinerary": dict | null,
      "summary": "what changed or what the conflict is",
      "conflict": "description (only when conflict_detected)",
      "options": ["option A", "option B"] (only when conflict_detected)
    }
    """
    from agents.refine_agent import run_refine_agent

    session = get_session()
    if not session and not current_itinerary:
        return json.dumps({
            "status": "error",
            "updated_itinerary": None,
            "summary": "No active session found and no itinerary provided."
        })

    # Resolve itinerary: explicit param > session structured > session raw
    if current_itinerary:
        try:
            itinerary_for_refine = json.loads(current_itinerary)
        except Exception as e:
            return json.dumps({
                "status": "error",
                "updated_itinerary": None,
                "summary": f"Could not parse provided itinerary JSON: {e}"
            })
        session_itinerary = session.get("itinerary") or {} if session else {}
    else:
        session_itinerary = session.get("itinerary") if session else {}
        session_itinerary = session_itinerary or {}
        if not session_itinerary:
            return json.dumps({
                "status": "error",
                "updated_itinerary": None,
                "summary": "No itinerary found in session to refine."
            })
        # Prefer the StructuredItinerary format — RefineAgent's analyze_itinerary
        # expects transport_options/days as lists (StructuredItinerary format)
        itinerary_for_refine = session_itinerary.get("structured") or session_itinerary

    result = run_refine_agent(itinerary_for_refine, change_request)

    # Persist updated itinerary if applied
    if result.get("status") == "applied" and result.get("updated_itinerary"):
        updated = result["updated_itinerary"]
        if isinstance(updated, str):
            try:
                updated = json.loads(updated)
            except Exception:
                updated = itinerary_for_refine
        # Rebuild itinerary_components from updated structured itinerary to keep
        # component registry in sync with refined content
        updated_components = session_itinerary.get("itinerary_components") or {}
        try:
            from agents.plan_composer_agent import _register_structured_components
            from core.component_schemas import StructuredItinerary as _SI
            refined_obj = _SI.model_validate(updated)
            comp_state: Dict[str, Any] = {
                "itinerary_components": {"metadata": {}, "accommodation": None, "transport": None, "days": {}}
            }
            _register_structured_components(comp_state, refined_obj)
            updated_components = comp_state["itinerary_components"]
        except Exception as comp_err:
            logger.warning("Could not rebuild itinerary_components after refinement: %s", comp_err)

        session["itinerary"] = {
            **session_itinerary,
            "structured": updated,
            "itinerary_components": updated_components,
        }

    return json.dumps(result, default=str)
