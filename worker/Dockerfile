FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_CREATE=false

RUN pip install --no-cache-dir poetry==2.5.1

WORKDIR /app

# Dependencies first, so the layer is cached when only the code changes.
COPY pyproject.toml poetry.lock ./
RUN poetry install --no-root --no-cache

COPY . .

CMD ["python", "-m", "app.main"]
