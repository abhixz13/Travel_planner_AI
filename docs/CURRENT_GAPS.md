# Current Gaps

This document tracks known implementation gaps and contract mismatches in the current repository state.

It is intentionally outside `./.agent-repo/` so it can evolve as a live project-status artifact rather than canonical architecture guidance.

## Current Priority Gaps

- Hotel selection currently skips the dedicated activities research step and can jump straight into full-itinerary composition.
- The API does not reliably return a structured itinerary object even though the Streamlit and React clients expect one.
- The backend raises at startup when `OPENAI_API_KEY` is missing, which prevents degraded-mode health checks.
- The React frontend defaults to backend port `8001` while the API runs on `8000`.
- Transport options are registered one at a time into a single `transport` slot, so only the last option survives in component state.
- Automated coverage for orchestrator, agents, tools, and backend API is effectively absent.

## Confirmed Details

### 1. Hotel Selection Flow Gap

The current flow marks hotel selection as complete inside `agents/refinement_agent.py`, then `core/orchestrator.py` routes directly to composition instead of the activities research node.

Impact:

- activity research can be skipped
- final itinerary quality is reduced
- staged workflow intent is broken

## 2. API To UI Contract Gap

`api_server.py` only returns `itinerary` if the state already contains that field.

Current composer behavior renders markdown but does not reliably persist a structured itinerary payload for API consumers.

Impact:

- Streamlit may not receive structured itinerary data
- React itinerary panel may remain empty
- chat output and UI-side itinerary state drift apart

## 3. Startup Robustness Gap

The backend currently validates `OPENAI_API_KEY` during module import and raises immediately if it is missing.

Impact:

- health endpoints cannot come up without full LLM credentials
- local smoke checks are harder than necessary
- deployment diagnostics are weaker

## 4. Frontend Port Mismatch

The React frontend service layer points to `http://localhost:8001` by default while the backend runs on `8000`.

Impact:

- local frontend fails unless environment overrides are set
- docs and runtime behavior are inconsistent

## 5. Transport State Loss

Multiple transport options are generated, but the component registry stores transport in a single slot rather than preserving the full set.

Impact:

- downstream refinement or display logic cannot inspect the full comparison set from component state

## 6. Missing Tests

The main test files for orchestrator, agents, tools, and backend are empty in the current repo state.

Impact:

- regressions in routing or API contracts are not caught automatically
- architectural changes remain high-risk

## Validation Status

- `python3 -m py_compile api_server.py run.py core/*.py agents/*.py tools/*.py` passed
- `python3 -m pytest -q` could not run because `pytest` is not installed in the current environment

## Recommended Repair Order

1. Fix hotel-selection handoff so activities research runs in the intended staged flow.
2. Make the backend return a structured itinerary payload consistently.
3. Align frontend backend-port defaults with the actual API runtime.
4. Improve backend startup behavior so health endpoints can run without full LLM readiness.
5. Preserve full transport-option state in structured component storage.
6. Add tests around orchestration, API contract shape, and itinerary payload generation.
