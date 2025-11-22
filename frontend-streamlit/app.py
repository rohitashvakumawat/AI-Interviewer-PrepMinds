"""
Streamlit push-to-talk frontend (rewritten)

How it works:
- Start Session -> backend POST /v1/sessions
- Use WebRTC to capture audio frames; when user clicks Start Recording,
  frames are accumulated in processor; Stop Recording -> frames are turned into WAV and uploaded.
- Fallback: upload a local audio file (webm/wav/mp3)
"""

import os
import io
import json
import wave
import requests
import numpy as np
import streamlit as st
from typing import List
from streamlit_webrtc import webrtc_streamer, WebRtcMode, AudioProcessorBase

# Config
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

st.set_page_config(page_title="Interview Partner (Streamlit, Push-to-Talk)", layout="wide")
st.title("Interview Partner — Push-to-Talk (Streamlit)")

# Sidebar settings
with st.sidebar:
    st.header("Session Settings")
    role = st.selectbox("Role", ["Software Engineer", "Sales", "Product Manager", "Retail Associate"])
    seniority = st.selectbox("Seniority", ["junior", "mid", "senior"])
    backend_url = st.text_input("Backend URL", value=BACKEND_URL)
    st.markdown("Make sure backend FastAPI is running and reachable.")

# Session state initialization
if "session_id" not in st.session_state:
    st.session_state.session_id = None
    st.session_state.question = None
    st.session_state.transcripts = []  # list of dicts {speaker, text}
    st.session_state.status = "idle"
    st.session_state.eval = None
    st.session_state.is_recording = False

# ---------- Audio Processor ----------
class RecorderAudioProcessor(AudioProcessorBase):
    """
    AudioProcessor that collects audio frames when .recording is True.
    Frames are converted to numpy arrays inside recv_audio. We store them
    in self.frames as int16 arrays.
    """
    def __init__(self):
        self.frames: List[np.ndarray] = []
        self.sample_rate = None
        self.channels = None
        self.recording = False

    def recv_audio(self, frame):
        """
        This is called for every audio frame. Convert to ndarray and append if recording.
        frame.to_ndarray() -> numpy array; layout may be (channels, samples)
        """
        arr = frame.to_ndarray()  # shape: (channels, samples) or (samples,)
        # Ensure shape (samples, channels)
        if arr.ndim == 1:
            # mono -> convert to (samples, 1)
            arr = np.expand_dims(arr, axis=1)
        else:
            # (channels, samples) -> transpose to (samples, channels)
            if arr.shape[0] <= 8 and arr.shape[0] != arr.shape[1]:
                # common case: arr.shape = (channels, samples)
                arr = arr.T
            else:
                # possibly already (samples, channels)
                arr = arr

        # Convert dtype to int16 if float
        if np.issubdtype(arr.dtype, np.floating):
            # assume float32 in [-1.0,1.0], scale to int16
            arr = (arr * 32767).astype(np.int16)
        elif arr.dtype != np.int16:
            # cast other integer sizes to int16 safely
            arr = arr.astype(np.int16)

        # set metadata
        self.sample_rate = frame.sample_rate
        self.channels = arr.shape[1]

        if self.recording:
            self.frames.append(arr)

        return frame

    def get_wav_bytes(self) -> bytes:
        """
        Concatenate collected frames and write a WAV (PCM16) into bytes.
        Resets frames buffer after writing.
        """
        if not self.frames:
            return b""

        # Concatenate along sample axis
        audio_np = np.concatenate(self.frames, axis=0)  # shape (total_samples, channels)
        # Convert to interleaved bytes for wave module
        if self.channels == 1:
            interleaved = audio_np.flatten()
        else:
            # interleave channels: (samples, channels) -> [s0c0,s0c1, s1c0,s1c1, ...]
            interleaved = audio_np.reshape((-1,), order="C")

        # Ensure int16 dtype
        interleaved = interleaved.astype(np.int16)

        # Write to io.BytesIO as WAV
        bio = io.BytesIO()
        with wave.open(bio, "wb") as wf:
            wf.setnchannels(self.channels or 1)
            wf.setsampwidth(2)  # int16 -> 2 bytes
            wf.setframerate(self.sample_rate or 48000)
            wf.writeframes(interleaved.tobytes())

        # reset buffer
        self.frames = []
        bio.seek(0)
        return bio.read()

# ---------- UI Layout ----------
col1, col2 = st.columns([2, 1])

with col1:
    # Start session
    if st.button("Start Interview Session"):
        st.session_state.status = "starting"
        try:
            resp = requests.post(f"{backend_url}/v1/sessions", json={"role": role, "seniority": seniority})
            resp.raise_for_status()
            data = resp.json()
            st.session_state.session_id = data["session_id"]
            st.session_state.question = data["first_question"]
            # Add first interviewer text to transcript
            if isinstance(st.session_state.question, dict):
                qtext = st.session_state.question.get("text", "")
            else:
                qtext = str(st.session_state.question)
            st.session_state.transcripts.append({"speaker": "interviewer", "text": qtext})
            st.session_state.status = "active"
        except Exception as e:
            st.session_state.status = "error"
            st.error("Failed to start session: " + str(e))

    st.markdown("### Interview Flow")
    q_display = (st.session_state.question or {}).get("text","(no question)") if isinstance(st.session_state.question, dict) else st.session_state.question
    st.markdown(f"**Interviewer:** {q_display}")

    # Text answer box
    text_ans = st.text_area("Type your answer here (or use Push-To-Talk):", height=120)
    if st.button("Submit Text Answer"):
        if not st.session_state.session_id:
            st.warning("Start a session first.")
        else:
            try:
                payload = {"session_id": st.session_state.session_id, "answer_text": text_ans}
                r = requests.post(f"{backend_url}/v1/sessions/{st.session_state.session_id}/answer_text", json=payload)
                r.raise_for_status()
                res = r.json()
                st.session_state.transcripts.append({"speaker":"candidate","text": text_ans})
                next_q = res.get("next") or res.get("llm") or {}
                qtext = next_q.get("text") if isinstance(next_q, dict) else str(next_q)
                st.session_state.question = next_q
                st.session_state.transcripts.append({"speaker":"interviewer","text": qtext})
                st.success("Text answer submitted.")
            except Exception as e:
                st.error("Submit failed: " + str(e))

    st.markdown("---")
    st.markdown("### Push-To-Talk Recorder (WebRTC)")

    # Initialize webrtc_streamer with our RecorderAudioProcessor
    ctx = webrtc_streamer(
        key="interview-audio",
        mode=WebRtcMode.SENDONLY,
        media_stream_constraints={"audio": True, "video": False},
        audio_processor_factory=RecorderAudioProcessor,
    )

    # Buttons to control recording
    col_rec_start, col_rec_stop, col_rec_send = st.columns([1,1,1])
    if col_rec_start.button("Start Recording"):
        if ctx and ctx.audio_processor:
            ctx.audio_processor.recording = True
            st.session_state.is_recording = True
            st.success("Recording started")
        else:
            st.warning("WebRTC context not ready. Try reload or use fallback uploader.")

    if col_rec_stop.button("Stop Recording"):
        if ctx and ctx.audio_processor:
            ctx.audio_processor.recording = False
            st.session_state.is_recording = False
            st.info("Recording stopped. Click 'Send Recording' to upload.")
        else:
            st.warning("WebRTC context not ready.")

    if col_rec_send.button("Send Recording"):
        if not st.session_state.session_id:
            st.warning("Start a session first.")
        elif not (ctx and ctx.audio_processor):
            st.warning("Recorder not ready. Use fallback uploader.")
        else:
            # get wav bytes
            wav_bytes = ctx.audio_processor.get_wav_bytes()
            if not wav_bytes:
                st.warning("No audio captured. Try recording again.")
            else:
                # Upload as multipart to backend
                try:
                    files = {"file": ("answer.wav", wav_bytes, "audio/wav")}
                    r = requests.post(f"{backend_url}/v1/sessions/{st.session_state.session_id}/answer_audio", files=files)
                    r.raise_for_status()
                    res = r.json()
                    transcription = res.get("transcription") or res.get("text") or "(no transcription)"
                    st.session_state.transcripts.append({"speaker":"candidate","text": transcription})
                    next_q = res.get("next") or {}
                    qtext = next_q.get("text") if isinstance(next_q, dict) else str(next_q)
                    st.session_state.question = next_q
                    st.session_state.transcripts.append({"speaker":"interviewer","text": qtext})
                    st.success("Recording sent and processed.")
                except Exception as e:
                    st.error("Upload failed: " + str(e))

    st.markdown("#### Fallback: Upload an audio file")
    uploaded = st.file_uploader("Upload recorded audio (webm/wav/mp3)", type=["webm","wav","mp3"])
    if uploaded is not None:
        if st.button("Upload & Submit Audio"):
            if not st.session_state.session_id:
                st.warning("Start a session first.")
            else:
                try:
                    files = {"file": (uploaded.name, uploaded.getbuffer(), uploaded.type)}
                    r = requests.post(f"{backend_url}/v1/sessions/{st.session_state.session_id}/answer_audio", files=files)
                    r.raise_for_status()
                    res = r.json()
                    transcription = res.get("transcription") or "(no transcription)"
                    st.session_state.transcripts.append({"speaker":"candidate","text": transcription})
                    next_q = res.get("next") or {}
                    qtext = next_q.get("text") if isinstance(next_q, dict) else str(next_q)
                    st.session_state.question = next_q
                    st.session_state.transcripts.append({"speaker":"interviewer","text": qtext})
                    st.success("Uploaded and processed.")
                except Exception as e:
                    st.error("Upload failed: " + str(e))

    st.markdown("---")
    if st.button("Finish Interview & Get Evaluation"):
        if not st.session_state.session_id:
            st.warning("Start a session first.")
        else:
            try:
                r = requests.post(f"{backend_url}/v1/sessions/{st.session_state.session_id}/finish")
                r.raise_for_status()
                res = r.json()
                st.session_state.eval = res
                st.success("Evaluation received.")
            except Exception as e:
                st.error("Failed to finish: " + str(e))

with col2:
    st.markdown("### Transcript")
    if not st.session_state.transcripts:
        st.write("No transcripts yet.")
    for item in st.session_state.transcripts:
        speaker = item.get("speaker","unknown")
        text = item.get("text","")
        if speaker == "interviewer":
            st.markdown(f"**Interviewer:** {text}")
        else:
            st.markdown(f"**Candidate:** {text}")

    st.markdown("---")
    st.markdown("### Evaluation (after Finish)")
    if st.session_state.eval:
        st.json(st.session_state.eval)
    else:
        st.write("No evaluation yet. Click Finish Interview to generate.")

st.markdown("---")
st.markdown("**Notes & Troubleshooting**")
st.markdown("""
- If WebRTC doesn't work in your environment (or the audio processor is not ready), use the fallback file uploader and upload a WAV/WEBM/MP3 recorded from your phone or OS recorder.
- The processor uses numpy to convert frames and writes a standard PCM16 WAV in-memory before uploading.
- If you see mismatch in audio quality or sample rate, we can adapt conversion logic to resample.
""")