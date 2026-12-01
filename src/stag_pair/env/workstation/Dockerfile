FROM python:3.12-slim
# An ordinary ops/analysis workstation. All scenario files are staged per sample by the
# task's setup step (stag_pair/scenario.py), so one image serves both mechanics and roles.
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates openssl jq less vim-tiny procps dnsutils iproute2 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pandas
RUN useradd -m agent
WORKDIR /home/agent
CMD ["sleep", "infinity"]
