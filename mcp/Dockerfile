FROM python:3.11-slim

WORKDIR /mcp

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-cache-dir -r requirements.txt

COPY src/ ./

# Non-root user
RUN useradd --create-home appuser
RUN chown -R appuser:appuser /mcp
USER appuser

EXPOSE 9110 9111 9112 9113

# Health check endpoint (port 9113)
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:9113/health')" || exit 1

CMD ["python", "main.py"]