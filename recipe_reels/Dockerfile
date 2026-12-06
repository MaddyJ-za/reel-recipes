ARG BUILD_FROM
FROM $BUILD_FROM
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv jq libatomic1 \
 && python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir yt-dlp anthropic aiohttp requests playwright \
 && /opt/venv/bin/playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/* /root/.cache
COPY app.py prices.py sixty60.py run.sh /
RUN chmod a+x /run.sh
CMD [ "/run.sh" ]
