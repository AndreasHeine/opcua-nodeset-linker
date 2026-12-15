# One-shot NodeSet job image: build an artifact, report it as JSON, exit.
#
# The image ships the runtime dependencies only (no dev extras, no test data), so it carries the
# library and the CLI, not the suite.  Everything runs as a non-root user against a mounted
# directory: `docker run -v $PWD:/work nodeset-linker diff old.xml new.xml --json`.
#
# Memory profile to size the container by: a document is refused above 64 MiB (the byte cap in
# nodeset_linker.utils.xml, enforced before parsing and — with --stream — while reading).  A DOM
# parse holds that document plus the domain objects it converts; `--stream` converts and releases
# node elements one at a time, so peak memory tracks the nodes instead of the XML on top of them.
# 512 MB is comfortable for a single large pair; pass --stream for a pair near the cap.

FROM python:3.13-slim AS builder

WORKDIR /build
COPY pyproject.toml README.md LICENSE ./
COPY src ./src

# Hatchling builds the wheel from the project metadata; the dev extras stay out of the image.
# A prefixed install produces a relocatable tree, so the console script lands in /install/bin and
# the packages in /install/lib — which COPY maps onto /usr/local below.
RUN python -m pip install --no-cache-dir --prefix /install "."

FROM python:3.13-slim

LABEL org.opencontainers.image.title="opcua-nodeset-linker" \
      org.opencontainers.image.description="Semantic dependency linker and tree shaker for OPC UA Information Models" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/AndreasHeine/opcua-nodeset-linker"

# Rich prints arrow and box-drawing glyphs; a POSIX locale would raise UnicodeEncodeError on
# the report output, exactly like the cp1252 console on Windows.
ENV PYTHONIOENCODING=utf-8 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

COPY --from=builder /install /usr/local

WORKDIR /work
RUN set -eu; \
    groupadd -r linker && useradd -r -g linker linker; \
    mkdir -p /work && chown linker:linker /work
USER linker

# Arguments are the CLI's own: `diff`, `validate`, `stats`, `link`, `analyze`, `explain`.
# A one-shot job ends with an exit code; stdout is the artifact when --json/--markdown/--html
# is asked for, so nothing interactive is required.
ENTRYPOINT ["nodeset-linker"]
CMD ["--help"]
