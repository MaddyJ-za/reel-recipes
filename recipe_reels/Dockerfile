FROM ghcr.io/home-assistant/base:latest
COPY requirements.txt /
RUN apk add --no-cache python3 py3-pip jq tzdata \
 && python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir -r /requirements.txt
COPY app.py llm.py phone.py planner.py prices.py style.css run.sh /
COPY static /static
RUN chmod a+x /run.sh
CMD [ "/run.sh" ]
