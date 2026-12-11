# Same Python version used in development and tests.
FROM python:3.14-slim

# Don't write .pyc files; send logs straight to the terminal.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv

# Install dependencies first so this layer is cached when only code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app

# Run as an unprivileged user rather than root.
RUN useradd --create-home appuser
USER appuser

EXPOSE 8000

# Apply migrations, then start the server. exec makes uvicorn PID 1,
# so it receives Docker's stop signal and shuts down cleanly.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
