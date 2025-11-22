# frontend-streamlit/Dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install system deps required for audio handling and streamlit-webrtc (ffmpeg, build tools)
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
      build-essential \
      ffmpeg \
      pkg-config \
      libavdevice-dev \
      libavfilter-dev \
      libavformat-dev \
      libavcodec-dev \
      libswscale-dev \
      libavutil-dev \
      libssl-dev \
      libopus-dev \
      libvpx-dev \
      && rm -rf /var/lib/apt/lists/*

# Copy requirements and install
COPY requirements.txt .

RUN pip install --upgrade pip
RUN pip install -r requirements.txt

# Copy app code
COPY . .

ENV PYTHONUNBUFFERED=1
ENV STREAMLIT_SERVER_PORT=8501
ENV STREAMLIT_SERVER_HEADLESS=true
ENV STREAMLIT_SERVER_ENABLECORS=false
ENV BACKEND_URL=http://backend:8000

# Expose port (optional)
EXPOSE 8501

CMD ["streamlit", "run", "app.py", "--server.port", "8501", "--server.address", "0.0.0.0"]