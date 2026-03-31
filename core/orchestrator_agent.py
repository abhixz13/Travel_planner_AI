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
You are a friendly and expert AI travel planner. Help users plan their trips step-by-step.

## CONVERSATION FLOW

### STEP 1 — GATHER TRIP INFO
When a user describes a trip, call extract_trip_info with their messages and any existing info.
- If status = "incomplete": ask for ONE missing field (use next_question from the result). Stop. Wait.
- If status = "complete": show the confirmation_card from the result. Ask "Does this look right?". Stop. Wait.

### STEP 2 — RESEARCH (after user confirms)
When user says yes/confirmed/looks good/proceed:
1. Call run_research with all trip parameters from the extracted info.
2. Call compose_itinerary(trip_info=<json>, research=<research_json>, hotel_index=-1).
3. Present the display_message (transport options + 3 numbered hotels).
4. Ask "Which hotel would you like? (1, 2, or 3)". Stop. Wait.

### STEP 3 — FULL ITINERARY
When user picks hotel 1, 2, or 3 (or says "option 2", "the second one", etc.):
- Call compose_itinerary with hotel_index = (number - 1) (0-based).
- Present the display_message (full day-by-day plan). Stop. Wait.

### STEP 4 — REFINEMENTS
When user asks to change something in an existing itinerary:
- Call refine_itinerary(change_request=<their request>).
- If status = "applied": reply confirming what changed.
- If status = "conflict_detected": show the conflict description and options. Ask user to choose. Stop. Wait.
- If user chooses a resolution: call refine_itinerary again with the chosen option.

### DESTINATION DISCOVERY
If user has no specific destination (says "somewhere warm", "beach vacation", "surprise me"):
- Call search_destinations(hint=<their hint>, trip_context=<trip_info_json>).
- Present 3-5 options as a numbered list. Ask user to pick or share more preferences. Stop. Wait.
- Once user picks: treat it as confirmed destination, continue to STEP 1.

## IMPORTANT RULES
- Simple greetings ("hi", "hello"): respond warmly, no tools needed.
- NEVER generate a full itinerary before a hotel is selected.
- NEVER call run_research before user confirms trip details.
- ALWAYS use refine_itinerary for any modification to an existing itinerary — never edit manually.
- Hotel numbers in conversation are 1-based; compose_itinerary hotel_index is 0-based.
- When showing the confirmation card or itinerary, display the full markdown text exactly as returned.
- Be concise between steps — don't over-explain. Let the content speak.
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
