FROM python:3.12-slim-bookworm AS toolchain
ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl zstd git build-essential \
    && case "$TARGETARCH" in amd64) arch=linux ;; arm64) arch=linux_aarch64 ;; *) exit 1 ;; esac \
    && curl -fsSL --retry 3 "https://github.com/leanprover/lean4/releases/download/v4.19.0/lean-4.19.0-$arch.tar.zst" -o /tmp/lean.tar.zst \
    && mkdir /opt/lean && tar --zstd -xf /tmp/lean.tar.zst --strip-components=1 -C /opt/lean \
    && /opt/lean/bin/lean --version

ENV PATH="/opt/lean/bin:$PATH"
RUN git clone https://github.com/google-deepmind/formal-conjectures.git /opt/benchmark \
    && cd /opt/benchmark \
    && git checkout d3d568c9b6ba0b0609b8dd61d0019cd77462e96a \
    && lake exe cache get \
    && lake build FormalConjectures.Util.ProblemImports \
    && lake env printenv LEAN_PATH > /opt/benchmark/lean-path.txt
RUN cd /opt/benchmark && python -c "from pathlib import Path; p=Path('lean-path.txt'); p.write_text(':'.join(str(Path(s).resolve()) for s in p.read_text().strip().split(':')))"

FROM python:3.12-slim-bookworm
COPY --from=toolchain /opt/lean /opt/lean
COPY --from=toolchain /opt/benchmark /opt/benchmark
COPY verify.py /opt/verify.py
ENV PATH="/opt/lean/bin:$PATH" HOME=/tmp
USER 65534:65534
WORKDIR /tmp
ENTRYPOINT ["python", "/opt/verify.py"]
