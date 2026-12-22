# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

FROM python:3.13-slim AS build

WORKDIR /src

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir --prefix=/install ".[profile_importer]"


FROM python:3.13-slim

RUN apt-get update \
 && apt-get install --no-install-recommends -y ffmpeg libimage-exiftool-perl libjpeg-turbo-progs poppler-utils \
 && rm -rf /var/lib/apt/lists/*

COPY --from=build /install /usr/local
COPY deploy/docker/entrypoint.sh /usr/local/bin/profed-entrypoint

RUN useradd --system --create-home --home-dir /var/lib/profed profed \
 && mkdir -p /var/lib/profed/media /srv/static \
 && chown -R profed:profed /var/lib/profed /srv/static \
 && chmod +x /usr/local/bin/profed-entrypoint

USER profed
WORKDIR /var/lib/profed

ENV PYTHONUNBUFFERED=1
ENV PROFED_STATIC_TARGET=/srv/static

ENTRYPOINT ["/usr/local/bin/profed-entrypoint"]
CMD ["python", "-m", "profed"]

