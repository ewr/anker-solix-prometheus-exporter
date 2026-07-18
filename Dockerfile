FROM python:3.12-slim

WORKDIR /app

# Install git for pip to clone from GitHub
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY exporter.py .

# Run as non-root user
RUN useradd -m -u 1000 exporter
USER exporter

EXPOSE 9091

CMD ["python", "-u", "exporter.py"]
