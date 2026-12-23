FROM python:3.12-slim
WORKDIR /srv/conferences
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir '.[dev]'
COPY migrations ./migrations
COPY sql ./sql
COPY tests ./tests
COPY scripts ./scripts
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
