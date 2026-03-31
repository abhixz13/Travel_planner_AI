# AI Travel Planner

## Overview
An AI-powered travel planning assistant with a React/Vite frontend and FastAPI Python backend. Uses OpenAI (GPT-4o-mini), Tavily, and SerpAPI for intelligent trip planning with web search capabilities.

## Architecture
- **Frontend**: React 18 + Vite (port 5000), Tailwind CSS, Radix UI, Framer Motion
- **Backend**: FastAPI + Uvicorn (port 8000), OrchestratorAgent (tool-calling, replaces LangGraph)
- **API Communication**: Vite dev server proxies `/api/*` and `/health` to backend

## Project Structure
```
frontend/           React/Vite frontend
  src/
    components/     App.jsx (main entry)
    pages/          Home.jsx, Login.jsx
    services/       travelService.js (API client - sendChatMessage only)
  vite.config.js    Dev server + proxy config
api_server.py       FastAPI server (POST /api/chat only)
core/
  orchestrator_agent.py  OrchestratorAgent class + new_session()
  component_schemas.py   Pydantic models for itinerary
  itinerary_renderer.py  Markdown rendering
  conversation_manager.py
  state.py               GraphState TypedDict (used by research agents)
agents/
  orchestrator_tools.py      5 @tool functions (extract_trip_info, search_destinations,
                              run_research, compose_itinerary, refine_itinerary)
  refine_agent.py            RefineAgent — conflict-aware inner ReAct agent
  clarification_agent.py     Trip info extraction (called by extract_trip_info tool)
  destination_discovery_agent.py  Destination search (called by search_destinations tool)
  travel_options_agent.py    Transport research (parallel in run_research tool)
  accommodation_agent.py     Hotel research (parallel in run_research tool)
  activities_agent.py        Activities research (parallel in run_research tool)
  plan_composer_agent.py     Structured itinerary generation (gpt-4o-mini)
templates/          Jinja2 templates for itinerary rendering
```

## Session State (5-key dict per conversation)
```python
{
  "messages": [],          # List[BaseMessage] — full conversation history
  "trip_info": {},         # Extracted: origin, destination, dates, purpose, pack
  "research": {},          # {travel: {}, accommodation: {}, activities: {}}
  "itinerary": {},         # itinerary_components from plan composer
  "shown_destinations": [] # deduplication list for destination suggestions
}
```

## Conversation Flow
1. **Greeting** → direct response, no tools
2. **Extract trip info** → `extract_trip_info` tool → confirmation card → user confirms
3. **Research** → `run_research` (parallel: travel + accommodation + activities)
4. **Show transport + hotels** → `compose_itinerary(hotel_index=-1)` → user picks 1/2/3
5. **Full itinerary** → `compose_itinerary(hotel_index=N)` → day-by-day plan
6. **Refinements** → `refine_itinerary` → conflict check → apply or present options
7. **Vague destination** → `search_destinations` → user picks → back to step 2

## Environment Variables (Replit Secrets)
- `OPENAI_API_KEY` — Required for all AI features
- `SERPAPI_API_KEY` — Google search for destinations/activities
- `TAVILY_API_KEY` — Web search for travel research

## Running
Two workflows configured:
- **Backend API**: `uvicorn api_server:app --host 0.0.0.0 --port 8000`
- **Start application**: `cd frontend && npm run dev` (port 5000, webview)

## Key Design Decisions
- **OrchestratorAgent** replaces LangGraph StateGraph + router_policy (no per-turn routing LLM call)
- **ContextVar** (`_session_ctx` in orchestrator_tools.py) lets tools read/write session without it appearing in tool signatures
- **Parallel research** via `ThreadPoolExecutor(max_workers=3)` in `run_research` tool
- **RefineAgent** (inner ReAct) detects schedule conflicts before applying changes
- **gpt-4o-mini** used throughout (plan composer downgraded from gpt-4o), temperature 0.5, max_tokens 3000
- All refinements go through `/api/chat` — no separate `/api/refine` endpoint
- Frontend uses relative URLs for API calls (Vite proxy handles routing)
- Backend reads API keys from Replit Secrets (not .env files)
