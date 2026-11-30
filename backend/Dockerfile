FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# deps first (better layer caching). NOTE: no secrets are ever copied or baked into the image;
# they are injected at runtime via environment variables or mounted secret files.
COPY requirements.txt requirements-postgres.txt requirements-mcp.txt ./
RUN pip install --no-cache-dir -r requirements-postgres.txt -r requirements-mcp.txt

COPY app ./app
COPY mcp_server.py soak_test.py ./

# run as an unprivileged user, never as root
RUN useradd --system --uid 10001 --no-create-home agentflow
USER agentflow

EXPOSE 8000
# /api/health returns 503 when the DB is down or the scheduler stalled -> container becomes "unhealthy"
HEALTHCHECK --interval=20s --timeout=4s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/api/health', timeout=3)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
