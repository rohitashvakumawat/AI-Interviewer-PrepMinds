# models.py - DB models (SQLAlchemy)
from sqlalchemy import Column, Integer, String, DateTime, JSON, Text, ForeignKey, Boolean
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db import Base

class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True)  # uuid
    email = Column(String, unique=True, nullable=False)
    display_name = Column(String)
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now())

class Session(Base):
    __tablename__ = "sessions"
    id = Column(String, primary_key=True)  # uuid
    user_id = Column(String, ForeignKey("users.id"), nullable=True)
    role = Column(String, nullable=False)
    seniority = Column(String, nullable=False, default="junior")
    status = Column(String, nullable=False, default="active")  # active, finished
    created_at = Column(DateTime, server_default=func.now())
    last_activity = Column(DateTime, onupdate=func.now(), server_default=func.now())
    meta = Column(JSON, default={})

    events = relationship("Event", back_populates="session")
    evaluations = relationship("Evaluation", back_populates="session")
    transcripts = relationship("Transcript", back_populates="session")

class Event(Base):
    __tablename__ = "events"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("sessions.id"), nullable=False)
    event_type = Column(String, nullable=False)  # question_asked, answer_submitted, evaluation_run, etc.
    payload = Column(JSON)
    created_at = Column(DateTime, server_default=func.now())

    session = relationship("Session", back_populates="events")

class Transcript(Base):
    __tablename__ = "transcripts"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("sessions.id"), nullable=False)
    speaker = Column(String, nullable=False)  # interviewer | candidate
    text = Column(Text)
    start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)
    stt_confidence = Column(String, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    session = relationship("Session", back_populates="transcripts")

class Evaluation(Base):
    __tablename__ = "evaluations"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("sessions.id"), nullable=False)
    model_version = Column(String, nullable=True)
    prompt_version = Column(String, nullable=True)
    overall_score = Column(Integer, nullable=True)
    scores = Column(JSON, nullable=True)
    strengths = Column(JSON)
    improvements = Column(JSON)
    model_answers = Column(JSON)
    raw_output = Column(JSON)
    created_at = Column(DateTime, server_default=func.now())

    session = relationship("Session", back_populates="evaluations")