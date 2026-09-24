FROM python:3.9-slim
WORKDIR /app
COPY . /app
RUN apt-get update && apt-get install -y ffmpeg
RUN pip install --no-cache-dir -r requirements.txt
RUN chmod -R 777 /app
CMD ["python", "-u", "bot.py"]
