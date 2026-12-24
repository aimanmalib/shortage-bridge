# Static viewer only: the build context is a staged copy of viewer/ (deploy/stage.py), never the repo root.
FROM nginx:1.30.7-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY headers.conf /etc/nginx/snippets/headers.conf
COPY site/ /usr/share/nginx/html/
HEALTHCHECK --interval=120s --timeout=3s --start-period=30s --start-interval=2s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
EXPOSE 8080
