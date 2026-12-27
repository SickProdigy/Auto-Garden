FROM python:3.12-slim-bookworm
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data && chown 10001 /data
COPY server/ server/
COPY dashboard/ dashboard/
USER 10001
CMD ["python","-B","-m","server.app"]
