FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir ".[docker]"
EXPOSE 9200
# Runs as root inside the container because it talks to the Docker socket. See SECURITY.md.
CMD ["shl-operator", "run"]
