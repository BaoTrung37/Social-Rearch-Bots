FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home --shell /bin/bash botuser \
    && mkdir -p /app/data /app/output \
    && chown -R botuser:botuser /app

USER botuser

CMD ["python", "-u", "telegram_bot.py", "--limit", "10", "--watch-interval", "60"]
