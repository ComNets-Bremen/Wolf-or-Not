FROM python:3.13-slim

ENV UV_PYTHON_DOWNLOADS=never

RUN apt-get update && apt-get install -y --no-install-recommends libmagic1 gettext && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.11.32
RUN useradd --system --user-group --uid 990 --no-create-home app

WORKDIR /app
COPY site .
COPY pyproject.toml .
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh
COPY uv.lock .

RUN uv sync --frozen --no-dev
ENV PATH="/app/.venv/bin:$PATH"

# Starts as root to prepare the data directory, then continues as user app
ENTRYPOINT ["/app/entrypoint.sh"]

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "4", "--no-control-socket", "labelserver.wsgi:application"]

