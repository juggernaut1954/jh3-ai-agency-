
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py security.py index.html discovery.py research.py growth.py test_growth.py ./
RUN python -m unittest -v test_growth

RUN mkdir -p /data

ENV JH3_DB=/data/agency.db

EXPOSE 8000

CMD ["sh","-c","uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
