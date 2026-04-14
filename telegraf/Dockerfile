FROM mirror-docker.runflare.com/telegraf:1.36-alpine

RUN http_proxy=http://carlo:carlo2025@192.168.88.240:1080/ \
    https_proxy=http://carlo:carlo2025@192.168.88.240:1080/ \
    apk add --no-cache iputils python3 py3-requests
