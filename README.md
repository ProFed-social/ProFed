# ProFed

ProFed is a professional social network that doesn't belong to a single company. People and
organizations have their profiles on many independent servers, and they can still find, follow and
talk to each other.

ProFed is part of the Fediverse. It uses ActivityPub, so you can also follow people on Mastodon and
other Fediverse servers, and they can follow you.

**ProFed is under active development and not ready for production yet.** You are welcome to try it, but
some things you may expect are still missing, for example notifications, blocking and tools for
moderators.

You can read more about the project and the ideas behind it at https://joinprofed.social.

<p>
  <img src="docs/images/profile.png" width="49%"
       alt="The profile of the invented engineer Erika Mustermann, with a verified website, experience and education">
  <img src="docs/images/timeline.png" width="49%"
       alt="Her timeline: a question and its answer, an organization's post with pictures, and a post from another server">
</p>

The people and the organization in these pictures are invented.

## What ProFed Can Do

- **Professional profiles** with your experience, education, projects and skills. You can write yours in
  the web client, or let ProFed import it from your own website.
- **Organizations** of any structure, from a small club to a company with departments and teams. Several
  people can look after an organization and post in its name.
- **Posts and discussions** with pictures, videos, sound recordings and PDF files, link previews, replies,
  boosts, emoji reactions and bookmarks.
- **Direct messages** to one or several people, also across servers.
- **Verified links** between your profile and your other places on the web.
- **Your choice of app.** ProFed comes with a web client. It also offers the most important parts of the
  Mastodon API, so you can use apps that were made for Mastodon.

## Where We Want to Go

Professional networking needs more than profiles and posts. These things are still ahead of us:

- Job offers and other opportunities that can be found from every server
- References that can be verified
- A search that covers the whole network, and a way to deal with servers that abuse it

ProFed should run just as well on a small server for one person as in a cloud environment for many
thousands. The [architecture](docs/architecture.md) is made for both.

## Running Your Own Server

[Installing ProFed with Docker](docs/installation.md) shows you how to do it. You need a host with Docker,
a domain name and an OpenID Connect provider for the logins, for example a Nextcloud.

## Canonical Repository

ProFed is developed on Codeberg:

https://codeberg.org/ProFed/ProFed

Please open issues and pull requests there. The mirrors on GitHub and GitLab are synchronized automatically:

- https://github.com/ProFed-social/ProFed
- https://gitlab.com/profed/profed

## Development Setup

You need:

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/getting-started/installation/), the Python package manager
- `ffmpeg`, `pdfinfo` (poppler-utils), `jpegtran` (libjpeg-turbo-progs) and `exiftool`
  (libimage-exiftool-perl) for uploads; tests that need `ffmpeg` or `exiftool` are skipped without them

Then create the environment and activate it:

    uv venv
    uv pip install -e ".[dev]"
    source .venv/bin/activate

## Running Tests

    ./scripts/run-tests.sh

The tests don't need a database or a network connection.

To run them again after every change:

    ./scripts/watch-tests.sh

The background of the terminal turns green when all tests pass, and red when one fails. Arguments of both scripts go
to `pytest`.

## Documentation

- [Installing ProFed with Docker](docs/installation.md)
- [Architecture](docs/architecture.md): how ProFed works on the inside, and why
- [Topic graph](docs/topic-graph.md): which component talks to which
- [Component system](docs/components.md)
- [ActivityPub extensions and federation](docs/architecture_outwards.md): how ProFed talks to other servers
- [Coding standards](docs/coding-standards.md)

## Contributing

You are welcome here, whether you want to fix a typo, report a bug or build a whole new component.
[CONTRIBUTING.md](CONTRIBUTING.md) tells you how.

Do you have a question or an idea? Write a public post on the Fediverse that mentions
`@cdonat@hostsharing.coop` and has the hashtag `#ProFed`.

## Licensing

ProFed is licensed under:

[GNU Affero General Public License v3.0 or later](LICENSE)

The protocol specification and architecture documentation, [docs/architecture.md](docs/architecture.md) and
[docs/architecture_outwards.md](docs/architecture_outwards.md), are licensed under:

[MIT License](https://opensource.org/license/mit), Copyright (C) 2026 Christof Donat

Some data files in the package come from Unicode, Inc. and keep their own license, the Unicode License v3:
the English names of countries and languages from the Unicode Common Locale Data Repository
(`src/profed/countries/names`, `src/profed/languages/names`, each with `UNICODE-LICENSE.txt` next to it) and
the emoji list `src/profed/emoji/emoji-test.txt`.

The logos and symbols in `src/profed/components/client/static/logos/` are exceptions as well: each keeps the license
of its source (CC0, CC BY 4.0, CC BY-SA 4.0, MIT, GPL-3.0 or AGPL-3.0), listed file by file in
[LICENSES.md](src/profed/components/client/static/logos/LICENSES.md). The logos are trademarks of their owners and only mark the service a profile field
points to.

See [CONTRIBUTING.md](CONTRIBUTING.md) for details.

