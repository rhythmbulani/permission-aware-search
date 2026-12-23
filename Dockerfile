# Build the search index first (python -m permission_aware_search.index), because
# it is copied into the image. The image holds handbook text, so keep it private.
FROM python:3.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1
RUN useradd --create-home app
WORKDIR /app
RUN chown app:app /app

# Install the libraries on their own, so a code change doesn't reinstall them.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" > /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt

COPY --chown=app:app data/models ./data/models
COPY --chown=app:app data/index ./data/index
COPY config ./config
COPY README.md ./
COPY src ./src
RUN pip install --no-cache-dir --no-deps .

USER app
EXPOSE 8080
# One worker, because the request limits are counted in memory.
CMD ["sh", "-c", "exec uvicorn permission_aware_search.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8080}"]
