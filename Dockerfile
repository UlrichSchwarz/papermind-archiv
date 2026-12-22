FROM ghcr.io/astral-sh/uv:0.9.26 AS uv
FROM python:3.13-slim-trixie
COPY --from=uv /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr-deu tesseract-ocr-eng tesseract-ocr bubblewrap ghostscript poppler-utils && rm -rf /var/lib/apt/lists/* && useradd --create-home app
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --no-dev --frozen --python /usr/local/bin/python
COPY archiv archiv
COPY papermind.py .
ENV ARCHIV_HOME=/data PYTHONDONTWRITEBYTECODE=1
RUN install -d -o app -g app /data
USER app
CMD [".venv/bin/python","-m","archiv","serve"]
