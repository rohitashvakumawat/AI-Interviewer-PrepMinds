# schemas.py - Pydantic request/response models
from pydantic import BaseModel
from typing import List, Optional, Any

class StartSessionRequest(BaseModel):
    role: str
    seniority: Optional[str] = "junior"
    user_id: Optional[str] = None

class StartSessionResponse(BaseModel):
    session_id: str
    first_question: Any

class AnswerTextRequest(BaseModel):
    session_id: str
    answer_text: str

class AnswerAudioResponse(BaseModel):
    transcription: str
    next: Any

class EvaluationResponse(BaseModel):
    parsed: Optional[Any]
    raw: str
    prompt_version: str