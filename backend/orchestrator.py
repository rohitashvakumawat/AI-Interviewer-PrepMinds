# orchestrator.py - core flow orchestrator (decides follow-ups, evaluation)
import json
from ai_providers import llm_chat
from prompts import get_prompt
from loguru import logger

async def decide_next_question(role: str, seniority: str, conversation_history: list, last_candidate_answer: str):
    """
    Use LLM to decide whether to ask follow-up or next question.
    Returns dict: {action, text, reason}
    """
    prompt_meta = get_prompt("interviewer_v1")
    system = prompt_meta["system"]
    # build messages few-shot + payload
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": prompt_meta["template"].format(role=role, seniority=seniority)}
    ]
    # add history and candidate answer
    user_payload = {
        "conversation_history": conversation_history,
        "last_candidate_answer": last_candidate_answer
    }
    messages.append({"role": "user", "content": json.dumps(user_payload)})
    logger.debug("Calling LLM for next question decision")
    raw = await llm_chat(system=system, messages=messages, temperature=0.2, max_tokens=250)
    # Attempt to parse JSON; allow fallback to plain text
    try:
        parsed = json.loads(raw)
        return parsed
    except Exception:
        # fallback heuristic: ask next question with the raw as text
        return {"action": "ask_next", "text": raw, "reason": "fallback"}
    
async def evaluate_conversation(role: str, seniority: str, conversation_history: list, prompt_version: str = "evaluator_v1"):
    prompt_meta = get_prompt("evaluator_v1")
    system = prompt_meta["system"]
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": prompt_meta["template"].format(role=role, seniority=seniority, prompt_version=prompt_meta['version'], history=json.dumps(conversation_history))}
    ]
    raw = await llm_chat(system=system, messages=messages, temperature=0.0, max_tokens=800)
    try:
        parsed = json.loads(raw)
        return {"parsed": parsed, "raw": raw, "prompt_version": prompt_meta['version']}
    except Exception:
        # If not JSON, return raw in safe wrapper
        return {"parsed": None, "raw": raw, "error": "non-json-response", "prompt_version": prompt_meta['version']}