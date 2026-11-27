FROM python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir waitress==3.0.2 && useradd --uid 10001 --no-create-home ucan && install -d -m 700 -o ucan -g ucan /data
WORKDIR /opt/ucan
COPY desain-ucan/index.html ./
COPY desain-ucan/produk/ ./produk/
COPY desain-ucan/backend/*.py desain-ucan/backend/login.html desain-ucan/backend/owner-dashboard.html ./backend/
USER 10001:10001
ENTRYPOINT ["python", "backend/production.py"]
CMD ["serve"]

FROM caddy:2-alpine AS edge
COPY desain-ucan/deploy/Caddyfile /etc/caddy/Caddyfile
COPY desain-ucan/base.css desain-ucan/studio.css desain-ucan/carousel.js desain-ucan/checkout-bar.js desain-ucan/prompt-copy.js desain-ucan/hero-3d.js desain-ucan/hero-3d-scene.js /srv/
COPY desain-ucan/vendor/three-desk.min.js desain-ucan/vendor/three-LICENSE /srv/vendor/
COPY desain-ucan/assets/ /srv/assets/
COPY animasi/yt01/yt01_preview_720p.mp4 /srv/animasi/yt01/yt01_preview_720p.mp4
COPY animasi/ep01/ep01.mp4 /srv/animasi/ep01/ep01.mp4
COPY animasi/ep02/ep02.mp4 /srv/animasi/ep02/ep02.mp4
COPY animasi/ep03/ep03.mp4 /srv/animasi/ep03/ep03.mp4
COPY animasi/ep04/ep04.mp4 /srv/animasi/ep04/ep04.mp4
COPY animasi/ep05/ep05.mp4 /srv/animasi/ep05/ep05.mp4
