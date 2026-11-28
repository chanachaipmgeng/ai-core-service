FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY apps/gateway /app/apps/gateway
COPY contracts /app/contracts
COPY .env.example /app/.env.example

ENV PYTHONPATH=/app/apps/gateway
ENV HOST=0.0.0.0
ENV PORT=8088

EXPOSE 8088

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8088"]
