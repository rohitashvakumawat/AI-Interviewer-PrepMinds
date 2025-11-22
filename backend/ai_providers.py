# ai_providers.py - adapter layer to call LLM (OpenAI) and STT (Whisper via OpenAI)
import os
import openai
from loguru import logger
import tempfile

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    logger.warning("OPENAI_API_KEY not set. LLM/STT calls will fail unless provided.")
openai.api_key = OPENAI_API_KEY

async def llm_chat(system: str, messages: list, model: str = "gpt-4o-mini", temperature: float = 0.2, max_tokens: int = 800):
    """
    messages: list of dicts with {'role': 'system'|'user'|'assistant', 'content': str}
    """
    try:
        # Using sync call in async function is okay for demo; in prod use an async client or threadpool
        resp = openai.ChatCompletion.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens
        )
        return resp["choices"][0]["message"]["content"].strip()
    except Exception as e:
        logger.exception("LLM call failed")
        return f"(llm error: {str(e)})"

async def stt_transcribe_from_bytes(file_bytes: bytes, filename: str = "audio.wav"):
    """
    Writes bytes to temp file, calls openai.Audio.transcribe("whisper-1", file)
    Returns dict {text, raw}
    """
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name
        audio_file = open(tmp_path, "rb")
        resp = openai.Audio.transcribe("whisper-1", audio_file)
        audio_file.close()
        return {"text": resp.get("text", ""), "raw": resp}
    except Exception as e:
        logger.exception("STT failed")
        return {"text": f"(stt error: {str(e)})", "raw": {}}