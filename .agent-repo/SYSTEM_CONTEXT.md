# System Context

## Active Runtime Entry Points

- Primary backend entrypoint: `api_server.py`
- CLI-style conversation entrypoint: `run.py`

Do not assume `backend/app/main.py` is the active backend. In the current repo state, the operational API lives in `api_server.py`.

## Core Orchestration

- Graph wiring: `core/orchestrator.py`
- Routing policy: `core/router_policy.py`
- Shared state: `core/state.py`
- Conversation helpers: `core/conversation_manager.py`

## Agents

- Clarification: `agents/clarification_agent.py`
- Destination discovery: `agents/destination_discovery_agent.py`
- Travel research: `agents/travel_options_agent.py`
- Accommodation research: `agents/accommodation_agent.py`
- Activities research: `agents/activities_agent.py`
- Composition: `agents/plan_composer_agent.py`
- Refinement: `agents/refinement_agent.py`

## Current Workflow Shape

Expected staged flow:

1. Clarification
2. Destination discovery if destination is missing
3. Travel research
4. Stay research
5. Activity research
6. Itinerary composition
7. Refinement and finalization

## API And UI Surfaces

- FastAPI service: `api_server.py`
- Streamlit app: `streamlit_UI/app.py`
- React client service layer: `frontend/src/services/travelService.js`
- Static web UI: `web-ui/app.js`

## Port Expectations

- Backend API: `8000`
- Streamlit UI: `8501`

Any agent changing these assumptions must update the relevant docs and clients in the same change.
