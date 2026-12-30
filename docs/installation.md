# Installing ProFed with Docker

This guide installs one ProFed instance on one host: the whole application in a single
container, a reverse proxy in front of it, and two separate PostgreSQL instances behind it.
Everything needed is in `deploy/docker/`.

## What you need

- A host with Docker and the Compose plugin, reachable from the internet on ports 80 and 443.
  If your Docker daemon runs without root, read [Rootless Docker](#rootless-docker) first —
  those two ports are the part that needs privileges.
- A domain name pointing at that host. The domain is part of every account name and every
  object URL this instance publishes, so **choose it before the first start and do not change
  it afterwards**.
- An OpenID Connect provider for logins. ProFed does not manage passwords; accounts come from
  your provider. A Nextcloud instance works and is what the reference installation uses.
- An account named `admin` at that provider, for the instance's administrator — see
  [The administrator account](#the-administrator-account).
- Optionally, **a profile page of your own, marked up with microformats2**, from which ProFed
  imports your profile — see [Your profile](#your-profile). Without one, you write your profile
  in the web client after the first login.

## Your profile

You can write your profile in the web client: *Edit profile* in the menu, or the link on your
own profile page. A new account lands there after its first login. Alternatively, the
`profile_importer` component fetches an HTML page of yours, reads the microformats2 markup in it
and builds your profile from that. A complete working example, which the reference installation
uses, is at

    https://www.okunah.de/profed_profile/

**The username must match your provider.** The importer builds the username from the page, by
default from `p-given-name` and `p-family-name` as `{given-name}_{family-name}`;
`PROFED_USERNAME` in `.env` overrides it, either with a plain name or with another template
over the page's own values. Whatever it ends up being has to be identical to
what your OpenID Connect provider sends as the `preferred_username` claim — ProFed uses that
claim as the account name at login and falls back to `sub` if the provider does not send one.
If the two differ, the login succeeds and lands on an account that has no profile.

**Names ending in `_` are reserved for organizations.** ProFed marks an organization with a
trailing underscore (`@amce_@example.org`, `@press.amce_@example.org`), so no person's account
name may end in one. Configure your provider so it never issues such a `preferred_username`;
ProFed refuses the login with `403 reserved_username` if it does.

### What the importer reads

The page needs one `h-resume` or, without a resume, one `h-card`. Inside an `h-resume`, a
`p-contact` pointing at an `h-card` supplies everything the resume itself does not say.

| Markup | Becomes |
| --- | --- |
| `p-given-name`, `p-family-name`, `p-additional-name` | The username, and the display name when there is no `p-name`. |
| `p-name` | The display name. |
| `p-summary`, else `p-note` | The profile summary; HTML is kept and sanitised. |
| `u-photo` | The avatar. |
| `u-featured`, else `u-x-header` | The header image. |
| `rel="me"` links | The profile fields, named after the link text, or the hostname if there is none. Other instances verify these links against your page. |
| `p-experience`, `p-education` | The resume entries. |
| `p-skill` | The skill list. |
| `u-x-project`, else `p-project` | The project list. |
| `h-cite` children of the `h-resume` | References. |

An experience, education or project entry is read for `p-name`, `dt-start`, `dt-end`, `u-url`,
`p-description` or `e-description`, each `p-technology`, and `p-org` or `p-location` as the
organisation. A `u-x-project` link inside an entry that points at a project on the same page
(`href="#proj-…"`) attaches that project's name to the entry.

A reference (`h-cite`) is read for `p-author` — itself an `h-card` with `p-name`, `p-job-title`
and `p-org` — plus `e-content`, `u-url` and `p-x-verification`.

For orientation, the example page above yields a profile with 17 experience entries, 3
education entries, 60 skills, 7 projects, 14 references and 12 `rel="me"` fields.

The importer is not part of the application container. It runs as a job of its own, once at
installation time and from then on on a schedule — see
[Keeping the profile up to date](#keeping-the-profile-up-to-date).

## The two databases, and why

ProFed keeps its data in two PostgreSQL instances with very different jobs.

**The bus** holds the topics — the event log that is the system of record — and the key-value
store, which holds the active login sessions. It also holds the instance's signing key. This
is the one database that must be durable: lose it and you lose the instance's identity, its
history and every federation relationship it has.

**The components database** holds the projections: the tables every component builds by
reading the topics. It is derived data, and the component manager drops and recreates every
component schema on each start, which is why the compose file gives it a tmpfs instead of a
volume.

This split is what keeps several instances independent of each other. **Each ProFed container
needs its own components database**, so that a restart of one container cannot disturb
another. Nothing but the bus is shared, and the bus is a single PostgreSQL instance that
everybody reads and appends to — so there is no cache to invalidate, no projection to
replicate and no synchronisation between instances to get wrong. The sessions are in the bus
too, so they survive a restart and are valid whichever container a load balancer picks.

## Quick start

    git clone https://codeberg.org/ProFed/ProFed.git
    cd ProFed/deploy/docker
    cp env.example .env

Edit `.env`:

| Variable | What it is |
| --- | --- |
| `PROFED_DOMAIN` | The public domain of this instance, without scheme. |
| `PROFED_PROXY_TOKEN` | A random string the proxy sends with every request. `openssl rand -hex 32`. |
| `PROFED_BUS_PASSWORD` | A random password for the `profed` role in the bus. |
| `PROFED_COMPONENTS_PASSWORD` | A different random password for the components database. The two databases have nothing to do with each other and should not share a credential. |
| `PROFED_USERNAME` | Your account name, identical to the `preferred_username` your provider sends. |
| `PROFED_PROFILE_URL` | The URL of your microformats2 profile page. |
| `PROFED_OIDC_ISSUER` | Your OpenID Connect provider, e.g. `https://cloud.example.org`. |
| `PROFED_OIDC_CLIENT_ID` | The client id your provider issued for this instance. |
| `PROFED_OIDC_CLIENT_SECRET` | The matching secret. |
| `PROFED_CLIENT_ID` | Empty for now; filled in after the first start. |
| `PROFED_CLIENT_SECRET` | Empty for now; filled in after the first start. |

In your provider, register `https://<your domain>/oauth/callback` as the redirect URI.

Then start it:

    docker compose up -d --build

Caddy obtains a certificate for `PROFED_DOMAIN` on its own, which needs the domain to resolve
to this host already.

## First start: the web client's own credentials

The web client talks to the API as an OAuth client, so it needs a client id and secret of its
own. Register it once the stack is up:

    curl -s -X POST https://<your domain>/api/v1/apps \
         -H 'Content-Type: application/json' \
         -d '{"client_name": "ProFed Web",
              "redirect_uris": "https://<your domain>/auth/callback",
              "scopes": "read write"}'

Copy `client_id` and `client_secret` from the answer into `PROFED_CLIENT_ID` and
`PROFED_CLIENT_SECRET` in `.env`, then restart the application container:

    docker compose up -d profed

The credentials live in the bus, so this step is needed once per instance, not once per start.

## First start: your profile

Import your profile page once:

    docker compose --profile tools run --rm profile-importer

The job reads the page, writes your profile and your avatar into the instance and exits. It
needs the bus and the media volume, nothing else — no components database, no HTTP surface of
its own. A run takes a few seconds, and a few hundred milliseconds of that is the application
starting up.

The running instance picks the profile up from the bus by itself; there is no need to restart
it.

## The administrator account

Every instance has an administrator account. Its name is `[profed] admin_username`, `admin`
unless you set it otherwise — in a configuration file, or as `PROFED_PROFED__ADMIN_USERNAME` in
the environment of the `profed` service (see [Configuration](#configuration)).

**Create this account at your OpenID Connect provider as part of the installation**, like any
other account, with a password of its own. ProFed creates the matching profile on its first
start: the display name `<your domain> ProFed Administrator`, the note
`Administrator account at <your domain>` and a field with the instance's address. Change it in
the web client like any other profile.

**Do not use it as your own account.** Log in with it only to administrate the instance. It is
the owner of the moderation organization `@mod_@<your domain>`, so it moderates, and every
version of ProFed may give it more rights.

On every start ProFed

1. creates the administrator account if it does not exist,
2. founds `mod_` if it does not exist,
3. makes the administrator the owner of `mod_` if it is not.

Changing `admin_username` and restarting therefore hands the instance over: the new
administrator owns `mod_` from then on, and the old account stays as an ordinary account.
`mod_` itself cannot be renamed, deleted or given away.

The owner and the members of `mod_` are the moderators. They may delete any organization and
offer any organization to a new owner, who has to accept. Managers of `mod_` keep the list of
moderators without moderating themselves, as managers do in every organization.

Appoint moderators as members on the management page of `mod_`, or through the API with an access
token of the administrator. Look up the id of `mod_`, then add a member:

    curl -s -H "Authorization: Bearer <token>" https://<your domain>/api/profed/organizations
    curl -s -X PUT -H "Authorization: Bearer <token>" \
         https://<your domain>/api/profed/organizations/<id of mod_>/roles/<username>/member

## Profile pictures

`PATCH /api/v1/accounts/update_credentials` takes `avatar` and `header` as files, for a person and
for an organization alike, and so does `PATCH /api/profed/organizations/<id>`. JPEG, PNG, WebP and
GIF (its first frame) are accepted up to `image_size_limit`. These form fields go with them:

| Field | Meaning |
|---|---|
| `profed_avatar_crop`, `profed_header_crop` | The part to keep as `x,y,width` in pixels of the upright picture. The avatar is square, the header three times as wide as high. An app that shows the picture adds the size it saw, `x,y,width,picture width,picture height`; the server then notices when the app did not turn the picture upright. |
| `profed_avatar_keep_private`, `profed_header_keep_private` | `true` keeps the GPS position and the serial numbers of camera and lens. |
| `profed_remove_avatar`, `profed_remove_header` | `true` takes the picture off the profile. `DELETE /api/v1/profile/avatar` and `/header` do the same. |

In the web client the section *Pictures* of the profile editor does all this: choose a file, drag and
zoom it until the frame shows the right part, and save.

Only the chosen part is stored. Without a crop the server cuts the largest square from the middle
of an avatar and leaves a header as it is. Everything else in the metadata, such as copyright,
author, licence and description, stays in the picture and in its scaled versions. This needs
`exiftool`, which the image contains. Without it ProFed still accepts pictures, but stores them
without metadata unless private metadata is to be kept and the picture needs no cropping.

## Pictures, videos and recordings in posts

`POST /api/v2/media`, and `/api/v1/media` alike, takes the GPS position and the serial numbers of
camera and lens out of a JPEG, PNG, WebP or GIF before it is stored. What phones append to a picture,
such as a second image or a short video, goes as well, because it may carry a position of its own; a
picture that needs the second image for its HDR effect shows as an ordinary one afterwards.
Copyright, author, licence, description and all other metadata stay, and the pixels are not touched;
an animation keeps moving. The form field `profed_keep_private` with the value `true` keeps the file
exactly as it came. In the web client this is the checkbox *Keep GPS position and serial numbers in
the files*, which appears as soon as a post has a picture, a video or a recording.

This needs `exiftool` as well. Without it, or when `exiftool` cannot read the metadata of a picture,
ProFed draws the picture anew without any metadata instead of storing a position by accident.

Videos and sound recordings follow the same rule. A file without a position is stored exactly as it
came. Otherwise `exiftool` takes the position out of MP4, MOV and M4A, and picture, sound, title and
all other metadata stay. What `exiftool` cannot write, such as WebM, Ogg, MP3 and FLAC, and the GPS
track that drones and action cameras record along with the film, `ffmpeg` leaves out by packing the
file anew. Picture and sound are copied, not encoded again, but subtitles inside the file get lost
then. When neither tool can make sure that no position is left, the upload is refused with
`invalid_recording`; with `profed_keep_private` it goes through.

PDF files are stored as they come.

The description of a file can be changed after the upload with `PUT /api/v1/media/:id` and the field
`description`, like on Mastodon. It applies to posts written from then on; what is already published
keeps the description it was published with.

## Deleting files

A post that is deleted leaves its files behind, because other posts may show them as well. In the web
client the page *Media* lists all files that somebody has uploaded and says which posts, messages and
profile pictures use them. What nothing uses can be deleted there, one by one or all at once. The menu
of a post also offers *Delete with files*. It deletes the post together with the files that nothing
else shows.

A file counts as unused when it is older than a day, because apps upload a file before they send the
post it belongs to. The setting `media_unused_after_hours` in the section `[api]` changes that.

Apps can use `DELETE /api/v1/media/:id` and the parameter `delete_media` of `DELETE
/api/v1/statuses/:id`, like on Mastodon. The list is at `GET /api/profed/media`, with `unused=true`
only what is unused, `GET /api/profed/media/totals` counts the files, and `DELETE
/api/profed/media/unused` deletes everything unused.

The component `media_files` removes the files from the disk, together with their smaller versions. If
your configuration lists the components in `run`, add it there. Without it the files stay on the disk
until it runs.

## Pictures in apps for Friendica

Apps that know the photo albums of Friendica find them here as well. Below `/api/friendica/` they can
list, upload, describe and delete pictures, as
[Friendica describes it](https://docs.friendi.ca/develop/spec/api/friendica). ProFed does not store
albums. It has three of them, and where a picture is used decides which one it is in:

| Album | Pictures |
| --- | --- |
| `Profile Photos` | The picture and the banner of the profile. |
| `Unused` | What *Delete all unused* would delete. Deleting this album deletes these pictures. |
| `Wall Photos` | All others, also those that were just uploaded. |

The other two albums cannot be deleted, none can be renamed, and a picture cannot be moved. A picture
that a post or the profile shows cannot be deleted here, which is different from Friendica. Besides
what Friendica says about a picture, the field `profed` names the posts that show it. Videos,
recordings and documents are not in the albums; they are in the list at `GET /api/profed/media`.

## Acting for an organization

The owner and the members of an organization act for it: they post, follow, like and share as
the organization, and they edit its profile. Managers keep the list of members and nothing else;
a manager who wants to post for the organization makes themselves a member as well. Owning an
organization does not by itself make anyone act for its suborganizations; the owner may make
themselves a member of them.

When an account that may act for at least one organization signs in to an app, ProFed asks whom
to sign in as. The page shows the account itself and each of its organizations with name, handle
and avatar, and the app then holds a token for the chosen identity. That token stays valid as long
as the account is owner or member and the organization exists; afterwards the app has to sign in
again. The page belongs to the web client at `/sign-in-as`, so an instance that runs the API
without the web client cannot offer the choice.

The web client itself always signs in as the person, by adding `profed_identity=person` to
`/oauth/authorize`; any other app may do the same. Its avatar button at the top right then switches
between the person and the organizations it acts for.

The page `/organizations` follows that choice. For the person it lists every organization the
account has a role in, and founding there makes an organization of its own. Acting for an
organization, it lists the direct children of that organization and the offers made to it, and
founding makes a suborganization of it. Only the owner and the managers may do that. The API behind
the page does the same: `GET` and `POST /api/profed/organizations` and
`GET /api/profed/organizations/offers` go by whom the token acts for, and `parent` in the `POST` names
another organization.

From there, owner and members open the editor of an organization's profile, including its industry
from ISIC Rev. 5 (`GET /api/profed/industries`) and its countries and languages by name
(`GET /api/profed/countries`, `GET /api/profed/languages`), and owner and managers open its
management page: members, managers, suborganizations, and for the owner the handle, handing over
and deleting. A manager who is not a member can't act for the organization and therefore founds its
suborganizations on that page.

The actor document of an organization names its parent and its direct children
(`parentOrganization`, `subOrganization`). An account shows such a relation only when both sides name
each other and live on the same host. The profile page `/@<handle>` marks an organization up as an
`h-card` with `p-org` (appendix B of `architecture_outwards.md`) and every profile page carries a
schema.org description as JSON-LD. With a person's token,

    curl -s -X POST -H "Authorization: Bearer <token>" \
         https://<your domain>/api/profed/organizations/<id>/token

hands out a token for the organization that ends together with the person's token.

The owner may change the handle on the management page, or with

    curl -s -X PUT -H "Authorization: Bearer <token>" -d name=<new part> \
         https://<your domain>/api/profed/organizations/<id>/name

where `<new part>` is what stands before the first `.` or the final `_`. The old handle leads to the new
one until somebody else takes it (section 3.8 of `architecture_outwards.md`). A handle given up by
renaming or deleting is locked for 365 days, for its former holder as well. Set
`organization_name_lock_days` in the section `[api]` to another number of days, or to `0` for no lock;
the change also applies to handles that are locked already.

An organization is handed over on the management page as well, to a user name or to the handle of
another organization. The person, or the owner or a manager of that organization, finds the offer on
the page `/organizations`, chooses the handle there and accepts or declines. The same with the API:

    curl -s -X POST -H "Authorization: Bearer <token>" -d to=<user name or handle> \
         https://<your domain>/api/profed/organizations/<id>/transfer
    curl -s -X POST -H "Authorization: Bearer <token of the recipient>" -d name=<new part> \
         https://<your domain>/api/profed/organizations/<id>/transfer/accept

Without `name` the organization keeps its part of the handle. Section 3.9 of
`architecture_outwards.md` describes the rules.

A post for an organization names the member who wrote it, but only towards other ProFed servers;
every other server sees the organization alone (section 3.5 of `architecture_outwards.md`). The
switch "Show who posted" in the organization's editor turns this off. Which member wrote a post is
recorded either way.

## Keeping the profile up to date

Your page is the source, so the instance has to come back to it. The job is idempotent — a run
that finds nothing changed emits no event and logs `Profile for <username> is unchanged` — so
it can simply run on a schedule. ProFed does not schedule it itself; that is the host's job.
`deploy/systemd/` has the two units for it:

    sudo cp deploy/systemd/profed-profile-import.* /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl enable --now profed-profile-import.timer

Adjust `WorkingDirectory=` in the service unit to wherever you cloned the repository. The
timer runs once a day with up to an hour of jitter, and `Persistent=true` makes it catch up a
run that fell into a downtime. Check it with

    systemctl list-timers profed-profile-import.timer
    journalctl -u profed-profile-import.service

Under a rootless daemon the same two files work as user units: copy them to
`~/.config/systemd/user/`, use `systemctl --user` instead of `sudo systemctl`, and run
`loginctl enable-linger $USER` so the timer also fires while you are not logged in.

Once a day is a deliberate choice rather than a technical limit. The importer currently
fetches the whole page on every run and decides afterwards whether anything changed; it sends
no `If-None-Match`. Running it every few minutes would therefore hammer the source server for
nothing.

On Kubernetes this is a `CronJob` with the same image and the same command, and nothing else
about the installation changes.

## Configuration

ProFed reads its configuration in four layers, each overriding the one before:
`/etc/profed.ini`, `~/.config/profed.ini` and `./profed.ini`, then the environment, then the
command line.

Everything that is the same in every installation is therefore in `deploy/docker/profed.ini`,
which the compose file mounts read-only at `/etc/profed.ini`: which database each part talks
to, the pool sizes, the media paths, the web client's scope. `.env` holds only what is
specific to your installation — the domain, the secrets, your profile — and reaches the
application as environment variables. Anything in the file can be overridden without editing
it, by adding the matching variable to a service or a flag to its command.

The file says nothing about which components to run, because the application container runs
the built-in default set. The import job is the exception and names its one component on the
command line: `--profed.run=profile_importer`. Note that `[profed] run` replaces the default
rather than extending it, so an installation that wants one extra component has to list them
all.

An environment variable is named `PROFED_<SECTION>__<KEY>`, uppercase, with **two**
underscores between section and key:

    PROFED_MESSAGE_BUS__HOST=bus        # [message_bus] host = bus
    PROFED_WEB_SERVER__DOMAIN=…         # [web_server] domain = …

Section names are normalised: a `-` in a section name becomes `_`, so a `[web-server]` section
in an older configuration file and `PROFED_WEB_SERVER__*` end up in the same place.

Which part talks to which database:

| Section | Database |
| --- | --- |
| `[message_bus]` | bus, schema `public` |
| `[key_value_store]` | bus, its own `key_value` schema |
| `[database]` | components |
| `[<component>]` | components |

`[message_bus]`, `[key_value_store]` and every component section take the same connection
settings — `host`, `port`, `database`, `user`, `password`, `pool_min_size`, `pool_max_size` —
and each of them falls back to `[database]` for whatever it does not say itself. That is the
whole mechanism behind the split above: the bus and the key-value store name their own host,
and the components inherit the rest.

`pool_max_size` is the number of connections ProFed opens at most, 10 unless you say otherwise.
During a start it needs all of them at once. Sections with the same connection settings share
one pool, so an installation with a single database gets by with 10 connections altogether.
Sections that differ in anything, be it only the pool size, each get a pool of their own. More
connections do not make ProFed faster, so on a database server that you share with others there
is no reason to raise the number.

When the database does not answer, or has no connection left, ProFed waits for it, at the start as
well as later on. After `connection_timeout` seconds, 10 unless you say otherwise, it gives up and
ends with an error. Whatever runs it is supposed to start it again: `restart: unless-stopped` in the
compose file, `Restart=on-failure` and `RestartSec=10` in a systemd unit, or Kubernetes. A request
that needs the database waits just as long. Only when the connection is lost while ProFed writes
something, it does not wait but ends at once, because it cannot know what has been written.

`listen_host` is `0.0.0.0` in `profed.ini`. The port is not published to the host, so only
containers on the same compose network can reach it; if you would rather bind it narrowly,
set it to the address the application has on that network.

## Why a reverse proxy is not optional

The application refuses every request that does not arrive through a proxy. It answers

- `400 HTTPS required` when the request carries no `X-Forwarded-Proto: https`, and
- `403 Missing or invalid proxy token` when `X-Internal-Token` does not match
  `proxy_token`.

Both headers are set by the bundled Caddy configuration. Setting `proxy_token` to an empty
string disables the token check; the HTTPS header is always required.

The proxy also serves two paths from disk, because the application has no routes for them:

- `/static/*` — the web client's stylesheets, scripts, fonts and icons, from the
  `profed-static` volume.
- `/media/*` — uploaded files, from the `profed-media` volume.

The application container mounts both volumes read-write, because uploads are written through
it; the proxy mounts the same volumes read-only, because serving a file does not need more.
On every start the application synchronises the static files from the installed package into
the volume: files that changed are replaced, and files that an upgrade removed are deleted, so
the volume never accumulates leftovers from an older version.

## Behind an existing proxy

If the host already terminates TLS, drop the bundled proxy:

    docker compose up -d --build --scale caddy=0

Publish the application port instead by adding to the `profed` service:

    ports:
      - "127.0.0.1:8000:8000"

and point your proxy at it. Whatever serves `/static` and `/media` has to read those two
volumes; with a proxy outside Docker, replace them with bind mounts to directories on the
host. An nginx server block:

    location /static/ {
        alias /srv/profed/static/;
    }

    location /media/ {
        alias /srv/profed/media/;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host              $host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Internal-Token  <your proxy token>;
    }

## Rootless Docker

A rootless daemon cannot bind ports below 1024, so the bundled Caddy service cannot do its
job: it needs port 80 for the ACME challenge and port 443 to serve. Install without it,
following [Behind an existing proxy](#behind-an-existing-proxy), and let the host's own web
server terminate TLS.

The volumes themselves need no privileges. A named volume is created from the image's content
and ownership at the mount point, and the image already owns `/srv/static` and
`/var/lib/profed/media` as its own unprivileged user, so nothing in the stack writes as root.
The tmpfs for the components database is fine as well.

What does change is who owns the files on the host side. A rootless daemon maps the container's
users into your subordinate uid range, so files written inside the container do not belong to
your account outside it. That is invisible as long as only containers touch them — but a web
server running on the host, serving `/static` and `/media`, is outside. Give that case bind
mounts to directories in your home instead of named volumes, and run the application container
as the container's root by adding to the `profed` service:

    user: "0:0"

Under a rootless daemon that is your own unprivileged account on the host, so the files land
with your ownership and your web server can read them.

## What happens during a start

On the first start the application creates the topic tables in the bus. On every start it
drops and rebuilds all component schemas from those topics. The application starts serving
HTTP **before** that is finished, and during the window it answers requests that need a
projection with `503 Not ready yet` or, where a table does not exist yet, with `500`. The
window is short on a fresh instance — about one and a half seconds with an empty bus — and
grows with the amount of history in the topics.

Two consequences:

- Do not point a health check or a load balancer at a content page. There is no readiness
  endpoint yet.
- A container restart costs a full projection rebuild. That is the price of needing no
  synchronisation between instances, and it is why the components database is a tmpfs:
  rebuilding from the bus is the normal case, so it should be fast.

## Several ProFed containers

Scale by adding a second application container **with its own components database**, not by
pointing two containers at one. Copy the `profed` and `components` services under new names,
give the new application container its own `PROFED_DATABASE__HOST`, and let both keep the same
`bus`. Then put a load balancer in front of them.

## Backup

Back up the bus. That is the whole list.

Restoring it restores the instance: every projection is rebuilt from the topics on the next
start. Two things are not in it and need to be kept separately: the `profed-media` volume,
whose files are referenced from the topics but not contained in them, and `.env`, which holds
the proxy token, the database passwords and the OAuth credentials.

The components database needs no backup at all.

## Upgrading

    git pull
    docker compose up -d --build

The static files are synchronised from the new image on start, and the projections are rebuilt
from the bus, so an upgrade that changes a projection needs no migration step. A change to the
topics themselves is a different matter and will be called out in the release notes.

## Troubleshooting

| Symptom | Cause |
| --- | --- |
| `400 HTTPS required` | The request did not arrive through the proxy, or the proxy does not set `X-Forwarded-Proto: https`. |
| `403 Missing or invalid proxy token` | `X-Internal-Token` does not match `proxy_token`. |
| `404` for everything under `/static/` | The proxy is not serving the `profed-static` volume, or the application container has not started yet and the volume is still empty. |
| Login works but the profile is empty | The import job has not run yet, or the username from the profile page is not the one your provider sends as `preferred_username`. |
| `403 reserved_username` at login | The provider sent a `preferred_username` (or, without one, a `sub`) that ends in `_`. Those names belong to organizations. |
| `404` for `/sign-in-as` after login | The account may act for an organization, but the web client is not running on this instance to ask whom to sign in as. |
| An app is logged out after a change of roles | Its token was for an organization, and the account is no longer its owner or member. |
| `[profile_importer] 'url' is required` | `PROFED_PROFILE_URL` is empty. |
| `ERROR asyncio Task was destroyed but it is pending!` at the end of an import run | Known and harmless: the process does not close its database pools before it exits. The exit code is `0` and the import itself went through; check the line above it in the journal. |
| `DatabaseUnavailable: no connection to the database within 10.0 s` | The error right before it in the log names the reason. `ConnectionRefusedError`: the database does not run. `TooManyConnectionsError`: the server has no free connections left, for you or for anyone else. Lower `pool_max_size`, or find out who holds them: `SELECT usename, count(*) FROM pg_stat_activity GROUP BY usename`. |
| `schema "api" does not exist` in the log during a start | A request arrived before the API had rebuilt its projections. Harmless once the start is finished. |
| Everyone is logged out after a restart | The key-value store is pointing at the components database, which is a tmpfs and comes up empty. Point `[key_value_store]` at the bus. |
