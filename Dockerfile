# 질의응답 봇(qa_bot.py)을 서버에서 계속 켜 두기 위한 설정
FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py persona.md ./
ENV PYTHONUNBUFFERED=1
CMD ["python", "qa_bot.py"]
