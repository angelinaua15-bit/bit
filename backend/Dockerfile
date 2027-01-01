FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
RUN useradd --uid 10001 --no-create-home lbr && mkdir -p /data /evidence-inbox && chown lbr /data && chmod 700 /data
USER lbr
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers"]
