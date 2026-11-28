# Render / VPS - ffmpeg soho image. Render-er native Python env-e ffmpeg thake na,
# tai Docker use kora hocche.
FROM python:3.11-slim
RUN apt-get update && apt-get install -y ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "main.py"]
