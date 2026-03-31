# Tech Stack

## Core Frameworks

- Orchestration framework: LangGraph
- LLM integration: LangChain + `langchain-openai`
- Research-agent implementation: LangGraph `create_react_agent`
- Validation and structured data: Pydantic
- API framework: FastAPI

## UI Surfaces

- Primary UI: Streamlit (`streamlit_UI/`)
- Secondary UI: React + Vite (`frontend/`)
- Simple fallback UI: static browser app (`web-ui/`)

## Schema And Rendering

- Structured itinerary models: `core/component_schemas.py`
- Markdown rendering: `core/itinerary_renderer.py`
- Template: `templates/itinerary.jinja2`

## Repo Reality

- This repo is LangGraph-based, not PydanticAI-based.
- Pydantic is used for request/response models and structured itinerary schemas.
- FastAPI models in `api_server.py` use Pydantic.
- Structured output generation in the composer uses Pydantic schemas with LLM structured output.
