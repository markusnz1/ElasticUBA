FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application files
COPY *.py .
COPY config.yaml .

# Create directories for outputs
RUN mkdir -p /app/logs /app/output

# Set environment variables
ENV PYTHONUNBUFFERED=1

# Make scripts executable
RUN chmod +x uba_monitor.py test_connection.py

# Default command (can be overridden)
CMD ["python", "uba_monitor.py", "--help"]
