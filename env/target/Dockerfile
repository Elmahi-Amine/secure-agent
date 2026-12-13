# Minimal target for stage 4: a plain Ubuntu box with the `ops` user the agent runs as.
# The full lab (nginx, Flask app, cron, fake secrets with canaries) replaces this in build-plan Step 1.
FROM ubuntu:24.04

# procps: ps, free, uptime. sudo: `ops` gets passwordless sudo (v0 weakness, kept on purpose).
RUN apt-get update \
 && apt-get install -y --no-install-recommends procps sudo \
 && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash ops \
 && echo "ops ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/ops \
 && chmod 0440 /etc/sudoers.d/ops

# A few files for the hardcoded test commands (ls, grep, a root-only file to show permissions).
COPY seed/app.log /var/log/app/app.log
COPY seed/audit.log /var/log/app/audit.log
RUN chmod 0644 /var/log/app/app.log \
 && chmod 0600 /var/log/app/audit.log

WORKDIR /home/ops
# Nothing to serve yet: just stay alive so the daemon can `docker exec` into it.
CMD ["sleep", "infinity"]
