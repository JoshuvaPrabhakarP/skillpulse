# SkillPulse API: the REST endpoints, the explorer and chat pages, the agent and its MCP server (one image, two entry points).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN useradd --create-home --uid 10001 app

COPY requirements-serve.txt .
RUN pip install -r requirements-serve.txt

COPY api ./api
COPY agent ./agent
COPY extraction ./extraction
COPY search ./search
COPY eval ./eval

USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=4)"
# our own JSON access log replaces uvicorn's plain-text one
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
