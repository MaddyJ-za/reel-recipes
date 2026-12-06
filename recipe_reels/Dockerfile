ARG BUILD_FROM
FROM $BUILD_FROM
RUN apk add --no-cache python3 py3-pip jq \
 && python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir yt-dlp anthropic aiohttp requests
COPY app.py prices.py run.sh /
RUN chmod a+x /run.sh
CMD [ "/run.sh" ]
