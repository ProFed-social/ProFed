import ast
import importlib
import sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1])
target = Path(sys.argv[2])
sys.path.insert(0, str(root))

import profed.topics as registry

components_dir = root / "profed" / "components"
variables = {name: value["name"] for name, value in vars(registry).items() if isinstance(value, dict) and "name" in value}
topic_names = sorted(set(variables.values()))

helpers = {"publish_incoming": ("pub", "incoming_activities"),
           "publish_local_delivery": ("pub", "local_delivery"),
           "publish_bookmark": ("pub", "bookmarks"),
           "scale_image": ("pub", "media"),
           "box_image": ("pub", "media"),
           "download": ("pub", "media"),
           "emit_uploaded": ("pub", "media"),
           "make_instance_key": ("sub", "instance")}

activity = ["Create", "Update", "Delete", "Follow", "Accept", "Reject", "Undo", "Like", "EmojiReact", "Announce", "Block"]
claim = ["attempting", "succeeded", "failed", "not_found", "tombstone"]
verbs = {"users": ["created", "updated", "profile_edited", "avatar_changed", "header_changed", "cv_changed",
                   "keys_generated", "deleted"],
         "person": ["created", "updated", "deleted"],
         "accounts": ["created", "updated", "followers_changed", "following_changed", "statuses_changed", "deleted"],
         "known_accounts": ["created", "updated", "followers_changed", "following_changed", "statuses_changed", "deleted"],
         "remote_actors": ["discovered"],
         "raw_activities": activity, "activities": activity, "deliverable_activities": activity,
         "incoming_activities": activity, "resolved_activities": activity, "local_delivery": activity,
         "resolution": claim, "reactions_resolution": claim, "known_server_resolution": claim,
         "me_link_resolution": claim, "link_preview_resolution": claim,
         "account_resolution": ["attempting", "request_succeeded", "request_failed", "request_not_found",
                                "request_tombstone", "resolved", "unresolved"],
         "statuses": ["Create", "Update", "Delete", "Announce", "Like"],
         "timeline": ["Create", "Update", "Delete", "Announce", "Like"],
         "followers": ["requested", "accepted", "rejected", "deleted"],
         "bookmarks": ["added", "removed"],
         "deliveries": ["queued", "attempting", "failed", "done", "gave_up"],
         "media": ["uploaded", "variants_added", "deleted"],
         "instance": ["set"],
         "unknown_actors": ["discovered_url", "discovered_acct"],
         "known_servers": ["discovered", "observed", "updated", "lost"],
         "me_links": ["verified", "unverified", "gone", "deleted"],
         "link_previews": ["fetched", "absent", "gone", "deleted"],
         "preferences": ["updated"],
         "oauth_apps": ["created"],
         "oauth_codes": ["issued", "consumed"],
         "oauth_tokens": ["issued", "revoked"]}

descriptions = {"users": "Domänenereignisse des Nutzerprofils (UserProfile)",
                "person": "lokaler Nutzer als ActivityPub-Person, ohne Private Key",
                "accounts": "Mastodon-Account eines lokalen Nutzers",
                "known_accounts": "Mastodon-Account, lokal und entfernt, mit Zählern",
                "remote_actors": "entfernter Actor mit publicKey",
                "raw_activities": "ausgehende AP-Activity, unveredelt",
                "activities": "ausgehende AP-Activity, veredelt (Erwähnungen, Links)",
                "deliverable_activities": "ausgehende AP-Activity mit fertigen Vorschaubildern",
                "incoming_activities": "eingehende AP-Activity, roh",
                "resolved_activities": "eingehende AP-Activity mit aufgelöstem Actor",
                "local_delivery": "AP-Activity für einen lokalen Empfänger",
                "resolution": "Claim und Ergebnis je Objekt-URI, Runde und Versuch",
                "reactions_resolution": "Claim und Ergebnis je Reaktions-Collection, Runde und Versuch",
                "account_resolution": "Auflöse-Vorgang je Account: Requests und Ergebnis",
                "known_server_resolution": "Claim und Ergebnis je Host, Runde und Versuch",
                "me_link_resolution": "Claim und Ergebnis je rel=me-Link, Runde und Versuch",
                "link_preview_resolution": "Claim und Ergebnis je Link-URL, Runde und Versuch",
                "statuses": "Status-Inhalt eigener Beiträge, ohne Account",
                "timeline": "Status-Inhalt eigener und eingehender Beiträge, ohne Account",
                "followers": "Follow-Kante zwischen zwei Actors",
                "bookmarks": "Lesezeichen-Kante zwischen Actor und Objekt",
                "deliveries": "Zustellauftrag und Zustellstatus",
                "media": "Medien-Metadaten und Varianten",
                "instance": "Schlüsselmaterial der Instanz",
                "unknown_actors": "noch nicht aufgelöster Actor, als URL oder acct",
                "known_servers": "bekannter Server mit erkannter Software und Features",
                "me_links": "rel=me-Link mit Prüfergebnis",
                "link_previews": "Link-Vorschau mit Prüfergebnis",
                "preferences": "Benutzereinstellungen",
                "oauth_apps": "OAuth-Anwendungen",
                "oauth_codes": "OAuth-Autorisierungscodes",
                "oauth_tokens": "OAuth-Tokens"}

groups = {"schnittstellen": "HTTP-Schnittstellen", "domaene": "Domäne", "activitypub": "ActivityPub", "mastodon": "Mastodon"}
topic_group = {"bookmarks": "schnittstellen", "preferences": "schnittstellen", "oauth_apps": "schnittstellen",
               "oauth_codes": "schnittstellen", "oauth_tokens": "schnittstellen",
               "users": "domaene", "media": "domaene", "instance": "domaene", "known_servers": "domaene",
               "me_links": "domaene", "link_previews": "domaene",
               "followers": "activitypub", "person": "activitypub",
               "remote_actors": "activitypub", "raw_activities": "activitypub",
               "activities": "activitypub", "deliverable_activities": "activitypub",
               "incoming_activities": "activitypub", "resolved_activities": "activitypub",
               "local_delivery": "activitypub",
               "accounts": "mastodon", "known_accounts": "mastodon", "statuses": "mastodon", "timeline": "mastodon"}
state_owner = {"resolution": "activity_resolver", "reactions_resolution": "reaction_collections",
               "account_resolution": "account_resolver", "unknown_actors": "account_resolver",
               "known_server_resolution": "known_servers", "me_link_resolution": "me_links",
               "link_preview_resolution": "link_previews", "deliveries": "delivery_distributor"}
component_group = {"client": "schnittstellen", "api_c2s": "schnittstellen", "api_s2s": "schnittstellen",
                   "profile_importer": "domaene", "instance_actor": "domaene", "known_servers": "domaene", "me_links": "domaene",
                   "link_previews": "domaene",
                   "user_person": "activitypub", "person_activities": "activitypub", "polish_activities": "activitypub",
                   "preview_activities": "activitypub", "delivery_splitter": "activitypub",
                   "delivery_distributor": "activitypub", "local_delivery": "activitypub",
                   "activity_resolver": "activitypub", "normalize_reactions": "activitypub",
                   "reaction_collections": "activitypub", "actor_extractor": "activitypub",
                   "account_resolver": "activitypub", "follow_handler": "activitypub", "accept_handler": "activitypub",
                   "person_account": "mastodon", "local_accounts": "mastodon", "remote_accounts": "mastodon",
                   "own_statuses": "mastodon", "own_timeline": "mastodon", "incoming_timeline": "mastodon"}
requests = {"client": ("Mastodon-API", ["GET · POST · DELETE an api_c2s", "lokal in-process, sonst HTTPS"]),
            "api_c2s": ("OIDC-Anmeldung", ["GET Discovery und JWKS", "POST Token"]),
            "profile_importer": ("Profil-Import", ["GET Profilseite: h-card, h-resume", "GET Avatar- und Header-Bild"]),
            "known_servers": ("NodeInfo", ["GET /.well-known/nodeinfo", "GET NodeInfo-Dokument, bedingt"]),
            "me_links": ("HTML", ["GET verlinkte Seite für rel=me", "signiert, bedingt"]),
            "link_previews": ("HTML und oEmbed", ["GET Seite: OpenGraph, Meta", "GET oEmbed-JSON, bedingt"]),
            "activity_resolver": ("ActivityPub", ["GET Objekte und replies-Collections", "signiert"]),
            "account_resolver": ("WebFinger und ActivityPub", ["GET WebFinger (JRD)", "GET Actor-Dokument, signiert"]),
            "reaction_collections": ("ActivityPub", ["GET Reaktions-Collections"]),
            "delivery_distributor": ("ActivityPub-Zustellung", ["GET Actor-Dokument für die Inbox",
                                                                "POST Activity an die Inbox",
                                                                "signiert mit dem Nutzerschlüssel"])}
order = ["client", "api_c2s", "api_s2s",
         "profile_importer", "user_person", "person_activities", "polish_activities", "preview_activities",
         "delivery_splitter", "delivery_distributor", "local_delivery", "activity_resolver", "normalize_reactions",
         "reaction_collections", "actor_extractor", "account_resolver", "follow_handler", "accept_handler",
         "instance_actor", "known_servers", "me_links", "link_previews",
         "own_statuses", "own_timeline", "incoming_timeline", "person_account", "local_accounts", "remote_accounts"]


def component_of(path):
    parts = path.relative_to(components_dir).parts
    return (f"api_{parts[1]}", parts[2:]) if parts[0] == "api" and len(parts) > 2 else (parts[0], parts[1:])


def label_of(parts):
    return ".".join(parts)[:-len(".py")]


def aliases_of(tree):
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                local = alias.asname or alias.name
                if node.module == "profed.topics" and alias.name in variables:
                    found[local] = variables[alias.name]
                elif node.module.startswith("profed.topics.") and node.module.endswith("_topic") and alias.name == "topic":
                    found[local] = importlib.import_module(node.module).topic["name"]
    return found


def topic_of(expression, aliases, where):
    if isinstance(expression, ast.Name) and expression.id in aliases:
        return [aliases[expression.id]]
    if isinstance(expression, ast.Name) and expression.id == "topic" and where == ("link_previews", ("objects.py",)):
        return ["activities", "resolved_activities"]
    raise SystemExit(f"unresolved projection topic in {where}: {ast.unparse(expression)}")


edges = defaultdict(set)
http_users = set()
components = set()

for path in sorted(components_dir.rglob("*.py")):
    source = path.read_text()
    tree = ast.parse(source)
    aliases = aliases_of(tree)
    component, parts = component_of(path)
    components.add(component)
    label = label_of(parts)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if (isinstance(node, ast.ImportFrom) and node.module == "profed.http.client" and any(a.name == "HttpClient" for a in node.names)
                or isinstance(node, ast.Import) and any(a.name == "httpx" for a in node.names)
                or isinstance(node, ast.ImportFrom) and node.module == "httpx"):
            http_users.add(component)
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else None
        if name == "build_projection":
            argument = next((keyword.value for keyword in node.keywords if keyword.arg == "topic"), node.args[0] if node.args else None)
            for topic in topic_of(argument, aliases, (component, parts)):
                edges[(component, "sub", topic)].add(label)
        elif name == "topic" and isinstance(node.func, ast.Attribute) and node.args and isinstance(node.args[0], ast.Constant):
            text = " ".join(lines[node.lineno - 1:node.lineno + 1])
            kind = "sub" if ".subscribe(" in text or ".last_snapshot(" in text else "pub"
            edges[(component, kind, node.args[0].value)].add(label)
        elif name in helpers:
            kind, topic = helpers[name]
            edges[(component, kind, topic)].add(label)


def groups_using(topic):
    return {component_group.get(component) for component, kind, name in edges if name == topic}


problems = [f"bus call in the api entry: {e}" for e in edges if e[0] == "api"]
components.discard("api")
http_users.discard("api")
problems += [f"component without group: {c}" for c in sorted(components - set(component_group))]
problems += [f"group for unknown component: {c}" for c in sorted(set(component_group) - components)]
placed = set(topic_group) | set(state_owner)
problems += [f"topic without group: {t}" for t in sorted(set(topic_names) - placed)]
problems += [f"group for unknown topic: {t}" for t in sorted(placed - set(topic_names))]
problems += [f"topic in two groups: {t}" for t in sorted(set(topic_group) & set(state_owner))]
problems += [f"topic without verbs: {t}" for t in sorted(set(topic_names) - set(verbs))]
problems += [f"topic without description: {t}" for t in sorted(set(topic_names) - set(descriptions))]
problems += [f"http block mismatch: {sorted(http_users ^ set(requests))}"] if http_users != set(requests) else []
problems += [f"unknown topic on edge: {e}" for e in edges if e[2] not in topic_names]
problems += [f"component missing in order: {c}" for c in sorted(components - set(order))]
problems += [f"topic away from its users: {t} in {topic_group[t]}, used in {sorted(groups_using(t))}"
             for t in sorted(set(topic_group) & set(topic_names)) if topic_group[t] not in groups_using(t)]
if problems:
    raise SystemExit("\n".join(problems))

collisions = components & set(topic_names)


def topic_id(name):
    return f"{name}_topic" if name in collisions else name


def group_of_topic(name):
    return topic_group.get(name) or component_group[state_owner[name]]


def topic_node(name):
    chunks = [verbs[name][index:index + 4] for index in range(0, len(verbs[name]), 4)]
    listed = "<br/>".join(" · ".join(chunk) for chunk in chunks)
    return f'{topic_id(name)}@{{ shape: h-cyl, label: "<b>{name}</b><br/><small>{listed}</small>" }}'


def http_node(component):
    title, lines = requests[component]
    return f'{component}_http@{{ shape: lean-r, label: "<b>{title}</b><br/><small>{"<br/>".join(lines)}</small>" }}'


classes = ["  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338",
           "  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00",
           "  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140",
           "  classDef outside fill:#ffffff,stroke:#777777,color:#222222",
           "  classDef io fill:#ffffff,stroke:#2f6e78,color:#0f3338,stroke-dasharray: 4 3"]

legend = ["    l_writer[Komponente]",
          '    l_topic@{ shape: h-cyl, label: "<b>Topic: Inhalt</b><br/><small>Verben</small>" }',
          "    l_reader[Komponente]",
          '    l_state@{ shape: h-cyl, label: "<b>Topic: Arbeitsstand</b><br/><small>Verben</small>" }',
          "    l_client[Komponente]",
          '    l_http@{ shape: lean-r, label: "<b>HTTP-Anfragen nach außen</b><br/><small>Art der Anfragen</small>" }',
          '    l_browser@{ shape: curv-trap, label: "Browser, App" }',
          '    l_remote@{ shape: st-rect, label: "entfernte Server" }',
          "    l_writer -- schreibt --> l_topic",
          '    l_topic -- "liest, Beschriftung = Projektionsdatei" --> l_reader',
          "    l_client -. HTTP .-> l_http",
          "    class l_writer,l_reader,l_client component",
          "    class l_topic topic",
          "    class l_state state",
          "    class l_browser,l_remote outside",
          "    class l_http io"]

outside = {"client": ('browser@{ shape: curv-trap, label: "Browser" }', "  browser -. HTTP .-> client"),
           "api_c2s": ('apps@{ shape: curv-trap, label: "andere Clients<br/>(Mastodon-Apps)" }',
                       '  apps -. "Mastodon-API" .-> api_c2s'),
           "api_s2s": ('fediverse@{ shape: st-rect, label: "Fediverse" }',
                       '  fediverse -. "ActivityPub · WebFinger · NodeInfo" .-> api_s2s')}


def diagram(direction, shown, topics, detailed, with_legend, quiet=frozenset()):
    lines = ["---", "config:", "  layout: elk", "---", f"flowchart {direction}"] + classes
    if with_legend:
        lines += ['  subgraph legende["Legende"]'] + legend + ["  end"]
    lines += [f"  {outside[c][0]}" for c in order if c in shown and c in outside]
    for group, title in groups.items():
        members = ([f"{c}[{c}]" for c in order if c in shown and component_group[c] == group]
                   + [http_node(c) for c in order if c in shown and c in requests and c not in quiet and component_group[c] == group]
                   + [topic_node(t) if detailed else f'{topic_id(t)}@{{ shape: h-cyl, label: "{t}" }}'
                      for t in topic_names if t in topics and group_of_topic(t) == group])
        if members:
            lines += [f'  subgraph {group}["{title}"]'] + [f"    {m}" for m in members] + ["  end"]
    lines += [outside[c][1] for c in order if c in shown and c in outside]
    if "client" in shown:
        lines.append("  client -.-> client_http -.-> api_c2s" if "api_c2s" in shown else "  client -.-> client_http")
    lines += [f"  {c} -.-> {c}_http" for c in order if c in shown and c in requests and c not in quiet and c != "client"]
    for component in order:
        if component not in shown:
            continue
        lines += [f"  {component} --> {topic_id(t)}"
                  for (writer, kind, t) in sorted(edges) if writer == component and kind == "pub" and t in topics]
        lines += [(f'  {topic_id(t)} -- "{"<br/>".join(sorted(edges[(reader, kind, t)]))}" --> {component}'
                   if detailed else f"  {topic_id(t)} --> {component}")
                  for (reader, kind, t) in sorted(edges) if reader == component and kind == "sub" and t in topics]
    lines.append(f"  class {','.join(c for c in order if c in shown)} component")
    content = [topic_id(t) for t in topic_names if t in topics and t in topic_group]
    state = [topic_id(t) for t in topic_names if t in topics and t in state_owner]
    lines += [f"  class {','.join(content)} topic"] if content else []
    lines += [f"  class {','.join(state)} state"] if state else []
    used = [name for c, name in (("client", "browser"), ("api_c2s", "apps"), ("api_s2s", "fediverse")) if c in shown]
    lines += [f"  class {','.join(used)} outside"] if used else []
    blocks = [f"{c}_http" for c in order if c in shown and c in requests and c not in quiet]
    lines += [f"  class {','.join(blocks)} io"] if blocks else []
    lines += [f"  style {group} fill:#f4f4f4,stroke:#bbbbbb" for group in groups
              if any(component_group[c] == group for c in shown) or any(group_of_topic(t) == group for t in topics)]
    lines += ["  style legende fill:#ffffff,stroke:#999999,stroke-dasharray: 4 3"] if with_legend else []
    return "\n".join(lines) + "\n"


def touched(view):
    return {t for (c, k, t) in edges if c in view}


overview_components = {"client", "api_c2s", "api_s2s", "polish_activities", "preview_activities", "delivery_splitter",
                       "delivery_distributor", "local_delivery", "activity_resolver", "incoming_timeline",
                       "own_statuses", "own_timeline"}
overview_topics = {"raw_activities", "activities", "deliverable_activities", "deliveries", "local_delivery",
                   "incoming_activities", "resolved_activities", "statuses", "timeline"}
views = [("Profil und Identität",
          "Wie ein lokaler Nutzer entsteht: Profil-Import, die ActivityPub-Person und das Schlüsselmaterial der Instanz.",
          {"profile_importer", "user_person", "person_activities", "instance_actor"}),
         ("Ausgehend",
          "Vom eigenen Beitrag bis zur Zustellung, und wie eigene Beiträge zu Mastodon-Statuses werden.",
          {"polish_activities", "preview_activities", "delivery_splitter", "delivery_distributor", "local_delivery",
           "own_statuses", "own_timeline"}),
         ("Eingehend",
          "Was mit einer Activity aus dem Fediverse geschieht: Auflösung, Reaktionen, Follows und die Timeline.",
          {"activity_resolver", "normalize_reactions", "reaction_collections", "follow_handler", "accept_handler",
           "incoming_timeline"}),
         ("Accounts und Actors",
          "Wie lokale und entfernte Accounts entstehen und unbekannte Actors aufgelöst werden.",
          {"person_account", "local_accounts", "remote_accounts", "actor_extractor", "account_resolver"}),
         ("Hilfsdienste",
          "Server-Erkennung, Prüfung der rel=me-Links und Link-Vorschauen: Worker mit eigenem Claim-Topic.",
          {"known_servers", "me_links", "link_previews"}),
         ("Client und Mastodon-API",
          "Was die Mastodon-API liest und schreibt, und wie der Client und andere Clients mit ihr sprechen.",
          {"client", "api_c2s"}),
         ("ActivityPub-Schnittstelle",
          "Was die ActivityPub-Schnittstelle für andere Server bereitstellt und was sie aus der Inbox weitergibt.",
          {"api_s2s"})]

uncovered = components - set().union(*(view for _, _, view in views))
if uncovered:
    raise SystemExit(f"components in no view: {sorted(uncovered)}")

(target / "profed-topic-graph-components.mermaid").write_text(
    diagram("TB", components, set(topic_names), True, True).replace(
        "flowchart TB\n",
        "flowchart TB\n"
        "  %% ProFed – Gesamtkarte der Komponenten und Topics, erzeugt aus dem Code mit topicflow.py (im Projekt).\n"
        "  %% Einstieg, Teilansichten und Topic-Tabelle: profed-topic-graph.md\n", 1))


def listed(items):
    return ", ".join(items) if items else "–"


def fenced(text):
    return ["```mermaid", text.rstrip("\n"), "```", ""]


table = (["# ProFed – Topic-Graph",
          "",
          "Wie die Komponenten von ProFed über Topics zusammenarbeiten, erzeugt aus dem Code mit `topicflow.py` "
          "(liegt im Projekt; Aufruf `python3 topicflow.py <src-Verzeichnis> <Zielverzeichnis>`), "
          "Code-Stand Runde X2 mit Deadlock-Korrektur, 2026-12-15. "
          "Die Übersicht zeigt den Hauptweg eines Beitrags, die Teilansichten erzählen je eine Geschichte, "
          "die Tabellen am Ende dienen zum Nachschlagen. Die Gesamtkarte mit allen Komponenten und Topics in einem "
          "Bild steht in `profed-topic-graph-components.mermaid`.",
          "",
          "Komponenten sprechen nur über Topics miteinander. Jedes Topic ist ein Log im Message-Bus (PostgreSQL); "
          "wer liest, baut daraus eine Projektion, beim Start immer neu. Die Beschriftung einer Lesekante nennt die "
          "Datei der Projektion, relativ zur Komponente unter `src/profed/components/`.",
          "",
          "## Legende",
          ""]
         + fenced("---\nconfig:\n  layout: elk\n---\nflowchart LR\n" + "\n".join(classes) + "\n" + "\n".join(line[2:] for line in legend))
         + ["## Übersicht",
            "",
            "Der Hauptweg: eigene Beiträge vom Client bis zur Zustellung, fremde Beiträge vom Fediverse bis in die "
            "Timeline, und die lokale Zustellung an Empfänger auf derselben Instanz.",
            ""]
         + fenced(diagram("LR", overview_components, overview_topics, False, False, frozenset({"api_c2s"}))))
for title, intro, view in views:
    table += [f"## {title}", "", intro, ""] + fenced(diagram("LR", view, touched(view), True, False))
table += ["## Topics",
          "",
          "„Arbeitsstand“ heißt: Das Topic hält Claims, Aufträge oder Zwischenstände eines Workers, keinen "
          "Inhalt. Im Graphen ist es violett und steht in der Gruppe seines Workers.",
          "",
          "| Topic | Gruppe | Inhalt | Verben | geschrieben von | gelesen von (Projektion) |",
          "|---|---|---|---|---|---|"]
for name in sorted(topic_names, key=lambda n: (list(groups).index(group_of_topic(n)), n in state_owner, n)):
    writers = sorted(c for (c, k, t) in edges if t == name and k == "pub")
    readers = sorted(f"{c} ({', '.join(sorted(edges[(c, k, t)]))})" for (c, k, t) in edges if t == name and k == "sub")
    group = "Arbeitsstand" if name in state_owner else groups[topic_group[name]]
    table.append(f"| `{name}` | {group} | {descriptions[name]} | {', '.join(verbs[name])} | "
                 f"{listed([f'`{w}`' for w in writers])} | {listed(readers)} |")
table += ["",
          "## Anfragen nach außen",
          "",
          "| Komponente | Art | Anfragen |",
          "|---|---|---|"]
table += [f"| `{c}` | {requests[c][0]} | {'; '.join(requests[c][1])} |" for c in order if c in requests]
(target / "profed-topic-graph.md").write_text("\n".join(table) + "\n")

print(len(components), "Komponenten,", len(topic_names), "Topics,", len(edges), "Kanten,", len(requests), "I/O-Blöcke")
