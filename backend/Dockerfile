FROM python:3.11-slim

WORKDIR /app

# Install Python dependencies
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source
COPY backend/src/ ./src/

# Copy web dashboard (served at /dashboard endpoint)
COPY web_dashboard/ ./web_dashboard/

# Expose the application port
EXPOSE 8000

# Set PYTHONPATH so imports resolve correctly without sys.path hacks
ENV PYTHONPATH=/app/src

# Health check — Northflank and Docker will monitor this endpoint
HEALTHCHECK --interval=10s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" || exit 1

CMD ["python", "-m", "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--log-level", "info"]


