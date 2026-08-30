FROM postgis/postgis:15-3.4
RUN apt-get update \
 && apt-get install -y --no-install-recommends gnupg lsb-release wget ca-certificates \
 && echo "deb https://packagecloud.io/timescale/timescaledb/debian/ $(lsb_release -cs) main" \
      > /etc/apt/sources.list.d/timescaledb.list \
 && wget -qO- https://packagecloud.io/timescale/timescaledb/gpgkey | gpg --dearmor \
      -o /etc/apt/trusted.gpg.d/timescaledb.gpg \
 && apt-get update && apt-get install -y --no-install-recommends timescaledb-2-postgresql-15 \
 && apt-get clean && rm -rf /var/lib/apt/lists/*
