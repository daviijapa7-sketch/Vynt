FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements-production.txt .
RUN pip install --no-cache-dir -r requirements-production.txt && groupadd -g 10001 vynt && useradd -u 10001 -g 10001 --no-create-home vynt && install -d -o 10001 -g 10001 -m 0700 /data /backups
COPY *.py index.html ./
USER 10001:10001
EXPOSE 8000
CMD ["python", "infrastructure.py", "serve"]
