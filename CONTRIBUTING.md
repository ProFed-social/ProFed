# Contributing to ProFed

Thank you for your interest in contributing to ProFed!

Whether you want to fix a typo, report a bug or build a whole new component: you
are welcome here. You don't need to know the whole system to be useful.

## Table of Contents

- [Getting to Know ProFed](#getting-to-know-profed)
- [Talk to Us](#talk-to-us)
- [Canonical Repository](#canonical-repository)
- [How to Contribute](#how-to-contribute)
- [Code Style](#code-style)
- [Tests](#tests)
- [Code Review Practices](#code-review-practices)
- [Pull Request Checklist](#pull-request-checklist)
- [Licensing](#licensing)
  - [Code](#code)
  - [Protocol Specification and Architecture Documents](#protocol-specification-and-architecture-documents)

## Getting to Know ProFed

The [README](README.md#development-setup) shows how to set up a development
environment. ProFed needs Python 3.11 or newer.

If you plan to work on the code, please take some time to read the
[architecture document](docs/architecture.md). ProFed is built a bit differently
from most web applications. The document explains how, and also why. Knowing that
will save you from building something that doesn't fit in the end.

These documents go into more detail:

- [Coding standards](docs/coding-standards.md)
- [Topic graph: which component talks to which](docs/topic-graph.md)
- [Component system](docs/components.md)
- [ActivityPub extensions and federation](docs/architecture_outwards.md)

## Talk to Us

Do you have a question, or an idea you are not sure about? Then talk to us where
ProFed is at home, on the Fediverse: write a public post that mentions
`@cdonat@hostsharing.coop` and has the hashtag `#ProFed`. Others can join in that
way. Half-baked ideas are welcome.

When an idea becomes more concrete, a draft pull request with a short proposal in
`docs` is a good next step. We can discuss it line by line there, and the result
stays next to the code. For small fixes, just open a pull request.

Bugs belong in the
[issue tracker](https://codeberg.org/ProFed/ProFed/issues) of the main
repository.

## Canonical Repository

The canonical repository for ProFed is hosted on Codeberg:

https://codeberg.org/ProFed/ProFed

Please submit all pull requests to this repository.

There are also mirrors on GitHub and GitLab for convenience:

- https://github.com/ProFed-social/ProFed
- https://gitlab.com/profed/profed

Forks from GitHub or GitLab are fine, but all pull requests must target the
canonical Codeberg repository.

## How to Contribute

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Open a pull request against the canonical Codeberg repository with a
   clear description

Keep pull requests focused and reasonably small. Update the documentation when
your change affects it.

Tip: Make commits atomic - each commit should represent a single logical
change.

## Code Style

**Code is communication.** We write it for the people who will read it later, and
only incidentally for the machine.

ProFed is largely written in a functional style. If you have worked in an existing
code base before, you know the drill: look around, and write your code so that it
feels at home there.

Three things might surprise you:

- **There are no comments and no docstrings.** Nobody updates comments, so sooner
  or later they lie to your face. We prefer code that doesn't need them. The only
  exception is the license header.
- **Lines can have up to 120 characters**, not the 80 you may be used to from other
  Python projects. That is a soft limit. If a line break would hurt more than a few
  extra characters, leave the line long.
- **We don't use an automatic formatter.** The layout is meant to show the structure
  of the code, and formatters don't know about that.

The [coding standards](docs/coding-standards.md) explain the details, with examples
and the reasons behind them.

Three tools find most of the small stuff for you:

    ruff check .
    pycodestyle src tests
    pyright

Some of our older code doesn't pass `ruff` and `pycodestyle` yet. Don't worry about that,
just try not to add to it. `pyright` checks the types, and there we are at zero. Please
keep it that way.

## Tests

Please make sure that your change is covered by tests. To run them:

    ./scripts/run-tests.sh

## Code Review Practices

- Prefer small, incremental pull requests over large, sweeping changes; they
  are easier to review and merge
- You are responsible for all changes you submit, including any generated or
  suggested by AI tools. Make sure you understand them and can explain them if
  needed
- Pull requests that are too large or cannot be explained by the contributor
  may be sent back for revision or closed

## Pull Request Checklist

- [ ] The change is covered by tests, and all tests pass
- [ ] `ruff` and `pycodestyle` report nothing new, and `pyright` reports nothing at all
- [ ] Documentation updated where necessary
- [ ] New files have a license header

## Licensing

### Code

All source code in this repository is licensed under:

[GNU Affero General Public License v3.0 or later](LICENSE)  
SPDX Identifier: `AGPL-3.0-or-later`

By submitting a contribution, you agree that your code contributions are
licensed under the same license.

The logos that the web client shows next to profile fields are an exception. Each
of them keeps the license of its source, see
[LICENSES.md](src/profed/components/client/static/logos/LICENSES.md).

### Protocol Specification and Architecture Documents

The protocol specification and architecture documentation, [docs/architecture.md](docs/architecture.md) and
[docs/architecture_outwards.md](docs/architecture_outwards.md), are licensed under:

[MIT License](https://opensource.org/license/mit), Copyright (C) 2026 Christof Donat  
SPDX Identifier: `MIT`

This allows anyone to implement compatible components or use the protocol
without being bound by the AGPL, as long as they do not use the ProFed code
itself.
