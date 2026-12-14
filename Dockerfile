FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8770
COPY requirements-demo.txt .
RUN python -m pip install --no-cache-dir -r requirements-demo.txt
COPY src/*.py ./src/
COPY src/dashboard_web/recall.* src/dashboard_web/study-common.js ./src/dashboard_web/
USER 65532:65532
EXPOSE 8770
HEALTHCHECK --interval=30s --timeout=4s CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/healthz',timeout=3)"
CMD ["sh", "-c", "exec python -m uvicorn src.showcase:app --host 0.0.0.0 --port $PORT --no-access-log"]
