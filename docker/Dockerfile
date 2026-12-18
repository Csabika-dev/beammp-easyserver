# BeamMP EasyServer - the BeamMP game server + the EasyServer dashboard in one container.
# The BeamMP server program itself is NOT in this image: it is downloaded on the first start.
# Build from the repo root:  docker build -f docker/Dockerfile --build-arg EASY_VERSION=<x.y.z> .
# The base image is pinned by digest (the multi-CPU index of debian:12-slim); update it by hand.
FROM debian:12-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
ARG EASY_VERSION
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 liblua5.3-0 libssl3 ca-certificates tini tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 1000 --create-home --home-dir /home/container --shell /usr/sbin/nologin container \
 && groupadd --gid 1001 easydash \
 && useradd --uid 1001 --gid 1001 --no-create-home --home-dir /home/container/.easyserver --shell /usr/sbin/nologin easydash \
 && usermod -aG container easydash
COPY dashboard/dashboard.py dashboard/webui.html dashboard/modscan.py dashboard/tlsgen.py dashboard/upnp.py \
     dashboard/guard.py dashboard/selfupdate.py dashboard/whatsnew.json dashboard/modpacks.json dashboard/maps.json \
     dashboard/styles.json /opt/easyserver/dashboard/
COPY dashboard/lang/ /opt/easyserver/dashboard/lang/
COPY dashboard/EasyServerStats/main.lua /opt/easyserver/dashboard/EasyServerStats/main.lua
COPY docker/supervisor.py /opt/easyserver/supervisor.py
RUN rm -f /opt/easyserver/dashboard/lang/README.md \
 && python3 -m compileall -q /opt/easyserver \
 && chmod -R a+rX,go-w /opt/easyserver
ENV EASY_CONTAINER=docker HOME=/home/container BEAMMP_DIR=/home/container SERVER_PORT=30814 DASHBOARD_PORT=30815 \
    BEAMMP_SERVER_VERSION=latest TZ=Etc/UTC LANG=C.UTF-8 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
# set per architecture: amd64 -> x86_64, arm64 -> arm64 (asks the image itself, so it works with or without BuildKit)
RUN case "$(dpkg --print-architecture)" in amd64) a=x86_64;; arm64) a=arm64;; *) echo "unsupported CPU"; exit 1;; esac \
 && echo "BeamMP-Server.debian.12.$a" > /opt/easyserver/asset
LABEL org.opencontainers.image.title="BeamMP EasyServer" \
      org.opencontainers.image.source="https://github.com/Csabika-dev/beammp-easyserver" \
      org.opencontainers.image.licenses="GPL-3.0" \
      org.opencontainers.image.version="$EASY_VERSION" \
      org.opencontainers.image.description="BeamMP server with the EasyServer dashboard. The BeamMP server is downloaded on first start."
WORKDIR /home/container
EXPOSE 30814/tcp 30814/udp 30815/tcp
STOPSIGNAL SIGINT
# Starts as root only to run the game server (uid 1000) and the dashboard (uid 1001) as
# separate users. Panels that force one user keep running everything as that user.
ENTRYPOINT ["/usr/bin/tini", "--", "python3", "-I", "-B", "/opt/easyserver/supervisor.py"]
