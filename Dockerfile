FROM ghcr.io/astral-sh/uv:0.9.26 AS uv
FROM golang:1-trixie AS age
# Debian 13 ships an age without post-quantum recipients, which backups require.
RUN CGO_ENABLED=0 go install filippo.io/age/cmd/age@v1.4.0 filippo.io/age/cmd/age-keygen@v1.4.0
FROM python:3.13-slim-trixie
COPY --from=age /go/bin/ /usr/local/bin/
RUN apt-get update && apt-get install -y --no-install-recommends tzdata tesseract-ocr-deu tesseract-ocr-eng tesseract-ocr bubblewrap ghostscript libheif-examples libreoffice-calc-nogui libreoffice-writer-nogui fonts-liberation && rm -rf /var/lib/apt/lists/* && python -m pip uninstall --yes --quiet --root-user-action=ignore pip && python -m compileall -q /usr/local/lib/python3.13 && useradd --create-home app
WORKDIR /app
COPY pyproject.toml uv.lock ./
# Every document starts new Python processes. Without bytecode each one compiles all modules again.
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv uv sync --compile-bytecode --no-cache --no-dev --frozen --python /usr/local/bin/python
COPY archiv archiv
COPY papermind.py .
# The dashboard searches for new versions with the same rules as an installation in an LXC.
COPY portable/update.py portable/
ENV ARCHIV_HOME=/data PAPERMIND_DOCKER=1 PAPERMIND_SCANS=/scans PYTHONDONTWRITEBYTECODE=1
RUN .venv/bin/python -m compileall -q archiv && install -d -m 700 -o app -g app /data /scans
USER app
HEALTHCHECK --start-period=30s CMD [".venv/bin/python","-c","from urllib.request import urlopen; urlopen('http://127.0.0.1:8741/login', timeout=5)"]
CMD [".venv/bin/python","-m","archiv","serve","--host","0.0.0.0"]
