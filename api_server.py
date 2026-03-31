"""
FastAPI server for Travel Planner backend.
Provides REST API endpoints for the frontend.
"""

# CRITICAL: Load environment variables BEFORE any other imports
import os
from pathlib import Path
from dotenv import load_dotenv

env_path = Path(__file__).parent / ".env"
load_dotenv(dotenv_path=env_path, override=False)

api_key = os.getenv("OPENAI_API_KEY", "")
if not api_key:
    import sys
    print(
        "WARNING: OPENAI_API_KEY is not set. "
        "Add it as a Replit Secret named OPENAI_API_KEY to enable AI features.",
        file=sys.stderr,
    )

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware

from core.logging_config import configure_logging
from core.orchestrator_agent import OrchestratorAgent, new_session

os.environ.setdefault("LANGCHAIN_TRACING_V2", "false")
configure_logging()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)

logger = logging.getLogger(__name__)
logger.info("✓ OPENAI_API_KEY loaded (prefix: %s...)", api_key[:20] if api_key else "MISSING")

# Logs directory
logs_dir = Path("/app/logs" if os.path.exists("/app") else "logs")
logs_dir.mkdir(exist_ok=True)

monitoring_handler = logging.FileHandler(logs_dir / "user_interactions.log")
monitoring_handler.setLevel(logging.INFO)
monitoring_handler.setFormatter(
    logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
)
interaction_logger = logging.getLogger("user_interactions")
interaction_logger.setLevel(logging.INFO)
interaction_logger.addHandler(monitoring_handler)
interaction_logger.addHandler(logging.StreamHandler())


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------


class UserInteractionMonitoringMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.time()
        client_host = request.client.host if request.client else "unknown"
        method, path = request.method, request.url.path
        interaction_logger.info(">>> INCOMING | %s %s | Client: %s", method, path, client_host)

        request_body = None
        if method == "POST" and path == "/api/chat":
            try:
                body_bytes = await request.body()
                request_body = json.loads(body_bytes.decode())
                conv_id = request_body.get("conversation_id", "new")
                msg_preview = request_body.get("message", "")[:100]
                interaction_logger.info("    Chat | ConvID: %s | Msg: %s...", conv_id, msg_preview)

                async def receive():
                    return {"type": "http.request", "body": body_bytes}
                request._receive = receive
            except Exception as e:
                interaction_logger.warning("    Could not parse body: %s", e)

        try:
            response = await call_next(request)
            elapsed = time.time() - start
            interaction_logger.info("<<< RESPONSE | %s %s | %d | %.3fs", method, path, response.status_code, elapsed)
            response.headers["X-Process-Time"] = str(elapsed)
            return response
        except Exception as e:
            interaction_logger.error("!!! ERROR | %s %s | %s | %.3fs", method, path, e, time.time() - start)
            raise


# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Travel Planner API",
    description="AI-powered travel planning assistant",
    version="2.0.0",
)
app.add_middleware(UserInteractionMonitoringMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Singleton agent (stateless)
_agent = OrchestratorAgent()

# In-memory conversation store: conv_id → session dict
conversations: Dict[str, Any] = {}


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[str] = None


class ChatResponse(BaseModel):
    conversation_id: str
    message: str
    metadata: Optional[Dict[str, Any]] = None
    itinerary: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "travel-planner-api",
        "version": "2.0.0",
        "active_conversations": len(conversations),
    }


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    logger.info(
        "Chat request: conv=%s msg=%s...",
        request.conversation_id,
        request.message[:60],
    )
    try:
        conv_id = request.conversation_id or str(uuid.uuid4())

        if conv_id not in conversations:
            conversations[conv_id] = new_session()

        session = conversations[conv_id]

        # Run agent in a thread (it's synchronous / blocks on LLM calls)
        loop = asyncio.get_event_loop()
        session = await loop.run_in_executor(None, _agent.chat, request.message, session)
        conversations[conv_id] = session

        last_ai = OrchestratorAgent.last_response(session)

        return ChatResponse(
            conversation_id=conv_id,
            message=last_ai,
            metadata={},
            itinerary=session.get("itinerary") or None,
        )

    except Exception as e:
        logger.error("Error in /api/chat: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error processing request: {e}")


@app.get("/")
async def root():
    return {"service": "Travel Planner API", "version": "2.0.0", "docs": "/docs"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api_server:app", host="0.0.0.0", port=8000, reload=True)
