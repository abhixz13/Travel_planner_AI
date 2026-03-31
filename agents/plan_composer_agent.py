# agents/plan_composer_agent.py
"""
AI-driven Plan Composer - Generates structured itinerary components.
Uses Pydantic structured output for reliable, validated data.
"""

from __future__ import annotations
from typing import Dict, Any, Tuple
import logging
import json
from pydantic import ValidationError

from core.state import GraphState
from core.conversation_manager import handle_ai_output
from core.component_registry import register_component
from core.context_tracker import update_context
from core.component_schemas import (
    StructuredItinerary,
    validate_itinerary,
    itinerary_to_dict
)
from core.itinerary_renderer import render_itinerary
from langchain_openai import ChatOpenAI

logger = logging.getLogger(__name__)

MAX_RETRIES = 2  # Retry up to 2 times on validation errors


def _gather_trip_facts(state: GraphState) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """Collect trip facts and research results."""
    plan: Dict[str, Any] = state.get("current_plan") or {}
    ex: Dict[str, Any] = state.get("extracted_info") or {}

    # Defensive: ensure plan is dict
    if not isinstance(plan, dict):
        plan = {}

    # Get summary safely
    summary_raw = plan.get("summary")
    plan_summary: Dict[str, Any] = summary_raw if isinstance(summary_raw, dict) else {}

    # Get dates safely
    dates_raw = plan_summary.get("dates")
    dates_block = dates_raw if isinstance(dates_raw, dict) else {}

    dep = dates_block.get("departure") if dates_block else None
    ret = dates_block.get("return") if dates_block else None
    dur = dates_block.get("duration_days") if dates_block else None

    facts = {
        "origin": plan_summary.get("origin") or ex.get("origin") or "",
        "destination": plan_summary.get("destination") or ex.get("destination") or "",
        "destination_hint": ex.get("destination_hint") or "",
        "duration_days": plan_summary.get("duration_days") or ex.get("duration_days") or dur or 2,
        "purpose": plan_summary.get("purpose") or ex.get("trip_purpose") or "",
        "pack": plan_summary.get("pack") or ex.get("travel_pack") or "",
        "dates": {
            "departure": dep or ex.get("departure_date") or "",
            "return": ret or ex.get("return_date") or "",
        },
    }

    def _extract_research(name: str) -> Dict[str, Any]:
        raw = plan.get(name)
        block = raw if isinstance(raw, dict) else {}
        recommendations = str(block.get("recommendations", "") or block.get("summary", "") or "").strip()
        sources_raw = block.get("sources") or block.get("results")
        sources = []
        if isinstance(sources_raw, list):
            for item in sources_raw:
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url", "") or "").strip()
                if not url:
                    continue
                title = str(item.get("title", "") or "").strip() or "Link"
                sources.append({"title": title, "url": url})
                if len(sources) >= 4:
                    break
        return {"recommendations": recommendations, "sources": sources}

    travel = _extract_research("travel")
    stays = _extract_research("stays")
    acts = _extract_research("activities")

    logger.debug(
        "Composer gathered: destination=%s, duration=%s days, travel_sources=%d, stay_sources=%d, activity_sources=%d",
        facts.get("destination") or facts.get("destination_hint"),
        facts.get("duration_days"),
        len(travel["sources"]),
        len(stays["sources"]),
        len(acts["sources"]),
    )

    return facts, travel, stays, acts


def _register_structured_components(state: GraphState, itinerary: StructuredItinerary) -> None:
    """
    Register all components from the structured itinerary.
    Supports both the new 5-slot schedule and the legacy 3-slot structure.
    """
    logger.debug("Registering structured components...")

    # Initialize component storage
    if "itinerary_components" not in state:
        state["itinerary_components"] = {
            "metadata": {},
            "accommodation": None,
            "transport": None,
            "days": {},
            "departure_day": None,
            "return_day": None,
            "budget_summary": None,
        }

    # Register metadata
    state["itinerary_components"]["metadata"] = itinerary_to_dict(itinerary.metadata)

    # Register departure / return days
    if itinerary.departure_day:
        state["itinerary_components"]["departure_day"] = itinerary_to_dict(itinerary.departure_day)
    if itinerary.return_day:
        state["itinerary_components"]["return_day"] = itinerary_to_dict(itinerary.return_day)
    if itinerary.budget_summary:
        state["itinerary_components"]["budget_summary"] = itinerary_to_dict(itinerary.budget_summary)

    # Register transport options
    for idx, transport_opt in enumerate(itinerary.transport_options):
        register_component(
            state,
            component_data={
                **itinerary_to_dict(transport_opt),
                "option_index": idx,
                "is_primary": (idx == 0),
            },
            component_type="transport"
        )
    logger.debug(f"Registered {len(itinerary.transport_options)} transport options")

    # Register accommodation options
    primary_hotel = itinerary.accommodation_options[0]
    alternatives = [itinerary_to_dict(h) for h in itinerary.accommodation_options[1:]]
    register_component(
        state,
        component_data={
            **itinerary_to_dict(primary_hotel),
            "alternatives": alternatives,
            "selected": False,
        },
        component_type="accommodation"
    )
    logger.debug(f"Registered accommodation: {primary_hotel.name} (+ {len(alternatives)} alternatives)")

    # Register daily activities — prefer new 5-slot schedule, fall back to legacy 3-slot
    for day in itinerary.days:
        day_num = day.day_number

        if day.schedule is not None:
            # New 5-slot structure using MealSlot containers
            sched = day.schedule

            def _reg_meal_slot(slot_name: str, meal_slot):
                """Extract and register the content of a MealSlot."""
                if meal_slot is None:
                    return
                if meal_slot.restaurant is not None:
                    register_component(state, itinerary_to_dict(meal_slot.restaurant),
                                       "restaurant", day_num, slot_name)
                elif meal_slot.activity is not None:
                    register_component(state, itinerary_to_dict(meal_slot.activity),
                                       "activity", day_num, slot_name)

            _reg_meal_slot("breakfast", sched.breakfast)
            if sched.morning_activity is not None:
                register_component(state, itinerary_to_dict(sched.morning_activity),
                                   "activity", day_num, "morning_activity")
            _reg_meal_slot("lunch", sched.lunch)
            if sched.afternoon_activity is not None:
                register_component(state, itinerary_to_dict(sched.afternoon_activity),
                                   "activity", day_num, "afternoon_activity")
            _reg_meal_slot("evening", sched.evening)
        else:
            # Legacy 3-slot fallback
            def _reg_legacy_slot(slot, slot_name: str):
                if slot is None:
                    return
                if slot.activity:
                    register_component(state, itinerary_to_dict(slot.activity), "activity", day_num, slot_name)
                elif slot.restaurant:
                    register_component(state, itinerary_to_dict(slot.restaurant), "restaurant", day_num, slot_name)

            _reg_legacy_slot(day.morning, "morning")
            _reg_legacy_slot(day.afternoon, "afternoon")
            _reg_legacy_slot(day.evening, "evening")

        logger.debug(f"Registered Day {day_num} - {day.theme}")

    logger.info(
        "✓ Registered all components: %d hotels, %d activity days, departure_day=%s, return_day=%s",
        len(itinerary.accommodation_options),
        len(itinerary.days),
        itinerary.departure_day is not None,
        itinerary.return_day is not None,
    )


def _build_structured_prompt(facts: Dict[str, Any], research: Dict[str, Any], hotel_selected: bool = False) -> str:
    """Build the prompt for structured output generation."""
    dest = facts.get("destination") or facts.get("destination_hint") or "your destination"
    duration = facts.get("duration_days", 2)
    purpose = facts.get("purpose", "family activities")
    pack = facts.get("pack", "family")

    # Stage 1: Just options (no hotel selected yet)
    if not hotel_selected:
        prompt = f"""
Create transport options and accommodation choices for a {pack} trip to {dest}.

**IMPORTANT: Generate ONLY transport and hotel options. Do NOT create daily activities yet.**
The user needs to select a hotel first before we plan day-by-day activities.

**APPLY COMMON SENSE - THIS IS CRITICAL:**
Trip purpose: {purpose}
Travel party: {pack}

Use human judgment when creating recommendations:
- If traveling with toddlers/infants: Prioritize shorter travel times, avoid long car rides, include nap time considerations
- If traveling with young children: Consider entertainment needs, frequent breaks
- If traveling with seniors/elderly: Choose accessible options, moderate pace
- If purpose mentions accessibility needs: Ensure all options are wheelchair accessible
- Match recommendations to the travelers' actual capabilities and comfort

**TRANSPORTATION — REQUIRED: AT LEAST 2 OPTIONS:**
Compare flying vs driving (or train if applicable). For each option include mode, duration_minutes,
cost_per_person, total_cost_estimate, cost_notes, pros_cons, and set recommended=true on the best
option for the travel party. Do NOT generate only 1 transport option.

CRITICAL REQUIREMENTS:
1. Generate AT LEAST 2 transport options (mark the recommended one with recommended=true)
2. Generate EXACTLY 3 accommodation options with real names and prices
3. Set days = [] — DO NOT generate any daily activities; user must choose a hotel first
4. Include 3-5 general pro tips about this destination

TRIP DETAILS:
- Origin: {facts.get('origin', 'unspecified')}
- Destination: {dest}
- Duration: {duration} days
- Dates: {facts.get('dates', {}).get('departure')} to {facts.get('dates', {}).get('return')}
- Purpose: {purpose}
- Travel party: {pack}

RESEARCH DATA TO USE:
{json.dumps(research, indent=2)}

SPECIFIC REQUIREMENTS:
- Use actual hotel names, prices, and features from research
- **HANDLING COSTS:**
  - If exact cost found in research: Use it (e.g., "$129/night", "$450 per person")
  - If range in research: Use the range (e.g., "from $99", "$400-500")
  - If not in research: Use "Call for rates" or omit if no data available
  - DO NOT make up specific prices without research backing
- **CRITICAL**: For transport costs, provide BOTH:
  - cost_per_person: Per adult price (from research)
  - total_cost_estimate: Total for the entire family/group (from research)
  - cost_notes: Clear explanation (e.g., "for 2 adults, 1 toddler under 3")
- Make transport and hotel options actionable and well-researched
- Tailor recommendations to the specific travel party mentioned in purpose
"""
    else:
        # Stage 2: Full journey itinerary — departure day, activity days, return day, budget
        dep_date = facts.get('dates', {}).get('departure', '')
        ret_date = facts.get('dates', {}).get('return', '')
        prompt = f"""
Create a COMPLETE full-journey itinerary for a {pack} trip from {facts.get('origin', 'unspecified')} to {dest}.
The trip covers departure day through return day — every day of the journey from leaving home to returning.

**TRIP DETAILS:**
- Origin: {facts.get('origin', 'unspecified')}
- Destination: {dest}
- Departure date: {dep_date}
- Return date: {ret_date}
- Activity days: {duration} full days
- Purpose: {purpose}
- Travel party: {pack}

**APPLY COMMON SENSE:**
- Toddlers/infants: activities ≤ 90 min, include meal breaks, nap-friendly scheduling
- Young children: age-appropriate activities, kids menus at restaurants
- Seniors/elderly: accessible venues, moderate pace, rest time
- Match intensity to the actual travel party

=== DEPARTURE DAY (departure_day field) ===
Generate a `departure_day` object with:
- date: readable calendar date for {dep_date} (e.g. "Saturday, October 5")
- home_to_airport_time: what time to leave home for the airport (allow 2-3h before flight)
- flight_departure: flight info from origin (e.g. "10:00 AM from LAX Terminal 5")
- flight_arrival: arrival info at destination (e.g. "6:00 PM at NRT Terminal 2")
- flight_duration: total flight time
- hotel_check_in: check-in time and hotel name (e.g. "8:00 PM at [Hotel Name]")
- first_dinner: a Restaurant object — first dinner near the hotel after arrival
- notes: any useful tip for travel day

=== FULL ACTIVITY DAYS (days field) ===
Generate {duration} full activity days. For EACH day:
- day_number: 1 through {duration}
- date: calendar date (add day_number-1 days to {dep_date}), e.g. "Sunday, October 6"
- theme: catchy day theme
- day_type: "full_day"
- morning: null, afternoon: null, evening: null (leave these null — use schedule instead)
- schedule: a FullDaySchedule with the following 5 named fields.

  IMPORTANT — breakfast, lunch, and evening are MealSlot objects (each has an optional
  `restaurant` field and an optional `activity` field; populate only one per slot):
  * breakfast: {{ "restaurant": {{Restaurant object, meal_type="breakfast", time ~7:30-8:30 AM}} }}
  * morning_activity: Activity object directly — main morning experience ~9:30-11:30 AM
  * lunch: {{ "restaurant": {{Restaurant object, meal_type="lunch", time ~12:30-1:30 PM}} }}
  * afternoon_activity: Activity object directly — afternoon experience ~2:00-4:30 PM
  * evening: {{ "restaurant": {{Restaurant object, meal_type="dinner", time ~6:30-7:30 PM}} }}
    OR {{ "activity": {{Activity object, evening show/event, time ~7:00-9:00 PM}} }} if dinner not needed

=== RETURN DAY (return_day field) ===
Generate a `return_day` object with:
- date: readable calendar date for {ret_date}
- hotel_checkout: checkout time (typically 11:00 AM)
- last_breakfast: a Restaurant object — final breakfast near hotel before checkout
- airport_transfer: how/when to get to airport (e.g. "Taxi at 12:00 PM, ~40 min drive")
- flight_departure: return flight info (e.g. "3:00 PM from NRT Terminal 2")
- flight_arrival: arrival home info (e.g. "10:00 AM LAX next day")
- flight_duration: total return flight time
- notes: any useful tip for the return day

=== BUDGET SUMMARY (budget_summary field) ===
Calculate a `budget_summary` object:
- accommodation_total: price_per_night × {duration} nights (use selected hotel price)
- activity_cost_estimate: sum of adult entry fees for all activities × number of adults
- transport_cost_estimate: total flight or driving cost from research
- meals_cost_estimate: estimate total meal costs (~$20-40/person/meal × meals × people)
- grand_total_min: conservative total (accommodation + transport + low estimates)
- grand_total_max: high-end total
- currency: "USD"
- notes: brief notes about what is/isn't included

=== TRANSPORT & ACCOMMODATION ===
- Transport: Extract exact options from research. Set recommended=true on the best option.
- Accommodation: Generate EXACTLY 3 hotel options with real names and prices.
  The SELECTED_HOTEL in research (if present) must appear as accommodation_options[0].

=== PRO TIPS ===
Include 5-10 specific, practical pro tips for {pack} traveling to {dest}.
Surface these prominently — they should be specific and useful, not generic.

RESEARCH DATA:
{json.dumps(research, indent=2)}

REQUIREMENTS:
- All times must be specific (e.g., "09:30 AM", "2:00 PM")
- Use real names from research where possible; use reasonable estimates where not
- For costs: use research data where available; estimate otherwise (don't fabricate)
- For transport costs: cost_per_person (per adult) AND total_cost_estimate (entire group)
- Make the plan directly followable — a traveler should be able to follow it day by day
"""
    return prompt


def _generate_with_retries(llm: ChatOpenAI, prompt: str, max_retries: int = MAX_RETRIES) -> StructuredItinerary:
    """
    Generate structured itinerary with retry logic on validation errors.

    Args:
        llm: LLM instance
        prompt: Generation prompt
        max_retries: Maximum retry attempts

    Returns:
        Validated StructuredItinerary

    Raises:
        ValidationError: If all retries fail
    """
    last_error = None

    for attempt in range(max_retries + 1):
        try:
            logger.debug(f"Generation attempt {attempt + 1}/{max_retries + 1}")

            # Use structured output with Pydantic model
            structured_llm = llm.with_structured_output(StructuredItinerary)
            result = structured_llm.invoke(prompt)

            # Validate the result
            if isinstance(result, StructuredItinerary):
                logger.info(f"✓ Successfully generated structured itinerary on attempt {attempt + 1}")
                return result
            else:
                # Shouldn't happen with with_structured_output, but handle it
                validated = validate_itinerary(result)
                logger.info(f"✓ Successfully generated and validated itinerary on attempt {attempt + 1}")
                return validated

        except ValidationError as e:
            last_error = e
            logger.warning(f"Validation failed on attempt {attempt + 1}: {e}")

            if attempt < max_retries:
                # Add error feedback to prompt for retry
                error_msg = str(e)
                prompt += f"\n\nPREVIOUS ATTEMPT FAILED - Fix these validation errors:\n{error_msg}"
                logger.debug("Retrying with error feedback...")
            else:
                logger.error("All generation attempts failed")
                raise

        except Exception as e:
            logger.exception(f"Unexpected error on attempt {attempt + 1}")
            last_error = e
            if attempt >= max_retries:
                raise

    # Should not reach here
    raise last_error if last_error else RuntimeError("Generation failed")


def compose_itinerary(state: GraphState) -> GraphState:
    """
    Generate staged itinerary output based on what research has been completed.

    Stage 1: Travel only → Show travel options + ask for confirmation
    Stage 2: Travel + Stays → Show travel + hotels + ask for hotel selection
    Stage 3: All research → Generate full itinerary with daily activities
    """
    # Determine what research has been completed
    plan = state.get("current_plan", {}) or {}
    has_travel = bool(plan.get("travel"))
    has_stays = bool(plan.get("stays"))
    has_activities = bool(plan.get("activities"))

    logger.info(f"Composer stage check: travel={has_travel}, stays={has_stays}, activities={has_activities}")

    # Safety check: If no research at all, don't try to compose
    if not has_travel and not has_stays and not has_activities:
        logger.warning("Composer called with no research data - skipping")
        return state

    try:
        facts, travel, stays, acts = _gather_trip_facts(state)
    except Exception as e:
        logger.exception("Error in _gather_trip_facts")
        raise Exception(f"Failed in _gather_trip_facts: {str(e)}") from e

    try:
        research = {
            "trip": facts,
            "travel": travel,
            "stays": stays,
            "activities": acts,
        }
    except Exception as e:
        logger.exception("Error building research dict")
        raise Exception(f"Failed building research dict: {str(e)}") from e

    # Special handling for travel-only stage
    if has_travel and not has_stays and not has_activities:
        # Check if travel was already confirmed - if so, we tried stays and it failed
        ui_flags = state.get("ui_flags", {}) or {}
        travel_confirmed = ui_flags.get("travel_confirmed", False)

        if travel_confirmed:
            # Travel is confirmed but stays failed - this is an error state, not normal flow
            logger.warning("Composer: Stays research failed after travel confirmation - prompting user")

            error_msg = (
                "I'm having trouble finding accommodation options for this destination. "
                "This might be because the destination is very specific (like a park or attraction).\n\n"
                "Would you like me to:\n"
                "1. Search for hotels in the nearby city/area\n"
                "2. Skip hotel selection and proceed to activity planning\n"
                "3. Try a different destination\n\n"
                "Please let me know how you'd like to proceed!"
            )

            handle_ai_output(state, error_msg)
            return state

        logger.info("Composer: Travel-only stage - showing travel options and requesting confirmation")

        # Extract travel recommendations
        travel_text = travel.get("recommendations", "") if isinstance(travel, dict) else ""

        confirmation_msg = (
            f"## 🚗 Travel Options\n\n"
            f"{travel_text}\n\n"
            f"---\n\n"
            f"**Does this look good?**\n\n"
            f"Reply '**yes**' to proceed to accommodation search, or let me know if you'd like different travel options."
        )

        handle_ai_output(state, confirmation_msg)
        return state

    # Check if hotel has been selected
    try:
        components = state.get("itinerary_components") or {}
        if not isinstance(components, dict):
            components = {}
        hotel = components.get("accommodation") if isinstance(components, dict) else None
        if hotel is None or not isinstance(hotel, dict):
            hotel = {}
        hotel_selected = hotel.get("selected", False) if isinstance(hotel, dict) else False
        logger.debug(f"Composer stage check: hotel_selected={hotel_selected}, components type={type(components)}, hotel type={type(hotel)}")
    except Exception as e:
        logger.exception("Error checking hotel selection")
        raise Exception(f"Failed checking hotel selection: {str(e)}") from e

    # Build prompt based on stage
    try:
        if hotel_selected:
            logger.info("Composition stage: FULL ITINERARY - Generating complete day-by-day itinerary")
        else:
            logger.info("Composition stage: TRAVEL + HOTELS - Generating travel options + hotel choices")
            # IMPORTANT: When showing hotels, travel is implicitly confirmed
            # User has moved past travel and is now choosing hotels
            state.setdefault("ui_flags", {})["travel_confirmed"] = True
            logger.info("Set travel_confirmed=True (user is now choosing hotels)")

        prompt = _build_structured_prompt(facts, research, hotel_selected=hotel_selected)
    except Exception as e:
        logger.exception("Error building prompt")
        raise Exception(f"Failed building prompt: {str(e)}") from e

    # Initialize LLM with structured output support
    llm = ChatOpenAI(
        model="gpt-4o-mini",
        temperature=0.5,
        max_tokens=5000,
        request_timeout=90
    )

    logger.info("Composer generating structured itinerary...")

    try:
        # Generate with retry logic
        itinerary = _generate_with_retries(llm, prompt, max_retries=MAX_RETRIES)

        # SAFETY CHECK: If hotel not selected, force days to be empty
        if not hotel_selected and itinerary.days:
            logger.warning(f"LLM generated {len(itinerary.days)} days despite hotel not being selected. Forcing days to empty.")
            # Properly recreate the model with empty days
            itinerary_dict = itinerary.model_dump()
            itinerary_dict['days'] = []
            itinerary = StructuredItinerary.model_validate(itinerary_dict)

        # REORDER HOTELS: If hotel was selected, put the selected one first
        if hotel_selected and hotel and isinstance(hotel, dict):
            selected_hotel_name = hotel.get("name", "").strip()
            if selected_hotel_name and itinerary.accommodation_options:
                # Find the selected hotel in the accommodation_options
                selected_index = None
                for idx, h in enumerate(itinerary.accommodation_options):
                    if h.name.strip() == selected_hotel_name:
                        selected_index = idx
                        break

                # Reorder: move selected hotel to first position
                if selected_index is not None and selected_index > 0:
                    itinerary_dict = itinerary.model_dump()
                    hotel_list = itinerary_dict['accommodation_options']
                    selected = hotel_list.pop(selected_index)
                    hotel_list.insert(0, selected)
                    itinerary = StructuredItinerary.model_validate(itinerary_dict)
                    logger.info(f"Reordered hotels: moved '{selected_hotel_name}' to first position")

        # Stage 2 hardening: normalise day dates and pad missing journey fields
        if hotel_selected and itinerary.days:
            from datetime import datetime, timedelta
            d = itinerary.model_dump()
            changed = False

            # 1. Fill missing day dates from metadata.departure_date
            meta_dep = (d.get("metadata") or {}).get("departure_date", "")
            dep_dt = None
            for fmt in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%m/%d/%Y"):
                try:
                    dep_dt = datetime.strptime(meta_dep, fmt)
                    break
                except Exception:
                    continue
            for day_d in d.get("days", []):
                if not day_d.get("date") and dep_dt is not None:
                    offset = (day_d.get("day_number", 1) - 1)
                    cal = dep_dt + timedelta(days=offset)
                    day_d["date"] = cal.strftime("%A, %B ") + str(cal.day)
                    changed = True

            # 2. Pad departure_day, return_day, budget_summary if absent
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

            if changed:
                try:
                    itinerary = StructuredItinerary.model_validate(d)
                    logger.info("compose_itinerary: padded/normalised journey fields")
                except Exception as pad_err:
                    logger.warning("compose_itinerary: could not normalise journey fields (non-fatal): %s", pad_err)

        # Register all components
        _register_structured_components(state, itinerary)

        # IMPORTANT: Mark travel/stays as complete in current_plan when generated by composer
        # This is needed for stage detection to work correctly
        plan = state.setdefault("current_plan", {})

        # Mark travel as complete if generated
        if itinerary.transport_options and not plan.get("travel"):
            plan["travel"] = {
                "recommendations": f"Generated {len(itinerary.transport_options)} transport options",
                "sources": [],
                "_generated_by_composer": True
            }
            logger.info(f"Marked travel as complete in current_plan ({len(itinerary.transport_options)} options)")

        # Mark stays as complete if generated (but only when not hotel_selected)
        if not hotel_selected and itinerary.accommodation_options and not plan.get("stays"):
            plan["stays"] = {
                "recommendations": f"Generated {len(itinerary.accommodation_options)} hotel options",
                "sources": [],
                "_generated_by_composer": True
            }
            logger.info(f"Marked stays as complete in current_plan ({len(itinerary.accommodation_options)} hotels)")

        # Render to user-friendly markdown
        markdown_output = render_itinerary(itinerary)

        # Update context
        update_context(
            state,
            conversation_stage="plan_generated",
            current_topic="itinerary_review"
        )

        # Mark that itinerary has been presented
        state.setdefault("ui_flags", {})["itinerary_presented"] = True

        logger.info(f"✓ Itinerary generated and rendered: {len(markdown_output)} characters")

        # Show user the rendered markdown
        handle_ai_output(state, markdown_output)

    except ValidationError:
        logger.exception("Failed to generate valid itinerary after retries")
        error_msg = "I encountered an issue generating your itinerary. Let me try a simpler approach..."
        handle_ai_output(state, error_msg)

    except Exception:
        logger.exception("Unexpected error generating itinerary")
        error_msg = "I ran into an unexpected issue. Could you provide a bit more detail about what you're looking for?"
        handle_ai_output(state, error_msg)

    return state
