# Agent Design Document

## Purpose

This document describes how agents are designed to operate in this repository, what responsibilities each layer owns, and what future agents must preserve when making changes.

The goal is to keep orchestration, API behavior, itinerary generation, and UI consumers aligned as one system.

## Design Principles

- Use staged orchestration instead of one-shot itinerary generation.
- Keep shared state explicit and inspectable.
- Separate research, composition, and refinement responsibilities.
- Use structured schemas where possible for itinerary data.
- Treat API contracts and UI expectations as part of the agent system design.
- Prefer root-cause fixes in routing, state, or contracts over UI-only workarounds.

## Framework Choice

- Primary agent orchestration framework: LangGraph
- LLM integration layer: LangChain with `langchain-openai`
- Structured validation layer: Pydantic

This project is not designed around PydanticAI. Pydantic is a schema and validation layer here, not the agent runtime.

## System Architecture

### 1. Entry Layer

- `api_server.py` is the active API entrypoint.
- `run.py` is the CLI-style interactive entrypoint.

These entrypoints hand off user input into the shared conversation state and orchestration graph.

### 2. State Layer

Primary shared state lives in `core/state.py` and includes:

- `messages`
- `extracted_info`
- `current_plan`
- `tool_results`
- `ui_flags`
- `refinement_criteria`
- `itinerary_components`
- `conversation_context`

This state is the contract between routing, research, composition, and refinement.

### 3. Orchestration Layer

`core/orchestrator.py` defines the LangGraph workflow.

Core responsibilities:

- accept the current graph state
- route to the next node
- run staged research nodes
- compose itinerary output
- support post-itinerary refinement

### 4. Routing Layer

`core/router_policy.py` decides what happens next after extraction.

Expected staged flow:

1. Clarification
2. Destination discovery if destination is missing
3. Travel research
4. Stay research
5. Activity research
6. Itinerary composition
7. Refinement and finalization

Routing changes are high-risk because they affect all downstream agent behavior.

### 5. Specialized Agent Layer

The repository currently splits responsibilities across focused agents:

- `clarification_agent.py`
  Extracts trip facts and handles confirmation flow.
- `destination_discovery_agent.py`
  Helps users discover destinations when none is provided.
- `travel_options_agent.py`
  Researches transport options.
- `accommodation_agent.py`
  Researches hotel and stay options.
- `activities_agent.py`
  Researches activities and attractions.
- `plan_composer_agent.py`
  Converts gathered research into structured itinerary output.
- `refinement_agent.py`
  Handles selections and itinerary modifications after presentation.

### 6. Structured Output Layer

`core/component_schemas.py` defines the structured itinerary model.

This layer exists to:

- make itinerary generation less fragile
- validate generated content
- support downstream rendering and UI consumption
- make refinement operations targetable

### 7. Rendering Layer

`core/itinerary_renderer.py` and `templates/itinerary.jinja2` render itinerary data into markdown for conversation output.

This is distinct from structured itinerary data. Agents must keep markdown rendering and structured data aligned.

### 8. UI Consumer Layer

The system has three consumers:

- `streamlit_UI/`
- `frontend/`
- `web-ui/`

All three depend on backend behavior, but not always in the same way. Any contract change must be checked against all active consumers.

## Shared Contracts To Preserve

### State Contracts

- `current_plan` must remain usable by research and composition stages.
- `ui_flags` must accurately represent staged progress and user selections.
- `itinerary_components` must remain usable for refinement and selection logic.

### API Contracts

- `/api/chat` response shape
- `/api/refine` response shape
- structured itinerary presence or absence in responses
- backend port and runtime assumptions

### Schema Contracts

- Pydantic itinerary models
- rendered markdown expectations
- UI assumptions about itinerary field names

## Design Constraints

- The backend API is expected on port `8000`.
- Streamlit is expected on port `8501`.
- The active API implementation is `api_server.py`, not `backend/app/main.py`.
- This repo currently has limited automated coverage, so system-wide changes require careful validation.

## Known Sensitive Areas

- hotel selection and handoff into the next research/composition stage
- any logic that assumes `state["itinerary"]` exists
- itinerary schema changes that are not propagated to all consumers
- divergence between rendered markdown and structured itinerary payloads
- component registry changes that break refinement logic

## Required Change Discipline

When modifying the agent system:

1. Identify which layer is being changed.
2. Identify which state fields and contracts are affected.
3. Check the API response impact.
4. Check the UI impact for Streamlit and React.
5. Update shared docs in `./.agent-repo/` if the design intent changes.

## Validation Expectations

- `python3 -m py_compile api_server.py run.py core/*.py agents/*.py tools/*.py`
- backend smoke check against `/health`
- UI smoke checks for any changed contract or itinerary shape

## Guidance For Future Agents

- Always load the shared agent repo before making architectural changes.
- Treat `./.agent-repo/` as the canonical design source.
- Do not introduce competing architecture descriptions in `.Agents/` or `.claude/`.
- If agent behavior changes, update this document as part of the same change.
