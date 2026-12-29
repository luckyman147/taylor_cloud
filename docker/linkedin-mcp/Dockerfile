# Taylor — LinkedIn MCP supervisor image.
#
# Bases on the official mcp-server-linkedin image (uv venv with the server,
# Patchright Chromium pre-installed, Xvfb entrypoint). We swap the server
# process for our own supervisor, which pools one upstream instance per
# Taylor user and proxies authenticated MCP traffic to it.
FROM stickerdaniel/linkedin-mcp-server:latest

USER root

# Supervisor web stack on the image's system python (the app venv is uv-made
# and has no pip; the supervisor never imports the server package itself —
# seed_session.py runs under the venv python for that).
RUN pip install --no-cache-dir starlette uvicorn httpx

COPY docker/linkedin-mcp/seed_session.py /app/seed_session.py
COPY docker/linkedin-mcp/supervisor.py /app/supervisor.py

USER pwuser

ENV LINKEDIN_MCP_SUPERVISOR_PORT=8080 \
    LINKEDIN_MCP_INSTANCES_DIR=/home/pwuser/.linkedin-mcp/instances \
    LINKEDIN_MCP_PORT_BASE=3101 \
    LINKEDIN_MCP_MAX_INSTANCES=10 \
    LINKEDIN_MCP_IDLE_SECONDS=1800

# Reuse upstream's entrypoint: it starts Xvfb, forwards signals, and runs
# "$@" as the supervised server process — here, our supervisor.
ENTRYPOINT ["tini", "-e", "143", "--", "linkedin-mcp-entrypoint", "/usr/local/bin/python", "/app/supervisor.py"]
CMD []
