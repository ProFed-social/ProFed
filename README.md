# ProFed

ProFed is a reference implementation of a federated professional social
network.

The goal of this project is to build an open, scalable, and high-availability
platform for professional networking that is not controlled by a single vendor,
and that supports federation between independent installations.

---

## Vision

ProFed aims to provide:

- Federated professional profiles
- Distributed job and opportunity exchange
- Decentralized identity and trust mechanisms
- High availability and horizontal scalability
- Replaceable infrastructure adapters (message bus, storage, API, etc.)

The architecture is intentionally modular and component-based, with a
message-driven core that allows future high-availability deployments and
multi-instance services.

---

## Current State

This repository currently contains:

- Configuration framework (in progress)
- PostgreSQL-backed message bus (in progress)
- Component lifecycle management framework (in progress)
- Unit test infrastructure
- Development environment setup

Functional components are not yet implemented.

---

## Roadmap (Rough Outline)

Planned development stages:

1. Finalize core runtime framework
2. Implement PostgreSQL message bus backend
3. Implement first components (profile ingestion, API, scraper)
4. Define protocol specification (MIT licensed)
5. Add federation mechanisms
6. Harden system for high-availability deployments

---

## Licensing

This reference implementation is licensed under:

AGPL 3.0 or later

The protocol specification and architecture documentation are licensed under:

MIT License

Some data files in the package come from Unicode, Inc. and keep their own license, the Unicode License v3:
the English names of countries and languages from the Unicode Common Locale Data Repository
(`src/profed/countries/names`, `src/profed/languages/names`, each with `UNICODE-LICENSE.txt` next to it) and
the emoji list `src/profed/emoji/emoji-test.txt`.

The logos and symbols in `src/profed/components/client/static/logos/` are exceptions as well: each keeps the license
of its source (CC0, CC BY 4.0, CC BY-SA 4.0, MIT, GPL-3.0 or AGPL-3.0), listed file by file in
`static/logos/LICENSES.md`. The logos are trademarks of their owners and only mark the service a profile field
points to.

See [CONTRIBUTING.md](CONTRIBUTING.md) for details.

---

## Canonical Repository

Canonical repository:

https://codeberg.org/ProFed/ProFed

Please open issues there.

GitHub, and GitLab mirrors (automatically synchronized):

- https://github.com/ProFed-social/ProFed
- https://gitlab.com/profed/profed

Issues should preferably be raised on Codeberg.

---

## Development Setup

### Requirements

- Python 3.11 or newer
- uv (Python package manager)
- `ffmpeg`, `pdfinfo` (poppler-utils), `jpegtran` (libjpeg-turbo-progs) and `exiftool`
  (libimage-exiftool-perl) for uploads; tests that need `exiftool` are skipped without it

Install uv:

    curl -Ls https://astral.sh/uv/install.sh | sh

### Setup Environment

    uv venv
    uv pip install -e .[dev]

Activate environment:

    source .venv/bin/activate

---

## Running Tests

Run tests once:

    ./scripts/run-tests.sh

Run tests continuously with visual feedback:

    ./scripts/watch-tests.sh

---

## Documentation

Additional documentation is located in the docs/ directory:


- [Installing with Docker](docs/installation.md)
- [Architecture](docs/architecture.md)
- [Component System](docs/components.md)
- [Runtime](docs/runtime.md)
- [Message Bus](docs/message-bus.md)
- [Deployment](docs/deployment.md)

---

## Contributing

Please see [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidelines.
