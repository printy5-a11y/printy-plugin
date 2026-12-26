FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY fonts/ ./fonts/
COPY assets/ ./assets/
COPY scripts/ ./scripts/
COPY skills/ ./skills/
COPY bridge/ ./bridge/
COPY config.py security.py templates.py engine.py prepress.py vision_qa.py face_detector.py batch_engine.py main.py mcp_server.py install_skills.py ./

RUN python scripts/download_fonts.py && mkdir -p /app/output

EXPOSE 8000

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
