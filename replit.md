# AI Travel Planner

## Overview
An AI-powered travel planning assistant with a React/Vite frontend and FastAPI Python backend. Uses OpenAI (GPT-4o-mini), Tavily, and SerpAPI for intelligent trip planning with web search capabilities.

## Architecture
- **Frontend**: React 18 + Vite (port 5000), Tailwind CSS, Radix UI, Framer Motion
- **Backend**: FastAPI + Uvicorn (port 8000), LangChain/LangGraph agent orchestration
- **API Communication**: Vite dev server proxies `/api/*` and `/health` to backend

## Project Structure
```
frontend/           React/Vite frontend
  src/
    components/     App.jsx (main entry)
    pages/          Home.jsx, Login.jsx
    services/       travelService.js (API client)
  vite.config.js    Dev server + proxy config
api_server.py       FastAPI server (chat + refine endpoints)
core/               Orchestration layer
  orchestrator.py   LangGraph workflow (staged research)
  router_policy.py  Routing logic between workflow stages
  state.py          GraphState definition
  conversation_manager.py
  component_schemas.py   Pydantic models for itinerary
  itinerary_renderer.py  Jinja2 rendering
agents/             AI agent modules
  clarification_agent.py    Extract trip info from conversation
  destination_discovery_agent.py  Search & suggest destinations
  travel_options_agent.py   Find transport options
  accommodation_agent.py    Find hotels/stays
  activities_agent.py       Find activities
  plan_composer_agent.py    Generate structured itinerary
  refinement_agent.py       Handle user modifications
templates/          Jinja2 templates for itinerary rendering
```

## Workflow Stages
1. **Extract Info** → Clarification agent gathers trip details
2. **Discover** → Destination discovery (if no specific destination)
3. **Research Travel** → Find transport options
4. **Research Stays** → Find accommodation options
5. **Research Activities** → Find activities
6. **Compose** → Generate structured itinerary
7. **Refine** → User modifications (hotel selection, time changes, activity swaps)

## Environment Variables (Replit Secrets)
- `OPENAI_API_KEY` — Required for AI features
- `SERPAPI_API_KEY` — Google search for destinations/activities
- `TAVILY_API_KEY` — Web search for travel research

## Running
Two workflows configured:
- **Backend API**: `uvicorn api_server:app --host 0.0.0.0 --port 8000`
- **Start application**: `cd frontend && npm run dev` (port 5000, webview)

## Key Design Decisions
- Frontend uses relative URLs for API calls (Vite proxy handles routing)
- Backend reads API keys from Replit Secrets (not .env files)
- Clarification agent skips re-extraction when full itinerary exists
- Refinement agent uses LLM to apply itinerary modifications
- Destination search uses batch LLM extraction instead of per-result calls
- Previously shown destinations are excluded when user asks for more options
