FROM mcr.microsoft.com/playwright/python:v1.49.0-jammy

# The Playwright base image already includes Chromium and all system deps.
# Do NOT run `playwright install chromium` again — it's redundant and doubles image size.

WORKDIR /app

# Install Python dependencies first (Docker layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && playwright install chromium


# Copy scraper source code
COPY src/ ./src/

# Run in one-shot mode by default:
#   --once  → runs run_pipeline() exactly once then exits (correct for scheduled jobs)
# For long-lived scheduler mode (e.g. Docker Compose), override CMD:
#   CMD ["python", "src/main.py"]
CMD ["python", "src/main.py", "--once"]
