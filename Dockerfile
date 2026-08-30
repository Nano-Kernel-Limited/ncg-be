# syntax=docker/dockerfile:1.4
#
# One image, several roles. The role is chosen at runtime by $ROLE — see
# docker-entrypoint.sh. Building one image per role would give six images that
# must be kept in lockstep with one schema, which is the failure mode the whole
# single-project decision exists to avoid.

FROM python:3.14-alpine AS builder

RUN apk add --no-cache \
    gcc g++ make \
    musl-dev linux-headers \
    postgresql-dev \
    jpeg-dev zlib-dev libpng-dev libwebp-dev \
    libffi-dev openssl-dev \
    rust cargo

COPY microservice-resilience/ /app/microservice-resilience/
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --prefix=/install -e /app/microservice-resilience/

COPY requirements.txt /tmp/requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --prefix=/install -r /tmp/requirements.txt

RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --prefix=/install \
    --no-binary psycopg2-binary --no-binary cryptography --force-reinstall \
    psycopg2-binary cryptography

RUN rm -rf \
    /install/lib/python3.14/site-packages/pip \
    /install/lib/python3.14/site-packages/setuptools \
    /install/lib/python3.14/site-packages/wheel \
    && find /install -name "*.pyc" -delete \
    && find /install -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

FROM python:3.14-alpine AS runtime

RUN apk add --no-cache libpq netcat-openbsd curl jpeg libpng libwebp libffi openssl

COPY --from=builder /install /usr/local

ARG ENVIRONMENT=prod
ENV SERVICE_NAME=ncg \
    OTEL_SERVICE_NAME=ncg \
    environment=${ENVIRONMENT} \
    ROLE=web \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app
COPY microservice-resilience/ /app/microservice-resilience/
COPY docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod +x /app/docker-entrypoint.sh
COPY config/ /app/config/
COPY core/ /app/core/
COPY ncg/ /app/ncg/
COPY manage.py /app/manage.py

EXPOSE 8000
ENTRYPOINT ["/app/docker-entrypoint.sh"]
