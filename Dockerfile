# Fully qualified image name so podman doesn't prompt for a registry
FROM docker.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copied in so the image also works standalone; compose mounts the
# source over /app for live-reload development.
COPY . .

EXPOSE 5000

CMD ["flask", "--app", "app", "run", "--debug", "--host=0.0.0.0", "--port=5000"]
