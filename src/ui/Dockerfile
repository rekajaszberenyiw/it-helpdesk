# Streamlit UI for IT Helpdesk & Security Agent
FROM python:3.11-slim

WORKDIR /app

COPY .streamlit/ .streamlit/

# Set PYTHONPATH so that `import src.ui.*` works
ENV PYTHONPATH=/app

# Install dependencies
COPY src/ui/requirements-ui.txt .
RUN pip install --no-cache-dir -r requirements-ui.txt

# Copy application source.
COPY src/ src/

RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

# Expose Streamlit port
EXPOSE 8501

# Health check
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "from urllib.request import urlopen; urlopen('http://localhost:8501/_stcore/health', timeout=4)" || exit 1

# Run Streamlit
CMD ["streamlit", "run", "src/ui/app.py", "--server.port=8501", "--server.address=0.0.0.0"]