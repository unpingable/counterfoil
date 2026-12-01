FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    python3 python3-venv postgresql-16=16.15-0ubuntu0.24.04.1 \
    redis-server=5:7.0.15-1ubuntu0.24.04.5 \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/authority \
    && /opt/authority/bin/pip install --no-cache-dir 'psycopg[binary]==3.2.13' 'redis==5.2.1'
ENV PYTHONPATH=/src PYTHONDONTWRITEBYTECODE=1
WORKDIR /src
