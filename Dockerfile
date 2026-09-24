FROM python:3.11-slim

# Working directory set kar rahe hain
WORKDIR /app

# Ffmpeg aur zaroori tools install kar rahe hain
RUN apt-get update && \
    apt-get install -y ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Requirements file copy karke install kar rahe hain
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Baaki saara code (bot (3).py) copy kar rahe hain
COPY . .

# Bot ko start karne ki command
CMD ["python", "bot (3).py"]
