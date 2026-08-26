import os
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .access import build_context, AccessDenied
from .agent import run_agent
from .data_loader import structured_store
from .insights import generate_insights
from . import tools_impl

app = FastAPI(title="ParcelPilot Support Agent")

# in-memory session store: session_id -> {"ctx":..., "history": [...]}
_SESSIONS: Dict[str, Dict[str, Any]] = {}


class StartSessionRequest(BaseModel):
    role: str  # "customer" | "internal_support" | "internal_manager"
    account_id: Optional[str] = None


class ChatRequest(BaseModel):
    session_id: str
    message: str


class ConfirmRequest(BaseModel):
    session_id: str
    confirmation_id: str


@app.post("/api/session/start")
def start_session(req: StartSessionRequest):
    try:
        ctx = build_context(req.role, req.account_id)
    except AccessDenied as e:
        raise HTTPException(status_code=403, detail=str(e))
    session_id = os.urandom(8).hex()
    _SESSIONS[session_id] = {"ctx": ctx, "history": []}
    return {
        "session_id": session_id,
        "role": ctx.role,
        "account_id": ctx.account_id,
        "display_name": ctx.display_name,
    }


@app.get("/api/accounts")
def list_accounts():
    """For the demo login screen only -- lets you pick which customer to log in as."""
    return [
        {"account_id": a["account_id"], "account_name": a["account_name"], "plan": a["plan"]}
        for a in structured_store.all_accounts()
    ]


@app.post("/api/chat")
def chat(req: ChatRequest):
    session = _SESSIONS.get(req.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found. Please start a new session.")
    ctx = session["ctx"]
    try:
        result = run_agent(ctx, req.session_id, session["history"], req.message)
    except AccessDenied as e:
        raise HTTPException(status_code=403, detail=str(e))
    session["history"] = result["history"]
    return {
        "reply": result["reply"],
        "trace": result["trace"],
        "pending_action": result["pending_action"],
    }


@app.post("/api/actions/confirm")
def confirm_action(req: ConfirmRequest):
    if req.session_id not in _SESSIONS:
        raise HTTPException(status_code=404, detail="Session not found.")
    result = tools_impl.confirm_action(req.confirmation_id, req.session_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/api/actions/cancel")
def cancel_action(req: ConfirmRequest):
    if req.session_id not in _SESSIONS:
        raise HTTPException(status_code=404, detail="Session not found.")
    return tools_impl.cancel_action(req.confirmation_id, req.session_id)


@app.get("/api/insights")
def insights(session_id: str):
    session = _SESSIONS.get(session_id)
    if not session or not session["ctx"].is_internal:
        raise HTTPException(status_code=403, detail="Insights are only available to internal staff sessions.")
    return generate_insights()


@app.get("/api/actions/log")
def actions_log(session_id: str):
    session = _SESSIONS.get(session_id)
    if not session or not session["ctx"].is_internal:
        raise HTTPException(status_code=403, detail="Only available to internal staff sessions.")
    return tools_impl.get_actions_log()


@app.get("/api/health")
def health():
    return {"status": "ok"}


# ---- Serve the frontend (single-service deploy) ----
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "frontend")
if os.path.isdir(FRONTEND_DIR):
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

    @app.get("/")
    def index():
        return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))
