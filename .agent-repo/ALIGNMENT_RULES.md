# Alignment Rules

## Non-Negotiable Rules

- Keep backend logic, rendered itinerary output, and UI consumers aligned.
- Treat API shape changes as end-to-end changes across backend and all active clients.
- Treat itinerary schema changes as end-to-end changes across schema, renderer, API payloads, and UIs.
- Prefer fixing orchestration or state-transition bugs at the root instead of patching symptoms in a UI.

## Shared Contract Areas

- Chat response payload shape from `api_server.py`
- Presence or absence of structured itinerary data in API responses
- Itinerary component registry structure
- Hotel selection and refinement state flags
- Rendered markdown versus structured itinerary data

## High-Risk Areas

- Hotel selection and refinement flow
- Any code that assumes `state["itinerary"]` exists
- Drift between `api_server.py`, `streamlit_UI/`, and `frontend/`
- Renames of itinerary fields or component registry fields

## Validation Expectations

- Syntax validation: `python3 -m py_compile api_server.py run.py core/*.py agents/*.py tools/*.py`
- Backend smoke: run `python api_server.py` and verify `/health`
- Streamlit smoke: `streamlit run streamlit_UI/app.py`
- Frontend smoke: verify backend URL and API contract

## Test Discipline

- Add or update tests when changing orchestration, agent routing, response payloads, or itinerary schemas.
- Do not claim API/UI alignment without checking all consumers.

## Documentation Discipline

- Keep operational docs aligned with the code that actually runs.
- Prefer updating shared context in `./.agent-repo/` instead of duplicating guidance across multiple folders.
