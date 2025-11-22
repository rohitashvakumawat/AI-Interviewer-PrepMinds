# app.py - FastAPI entrypoint wiring everything up
import uuid
import json
from fastapi import FastAPI, UploadFile, File, Depends, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from db import get_session, engine, Base
from models import Session, Event, Transcript, Evaluation
from schemas import StartSessionRequest, StartSessionResponse, AnswerTextRequest, AnswerAudioResponse, EvaluationResponse
from orchestrator import decide_next_question, evaluate_conversation
from ai_providers import stt_transcribe_from_bytes
from loguru import logger
import asyncio

app = FastAPI(title="Interview Orchestrator Service")

# allow CORS from local demo frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Create DB tables on startup (for quick dev)
@app.on_event("startup")
async def on_startup():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database tables ensured.")

async def get_db() -> AsyncSession:
    async for s in get_session():
        yield s

@app.post("/v1/sessions", response_model=StartSessionResponse)
async def create_session(req: StartSessionRequest, db: AsyncSession = Depends(get_db)):
    session_id = str(uuid.uuid4())
    db_session = Session(id=session_id, user_id=req.user_id, role=req.role, seniority=req.seniority)
    db.add(db_session)
    await db.commit()
    await db.refresh(db_session)

    # initial question generation (simple initial prompt)
    convo_history = []
    first_q = {"action": "ask_next", "text": f"Tell me about yourself and your experience relevant to {req.role}.", "reason":"initial"}
    # record event
    ev = Event(session_id=session_id, event_type="question_asked", payload=first_q)
    db.add(ev)
    await db.commit()
    return StartSessionResponse(session_id=session_id, first_question=first_q)

@app.post("/v1/sessions/{session_id}/answer_text")
async def submit_answer_text(session_id: str, req: AnswerTextRequest, db: AsyncSession = Depends(get_db)):
    # validate session
    s = await db.get(Session, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    # store answer event
    ans_event = Event(session_id=session_id, event_type="answer_submitted", payload={"text": req.answer_text})
    db.add(ans_event)
    # also append transcript
    t = Transcript(session_id=session_id, speaker="candidate", text=req.answer_text)
    db.add(t)
    await db.commit()

    # Build conversation history (simple: read events)
    q = await db.execute(
        "SELECT event_type, payload FROM events WHERE session_id = :sid ORDER BY created_at",
        {"sid": session_id}
    )
    rows = q.fetchall()
    # naive conversion: collect q/a pairs for LLM
    history = []
    last_q = None
    for etype, payload in rows:
        try:
            p = payload
            if isinstance(p, str):
                p = json.loads(p)
        except Exception:
            p = payload
        if etype == "question_asked":
            last_q = p.get("text") if isinstance(p, dict) else p
        elif etype == "answer_submitted":
            if last_q:
                history.append({"q": last_q, "a": p.get("text") if isinstance(p, dict) else p})
                last_q = None

    # orchestrate next question via LLM
    decision = await decide_next_question(s.role, s.seniority, history, req.answer_text)

    # record next action as event (question_asked)
    next_event = Event(session_id=session_id, event_type="question_asked", payload=decision)
    db.add(next_event)
    await db.commit()
    return {"next": decision}

@app.post("/v1/sessions/{session_id}/answer_audio", response_model=AnswerAudioResponse)
async def submit_answer_audio(session_id: str, background_tasks: BackgroundTasks, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    s = await db.get(Session, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    contents = await file.read()
    # transcribe synchronously (blocking) — in prod push to queue
    stt = await stt_transcribe_from_bytes(contents, filename=file.filename)
    text = stt.get("text", "")

    # record events
    ans_event = Event(session_id=session_id, event_type="answer_submitted", payload={"text": text, "meta": stt.get("raw", {})})
    db.add(ans_event)
    t = Transcript(session_id=session_id, speaker="candidate", text=text)
    db.add(t)
    await db.commit()

    # Build naive history again and orchestrate
    q = await db.execute(
        "SELECT event_type, payload FROM events WHERE session_id = :sid ORDER BY created_at",
        {"sid": session_id}
    )
    rows = q.fetchall()
    history = []
    last_q = None
    for etype, payload in rows:
        try:
            p = payload
            if isinstance(p, str):
                p = json.loads(p)
        except Exception:
            p = payload
        if etype == "question_asked":
            last_q = p.get("text") if isinstance(p, dict) else p
        elif etype == "answer_submitted":
            if last_q:
                history.append({"q": last_q, "a": p.get("text") if isinstance(p, dict) else p})
                last_q = None

    decision = await decide_next_question(s.role, s.seniority, history, text)
    next_event = Event(session_id=session_id, event_type="question_asked", payload=decision)
    db.add(next_event)
    await db.commit()
    return AnswerAudioResponse(transcription=text, next=decision)

@app.post("/v1/sessions/{session_id}/finish", response_model=EvaluationResponse)
async def finish_session(session_id: str, db: AsyncSession = Depends(get_db)):
    s = await db.get(Session, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    # Build conversation_history from events (q/a pairs)
    q = await db.execute(
        "SELECT event_type, payload FROM events WHERE session_id = :sid ORDER BY created_at",
        {"sid": session_id}
    )
    rows = q.fetchall()
    history = []
    last_q = None
    for etype, payload in rows:
        try:
            p = payload
            if isinstance(p, str):
                p = json.loads(p)
        except Exception:
            p = payload
        if etype == "question_asked":
            last_q = p.get("text") if isinstance(p, dict) else p
        elif etype == "answer_submitted":
            if last_q:
                history.append({"q": last_q, "a": p.get("text") if isinstance(p, dict) else p})
                last_q = None

    # call evaluation orchestrator
    result = await evaluate_conversation(s.role, s.seniority, history)
    # persist evaluation
    ev = Evaluation(
        session_id=session_id,
        model_version=result.get("prompt_version", "unknown"),
        prompt_version=result.get("prompt_version", "unknown"),
        overall_score=(result.get("parsed") or {}).get("overall_score") if result.get("parsed") else None,
        scores=(result.get("parsed") or {}).get("scores"),
        strengths=(result.get("parsed") or {}).get("strengths"),
        improvements=(result.get("parsed") or {}).get("improvements"),
        model_answers=(result.get("parsed") or {}).get("model_answers"),
        raw_output=result.get("raw")
    )
    db.add(ev)
    # set session finished
    s.status = "finished"
    await db.commit()
    return EvaluationResponse(parsed=result.get("parsed"), raw=result.get("raw"), prompt_version=result.get("prompt_version"))