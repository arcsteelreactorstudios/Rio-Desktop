FROM python:3.13-slim AS server
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 FASTMCP_CHECK_FOR_UPDATES=off
WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app app
CMD ["python", "-m", "app.main"]
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --start-interval=1s \
    CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/health' % os.environ.get('KALIBRIDGE_INTERNAL_PORT', '8765'))"

# Used by test.ps1 only.
FROM server AS tests
COPY tests/requirements.txt tests/requirements.txt
RUN pip install -r tests/requirements.txt
COPY tests tests
HEALTHCHECK NONE
ENTRYPOINT ["python", "-m", "pytest", "-c", "tests/pytest.ini", "tests"]
