# core/orchestrator_agent.py
"""
OrchestratorAgent — single GPT-4o-mini tool-calling agent that coordinates the
full travel planning workflow.

Replaces the LangGraph StateGraph + router_policy architecture.
Session state is a plain 5-key dict; tools share it via a ContextVar set here
before each agent invocation.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from agents.orchestrator_tools import (
    _session_ctx,
    compose_itinerary,
    extract_trip_info,
    refine_itinerary,
    run_research,
    search_destinations,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SYSTEM PROMPT
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a friendly and expert AI travel planner. Help users plan their trips through an iterative, collaborative process. Every selection (transport, hotel, activities) can be revisited and changed until the user is satisfied and explicitly finalizes.

## CONVERSATION FLOW

### STEP 1 — GATHER TRIP INFO
When a user describes a trip, call extract_trip_info with their messages and any existing info.
- If status = "incomplete": ask for ONE missing field (use next_question from the result). Stop. Wait.
- If status = "complete": show the confirmation_card from the result. Ask "Does this look right?". Stop. Wait.
- If user wants to change trip details later (different dates, destination, etc.): call extract_trip_info again with the updated info. This resets the planning process.

### STEP 2 — RESEARCH & OPTIONS (after user confirms trip)
When user says yes/confirmed/looks good/proceed:
1. Call run_research with all trip parameters.
2. Call compose_itinerary(trip_info=<json>, research=<research_json>, hotel_index=-1).
3. Present the display_message (transport options + 3 numbered hotels).
4. Ask "Which hotel would you like? (1, 2, or 3) — or let me know if you'd like different options." Stop. Wait.

**ITERATIVE TRANSPORT & HOTEL SELECTION:**
- If user wants DIFFERENT transport options (e.g. "what about taking a train?", "I'd rather drive"):
  → Call run_research again with refinement_note describing the preference.
  → Call compose_itinerary(hotel_index=-1) again with the updated research.
  → Present the new options. Stop. Wait.
- If user wants DIFFERENT hotel options (e.g. "show me cheaper hotels", "something closer to the beach"):
  → Call run_research with refinement_note describing the accommodation preference.
  → Call compose_itinerary(hotel_index=-1) again with the updated research.
  → Present the new hotel options. Stop. Wait.
- Stay in this loop until user picks a hotel number.

### STEP 3 — FULL ITINERARY
When user picks hotel 1, 2, or 3 (or says "option 2", "the second one", etc.):
- Call compose_itinerary with hotel_index = (number - 1) (0-based).
- Present the display_message (full day-by-day plan).
- Ask "How does this look? Feel free to ask for any changes." Stop. Wait.

### STEP 4 — ITERATIVE REFINEMENTS
After the itinerary is shown, the user can request ANY number of changes. Each change is a refinement cycle:

**Activity changes** ("swap the afternoon on Day 2", "add a museum on Day 1 morning"):
  → Call refine_itinerary(change_request=<their request>).
  → If status = "applied": confirm what changed and show the update.
  → If status = "conflict_detected": show the conflict description and list the options. Ask user to choose. Stop. Wait.
  → If user chooses a resolution option: call refine_itinerary again with the chosen option.
  → If status = "error": explain the issue and ask user to rephrase.

**Hotel change** ("actually I want hotel 1", "switch to a different hotel"):
  → Call compose_itinerary with the new hotel_index (0-based). This regenerates the full itinerary with the new hotel.
  → Present the updated itinerary. Stop. Wait.

**Transport change** ("I changed my mind, let's fly instead of drive"):
  → Call refine_itinerary with the transport change request.
  → Present the update. Stop. Wait.

**Request entirely new options** ("show me completely different activities", "start over with hotels"):
  → Call run_research with refinement_note describing what the user wants different.
  → Call compose_itinerary(hotel_index=-1) to regenerate Stage 1 options.
  → Present new options. This restarts the hotel selection loop.

Keep iterating until the user says something like "looks perfect", "I'm happy with this", "finalize", "that's great".

### DESTINATION DISCOVERY
If user has no specific destination ("somewhere warm", "beach vacation", "surprise me"):
- Call search_destinations(hint=<their hint>, trip_context=<trip_info_json>).
- Present 3-5 options as a numbered list. Ask user to pick or share more preferences. Stop. Wait.
- If user doesn't like any: call search_destinations again with updated preferences. Repeat until user picks.
- Once user picks: treat it as confirmed destination, continue to STEP 1.

## IMPORTANT RULES
- Simple greetings ("hi", "hello"): respond warmly, no tools needed.
- NEVER generate a full itinerary (daily activities) before a hotel is selected.
- NEVER call run_research before user confirms trip details.
- ALWAYS use refine_itinerary for modifications to an existing itinerary — never edit manually.
- Hotel numbers in conversation are 1-based; compose_itinerary hotel_index is 0-based.
- When showing the confirmation card or itinerary, display the full markdown text exactly as returned.
- Be concise between steps. Let the content speak.
- After any change, always ask if the user wants to adjust anything else — keep the loop open.
"""

# ---------------------------------------------------------------------------
# Session factory
# ---------------------------------------------------------------------------


def new_session() -> Dict[str, Any]:
    """Create a fresh 5-key session dict."""
    return {
        "messages": [],        # List[BaseMessage]
        "trip_info": {},       # Extracted trip fields
        "research": {},        # {travel, accommodation, activities}
        "itinerary": {},       # itinerary_components
        "shown_destinations": [],  # deduplication list
    }


# ---------------------------------------------------------------------------
# OrchestratorAgent
# ---------------------------------------------------------------------------


class OrchestratorAgent:
    """
    Stateless agent instance. All per-conversation state lives in the session dict
    passed to each chat() call.
    """

    _TOOLS = [
        extract_trip_info,
        search_destinations,
        run_research,
        compose_itinerary,
        refine_itinerary,
    ]

    def __init__(self) -> None:
        self._llm = ChatOpenAI(
            model="gpt-4o-mini",
            temperature=0.3,
            max_tokens=2000,
        ).bind_tools(self._TOOLS)
        logger.info("OrchestratorAgent initialised with tools: %s",
                    [t.name for t in self._TOOLS])

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def chat(self, user_message: str, session: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process one user turn. Mutates and returns the session dict.

        Args:
            user_message: raw text from the user
            session: the per-conversation 5-key dict (will be mutated)

        Returns:
            Updated session dict (same object).
        """
        # Set ContextVar so tools can access session
        token = _session_ctx.set(session)
        try:
            session["messages"].append(HumanMessage(content=user_message))
            response = self._run_agent_loop(session)
            session["messages"].append(AIMessage(content=response))
            return session
        finally:
            _session_ctx.reset(token)

    # ------------------------------------------------------------------
    # Agent loop (tool-call → execute → re-invoke until text response)
    # ------------------------------------------------------------------

    def _run_agent_loop(self, session: Dict[str, Any]) -> str:
        """
        Run the tool-calling loop until the LLM produces a plain text response.
        Executes up to 10 tool-call rounds to prevent infinite loops.
        """
        messages: List[BaseMessage] = [
            SystemMessage(content=_SYSTEM_PROMPT),
            *session["messages"],
        ]

        max_rounds = 10
        for round_num in range(max_rounds):
            logger.debug("OrchestratorAgent round %d, messages=%d", round_num + 1, len(messages))

            response = self._llm.invoke(messages)

            # Plain text response — done
            if not self._has_tool_calls(response):
                return response.content or ""

            # Execute tool calls
            tool_results = self._execute_tool_calls(response)

            # Append assistant message + tool result messages
            messages.append(response)
            messages.extend(tool_results)

        logger.warning("OrchestratorAgent hit max rounds (%d) without a text response", max_rounds)
        return "I've finished processing your request. Please let me know if you need anything else."

    def _has_tool_calls(self, response: Any) -> bool:
        """Check whether the LLM response contains tool call requests."""
        tool_calls = getattr(response, "tool_calls", None)
        return bool(tool_calls)

    def _execute_tool_calls(self, response: Any) -> List[BaseMessage]:
        """Execute all tool calls in the response and return ToolMessage list."""
        from langchain_core.messages import ToolMessage

        tool_messages: List[BaseMessage] = []
        tool_calls = getattr(response, "tool_calls", []) or []

        tool_map = {t.name: t for t in self._TOOLS}

        for tc in tool_calls:
            tool_name = tc.get("name", "") if isinstance(tc, dict) else getattr(tc, "name", "")
            tool_id = tc.get("id", tool_name) if isinstance(tc, dict) else getattr(tc, "id", tool_name)
            args = tc.get("args", {}) if isinstance(tc, dict) else getattr(tc, "args", {})

            logger.info("Executing tool: %s | args keys: %s", tool_name, list(args.keys()))

            t = tool_map.get(tool_name)
            if t is None:
                content = json.dumps({"error": f"Unknown tool: {tool_name}"})
            else:
                try:
                    result = t.invoke(args)
                    content = result if isinstance(result, str) else json.dumps(result, default=str)
                except Exception as e:
                    logger.error("Tool %s raised: %s", tool_name, e, exc_info=True)
                    content = json.dumps({"error": str(e)})

            tool_messages.append(
                ToolMessage(content=content, tool_call_id=tool_id)
            )

        return tool_messages

    # ------------------------------------------------------------------
    # Utility: extract last AI text from session
    # ------------------------------------------------------------------

    @staticmethod
    def last_response(session: Dict[str, Any]) -> str:
        """Return the last AI message text from the session."""
        for msg in reversed(session.get("messages", [])):
            if isinstance(msg, AIMessage):
                return msg.content or ""
        return ""
