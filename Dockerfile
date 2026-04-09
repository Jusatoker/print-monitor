# ============================================================
# Elegoo Centauri Carbon Print Monitor — Docker Image
# ============================================================
FROM python:3.11-slim

# Install system dependencies for OpenCV and other libs
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    libgomp1 \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Copy requirements first for better layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ ./app/
COPY config.example.yml .

# Create models directory
RUN mkdir -p /app/models /app/uploads /root/.config/Ultralytics

# Set Ultralytics config dir to avoid warnings
ENV YOLO_CONFIG_DIR=/app/models

# Copy config if present (will be overridden by volume mount)
COPY config.yml* ./

# Expose web dashboard port
EXPOSE 5000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -f http://localhost:5000/api/status || exit 1

# Run the application
CMD ["python", "-m", "app.main"]
