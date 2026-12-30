# Topic Graph

This document shows which component writes to which topic and which component reads it. If you are new
here, start with the [architecture document](architecture.md). It explains what components, topics and
projections are.

The diagrams each tell a part of the story. The tables at the end are for looking things up, and
[this picture](topic-graph.svg) shows everything at once.

Which component appears in which diagram, and in which box, is decided here by hand. The arrows, and who writes
and reads a topic in the tables, come from the code: `python3 scripts/topicflow.py` brings them up to date and says
what is missing. A test compares both, so a change to the topics that isn't shown here makes it fail.

## How to Read the Diagrams

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  a[Component]
  t@{ shape: h-cyl, label: "Topic with content" }
  s@{ shape: h-cyl, label: "Topic with the state of work" }
  b[Component]
  net([Outside of ProFed])
  a -- writes --> t -- reads --> b
  b <-- reads and writes --> s
  b -. HTTP .-> net
  class a,b component
  class t topic
  class s state
  class net outside
```

Yellow topics hold content. Violet topics hold the state of some work, for example which deliveries are still
open. Several processes that run the same component coordinate themselves with them. A double line with two heads
means that a component writes to a topic and reads it, too.

The component `api` appears twice, because it has two very different sides: one for clients and one for other
servers.

The large grey boxes show which language is spoken where:

- **HTTP Interfaces**: where browsers, apps and other servers talk to ProFed, and what only the API for
  clients needs, for example logins and bookmarks.
- **Domain**: what ProFed itself knows about, for example users, organizations, media and links.
- **ActivityPub**: actors and activities, our own and those from other servers.
- **Mastodon**: accounts and statuses, the way the Mastodon API shows them.

Some components translate from one language to another, so they stand between the boxes. For example,
`user_person` turns a user into an ActivityPub actor, and `person_account` turns that actor into an account for
the Mastodon API. The boxes are in the big picture and in the first two diagrams below. The others show only a
small part, and the boxes wouldn't make it any clearer.

## Overview

The main path of a post: how our own posts get into the timeline and to other servers, and how posts from
other servers get into the timeline.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart TB
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  classDef box fill:#f7f7f7,stroke:#bbbbbb,color:#222222
  subgraph interfaces["HTTP Interfaces"]
    client["client"]
    api_c2s["api (clients)"]
    api_s2s["api (servers)"]
  end
  subgraph activitypub["ActivityPub"]
    polish_activities["polish_activities"]
    preview_activities["preview_activities"]
    delivery_splitter["delivery_splitter"]
    delivery_distributor["delivery_distributor"]
    local_delivery["local_delivery"]
    activity_resolver["activity_resolver"]
    t_activities@{ shape: h-cyl, label: "activities" }
    t_deliverable_activities@{ shape: h-cyl, label: "deliverable_activities" }
    t_deliveries@{ shape: h-cyl, label: "deliveries" }
    t_incoming_activities@{ shape: h-cyl, label: "incoming_activities" }
    t_local_delivery@{ shape: h-cyl, label: "local_delivery" }
    t_raw_activities@{ shape: h-cyl, label: "raw_activities" }
    t_resolved_activities@{ shape: h-cyl, label: "resolved_activities" }
  end
  subgraph mastodon["Mastodon"]
    own_timeline["own_timeline"]
    t_statuses@{ shape: h-cyl, label: "statuses" }
    t_timeline@{ shape: h-cyl, label: "timeline" }
  end
  own_statuses["own_statuses"]
  incoming_timeline["incoming_timeline"]
  browser([Browser])
  apps([Mastodon apps])
  net([Other servers])
  t_activities --> api_c2s
  polish_activities --> t_activities
  t_activities --> preview_activities
  t_activities --> own_statuses
  t_deliverable_activities --> api_s2s
  preview_activities --> t_deliverable_activities
  t_deliverable_activities --> delivery_splitter
  delivery_splitter --> t_deliveries
  delivery_distributor <--> t_deliveries
  api_s2s --> t_incoming_activities
  local_delivery --> t_incoming_activities
  t_incoming_activities --> activity_resolver
  delivery_distributor --> t_local_delivery
  t_local_delivery --> local_delivery
  activity_resolver --> t_local_delivery
  api_c2s --> t_raw_activities
  t_raw_activities --> polish_activities
  activity_resolver --> t_resolved_activities
  t_resolved_activities --> incoming_timeline
  t_statuses --> api_c2s
  t_statuses --> own_timeline
  own_statuses --> t_statuses
  t_timeline --> api_c2s
  t_timeline --> api_s2s
  own_timeline --> t_timeline
  incoming_timeline --> t_timeline
  delivery_distributor -. "delivers activities" .-> net
  activity_resolver -. "fetches objects" .-> net
  browser --> client -. "HTTP API" .-> api_c2s
  apps -. "HTTP API" .-> api_c2s
  net -. "ActivityPub" .-> api_s2s
  class client,api_c2s,api_s2s,polish_activities,preview_activities,delivery_splitter,delivery_distributor,local_delivery,activity_resolver,own_statuses,own_timeline,incoming_timeline component
  class t_activities,t_deliverable_activities,t_incoming_activities,t_local_delivery,t_raw_activities,t_resolved_activities,t_statuses,t_timeline topic
  class t_deliveries state
  class net,browser,apps outside
  class interfaces,activitypub,mastodon box
```

## Persons and Organizations

How local actors come into being. Persons are created by the profile importer or in the profile editor,
organizations through the API. Both end up as an ActivityPub actor and as an account for the Mastodon API.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  classDef box fill:#f7f7f7,stroke:#bbbbbb,color:#222222
  subgraph interfaces["HTTP Interfaces"]
    api_c2s["api (clients)"]
  end
  subgraph domain["Domain"]
    profile_importer["profile_importer"]
    t_media@{ shape: h-cyl, label: "media" }
    t_organizations@{ shape: h-cyl, label: "organizations" }
    t_users@{ shape: h-cyl, label: "users" }
  end
  subgraph activitypub["ActivityPub"]
    person_activities["person_activities"]
    organization_activities["organization_activities"]
    t_organization_actors@{ shape: h-cyl, label: "organization_actors" }
    t_person@{ shape: h-cyl, label: "person" }
    t_raw_activities@{ shape: h-cyl, label: "raw_activities" }
  end
  subgraph mastodon["Mastodon"]
    t_accounts@{ shape: h-cyl, label: "accounts" }
  end
  user_person["user_person"]
  organization_actor["organization_actor"]
  person_account["person_account"]
  organization_account["organization_account"]
  api_c2s <--> t_media
  profile_importer <--> t_media
  api_c2s <--> t_organizations
  t_organizations --> organization_actor
  api_c2s --> t_users
  profile_importer <--> t_users
  t_users --> user_person
  t_organization_actors --> organization_activities
  organization_actor --> t_organization_actors
  t_organization_actors --> organization_account
  t_person --> person_activities
  user_person --> t_person
  t_person --> person_account
  api_c2s --> t_raw_activities
  person_activities --> t_raw_activities
  organization_activities --> t_raw_activities
  t_accounts --> api_c2s
  person_account --> t_accounts
  organization_account --> t_accounts
  class api_c2s,profile_importer,user_person,organization_actor,person_activities,organization_activities,person_account,organization_account component
  class t_accounts,t_media,t_organization_actors,t_organizations,t_person,t_raw_activities,t_users topic
  class interfaces,domain,activitypub,mastodon box
```

## Outgoing Activities

From a new activity to its delivery. Recipients on the same server get theirs through `local_delivery`,
without a detour over the network.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  polish_activities["polish_activities"]
  preview_activities["preview_activities"]
  delivery_splitter["delivery_splitter"]
  delivery_distributor["delivery_distributor"]
  local_delivery["local_delivery"]
  own_statuses["own_statuses"]
  own_timeline["own_timeline"]
  t_activities@{ shape: h-cyl, label: "activities" }
  t_deliverable_activities@{ shape: h-cyl, label: "deliverable_activities" }
  t_deliveries@{ shape: h-cyl, label: "deliveries" }
  t_followers@{ shape: h-cyl, label: "followers" }
  t_incoming_activities@{ shape: h-cyl, label: "incoming_activities" }
  t_instance@{ shape: h-cyl, label: "instance" }
  t_known_servers@{ shape: h-cyl, label: "known_servers" }
  t_local_delivery@{ shape: h-cyl, label: "local_delivery" }
  t_media@{ shape: h-cyl, label: "media" }
  t_organization_actors@{ shape: h-cyl, label: "organization_actors" }
  t_organizations@{ shape: h-cyl, label: "organizations" }
  t_person@{ shape: h-cyl, label: "person" }
  t_raw_activities@{ shape: h-cyl, label: "raw_activities" }
  t_remote_actors@{ shape: h-cyl, label: "remote_actors" }
  t_statuses@{ shape: h-cyl, label: "statuses" }
  t_timeline@{ shape: h-cyl, label: "timeline" }
  t_unknown_actors@{ shape: h-cyl, label: "unknown_actors" }
  t_users@{ shape: h-cyl, label: "users" }
  net([Other servers])
  polish_activities --> t_activities
  t_activities --> preview_activities
  t_activities --> own_statuses
  preview_activities --> t_deliverable_activities
  t_deliverable_activities --> delivery_splitter
  delivery_splitter --> t_deliveries
  delivery_distributor <--> t_deliveries
  t_followers --> delivery_splitter
  local_delivery --> t_incoming_activities
  t_instance --> polish_activities
  t_instance --> delivery_distributor
  delivery_distributor <--> t_known_servers
  delivery_distributor --> t_local_delivery
  t_local_delivery --> local_delivery
  preview_activities <--> t_media
  t_organization_actors --> polish_activities
  t_organizations --> delivery_distributor
  t_person --> polish_activities
  t_raw_activities --> polish_activities
  t_remote_actors --> polish_activities
  own_statuses --> t_statuses
  t_statuses --> own_timeline
  own_timeline --> t_timeline
  polish_activities --> t_unknown_actors
  t_users --> delivery_distributor
  delivery_distributor -. "delivers activities" .-> net
  class polish_activities,preview_activities,delivery_splitter,delivery_distributor,local_delivery,own_statuses,own_timeline component
  class t_activities,t_deliverable_activities,t_followers,t_incoming_activities,t_instance,t_known_servers,t_local_delivery,t_media,t_organization_actors,t_organizations,t_person,t_raw_activities,t_remote_actors,t_statuses,t_timeline,t_users topic
  class t_deliveries,t_unknown_actors state
  class net outside
```

## Incoming Activities

What happens to an activity from another server on its way to the timeline.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  activity_resolver["activity_resolver"]
  normalize_reactions["normalize_reactions"]
  reaction_collections["reaction_collections"]
  incoming_timeline["incoming_timeline"]
  t_incoming_activities@{ shape: h-cyl, label: "incoming_activities" }
  t_instance@{ shape: h-cyl, label: "instance" }
  t_known_servers@{ shape: h-cyl, label: "known_servers" }
  t_local_delivery@{ shape: h-cyl, label: "local_delivery" }
  t_reactions_resolution@{ shape: h-cyl, label: "reactions_resolution" }
  t_resolution@{ shape: h-cyl, label: "resolution" }
  t_resolved_activities@{ shape: h-cyl, label: "resolved_activities" }
  t_timeline@{ shape: h-cyl, label: "timeline" }
  net([Other servers])
  t_incoming_activities --> activity_resolver
  t_incoming_activities --> normalize_reactions
  reaction_collections --> t_incoming_activities
  t_instance --> activity_resolver
  normalize_reactions --> t_known_servers
  activity_resolver --> t_local_delivery
  reaction_collections <--> t_reactions_resolution
  activity_resolver <--> t_resolution
  activity_resolver --> t_resolved_activities
  normalize_reactions --> t_resolved_activities
  t_resolved_activities --> reaction_collections
  t_resolved_activities --> incoming_timeline
  incoming_timeline --> t_timeline
  activity_resolver -. "fetches objects" .-> net
  reaction_collections -. "fetches reactions" .-> net
  class activity_resolver,normalize_reactions,reaction_collections,incoming_timeline component
  class t_incoming_activities,t_instance,t_known_servers,t_local_delivery,t_resolved_activities,t_timeline topic
  class t_reactions_resolution,t_resolution state
  class net outside
```

## Missed Posts

When a server could not reach us for some time, it gives up on the posts it had for us. `remote_outboxes` notices
that somebody whom a local account follows has been silent for longer than usual. It reads their outbox and hands on
what is missing as if it had arrived in the inbox. If something was missing, it also sends the other server the
profile of a local follower, because some servers only start to deliver again when they hear from us.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  remote_outboxes["remote_outboxes"]
  t_deliveries@{ shape: h-cyl, label: "deliveries" }
  t_followers@{ shape: h-cyl, label: "followers" }
  t_incoming_activities@{ shape: h-cyl, label: "incoming_activities" }
  t_instance@{ shape: h-cyl, label: "instance" }
  t_organization_actors@{ shape: h-cyl, label: "organization_actors" }
  t_person@{ shape: h-cyl, label: "person" }
  t_remote_actors@{ shape: h-cyl, label: "remote_actors" }
  t_remote_outbox_resolution@{ shape: h-cyl, label: "remote_outbox_resolution" }
  net([Other servers])
  remote_outboxes --> t_deliveries
  t_followers --> remote_outboxes
  remote_outboxes <--> t_incoming_activities
  t_instance --> remote_outboxes
  t_organization_actors --> remote_outboxes
  t_person --> remote_outboxes
  t_remote_actors --> remote_outboxes
  remote_outboxes <--> t_remote_outbox_resolution
  remote_outboxes -. "fetches outboxes" .-> net
  class remote_outboxes component
  class t_followers,t_incoming_activities,t_instance,t_organization_actors,t_person,t_remote_actors topic
  class t_deliveries,t_remote_outbox_resolution state
  class net outside
```

## Following and Moving

Who follows whom, and what happens when somebody moves to another server.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  follow_handler["follow_handler"]
  accept_handler["accept_handler"]
  move_handler["move_handler"]
  t_followers@{ shape: h-cyl, label: "followers" }
  t_incoming_activities@{ shape: h-cyl, label: "incoming_activities" }
  t_raw_activities@{ shape: h-cyl, label: "raw_activities" }
  t_remote_actors@{ shape: h-cyl, label: "remote_actors" }
  follow_handler --> t_followers
  accept_handler <--> t_followers
  move_handler <--> t_followers
  t_incoming_activities --> follow_handler
  t_incoming_activities --> accept_handler
  t_incoming_activities --> move_handler
  follow_handler --> t_raw_activities
  move_handler --> t_raw_activities
  t_remote_actors --> move_handler
  class follow_handler,accept_handler,move_handler component
  class t_followers,t_incoming_activities,t_raw_activities,t_remote_actors topic
```

## Accounts

How unknown actors are resolved, and how local and remote accounts get their data.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  actor_extractor["actor_extractor"]
  account_resolver["account_resolver"]
  person_account["person_account"]
  organization_account["organization_account"]
  local_accounts["local_accounts"]
  remote_accounts["remote_accounts"]
  t_account_resolution@{ shape: h-cyl, label: "account_resolution" }
  t_accounts@{ shape: h-cyl, label: "accounts" }
  t_activities@{ shape: h-cyl, label: "activities" }
  t_followers@{ shape: h-cyl, label: "followers" }
  t_incoming_activities@{ shape: h-cyl, label: "incoming_activities" }
  t_instance@{ shape: h-cyl, label: "instance" }
  t_known_accounts@{ shape: h-cyl, label: "known_accounts" }
  t_organization_actors@{ shape: h-cyl, label: "organization_actors" }
  t_person@{ shape: h-cyl, label: "person" }
  t_raw_activities@{ shape: h-cyl, label: "raw_activities" }
  t_remote_actors@{ shape: h-cyl, label: "remote_actors" }
  t_unknown_actors@{ shape: h-cyl, label: "unknown_actors" }
  net([Other servers])
  account_resolver <--> t_account_resolution
  person_account --> t_accounts
  organization_account --> t_accounts
  t_accounts --> local_accounts
  t_activities --> person_account
  t_activities --> organization_account
  t_followers --> person_account
  t_followers --> organization_account
  t_incoming_activities --> actor_extractor
  t_instance --> account_resolver
  local_accounts --> t_known_accounts
  remote_accounts --> t_known_accounts
  t_organization_actors --> organization_account
  t_person --> actor_extractor
  t_person --> person_account
  t_raw_activities --> actor_extractor
  t_remote_actors --> actor_extractor
  account_resolver --> t_remote_actors
  t_remote_actors --> remote_accounts
  actor_extractor --> t_unknown_actors
  t_unknown_actors --> account_resolver
  account_resolver -. "WebFinger, actors" .-> net
  class actor_extractor,account_resolver,person_account,organization_account,local_accounts,remote_accounts component
  class t_accounts,t_activities,t_followers,t_incoming_activities,t_instance,t_known_accounts,t_organization_actors,t_person,t_raw_activities,t_remote_actors topic
  class t_account_resolution,t_unknown_actors state
  class net outside
```

## Helpers

Workers that look at other servers and web pages, and the key of the instance.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  known_servers["known_servers"]
  me_links["me_links"]
  link_previews["link_previews"]
  instance_actor["instance_actor"]
  t_activities@{ shape: h-cyl, label: "activities" }
  t_instance@{ shape: h-cyl, label: "instance" }
  t_known_server_resolution@{ shape: h-cyl, label: "known_server_resolution" }
  t_known_servers@{ shape: h-cyl, label: "known_servers" }
  t_link_preview_resolution@{ shape: h-cyl, label: "link_preview_resolution" }
  t_link_previews@{ shape: h-cyl, label: "link_previews" }
  t_me_link_resolution@{ shape: h-cyl, label: "me_link_resolution" }
  t_me_links@{ shape: h-cyl, label: "me_links" }
  t_organization_actors@{ shape: h-cyl, label: "organization_actors" }
  t_person@{ shape: h-cyl, label: "person" }
  t_remote_actors@{ shape: h-cyl, label: "remote_actors" }
  t_resolved_activities@{ shape: h-cyl, label: "resolved_activities" }
  net([Other servers])
  t_activities --> link_previews
  t_instance --> me_links
  instance_actor <--> t_instance
  known_servers <--> t_known_server_resolution
  known_servers <--> t_known_servers
  link_previews <--> t_link_preview_resolution
  link_previews <--> t_link_previews
  me_links <--> t_me_link_resolution
  me_links <--> t_me_links
  t_organization_actors --> me_links
  t_person --> me_links
  t_remote_actors --> me_links
  t_resolved_activities --> link_previews
  known_servers -. "NodeInfo" .-> net
  me_links -. "fetches pages" .-> net
  link_previews -. "fetches pages, oEmbed" .-> net
  class known_servers,me_links,link_previews,instance_actor component
  class t_activities,t_instance,t_known_servers,t_link_previews,t_me_links,t_organization_actors,t_person,t_remote_actors,t_resolved_activities topic
  class t_known_server_resolution,t_link_preview_resolution,t_me_link_resolution state
  class net outside
```

## Files

Pictures, videos and other files lie in the media storage, not in a topic. The topic `media` says which files there
are. When a file is deleted, `media_files` removes it from the storage, together with its smaller versions.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  api_c2s["api (clients)"]
  profile_importer["profile_importer"]
  preview_activities["preview_activities"]
  media_files["media_files"]
  t_media@{ shape: h-cyl, label: "media" }
  api_c2s <--> t_media
  profile_importer <--> t_media
  preview_activities <--> t_media
  t_media --> media_files
  class api_c2s,profile_importer,preview_activities,media_files component
  class t_media topic
```

## The API for Clients

What the API for clients reads and writes. The web client and Mastodon apps use the same interface.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  client["client"]
  api_c2s["api (clients)"]
  t_accounts@{ shape: h-cyl, label: "accounts" }
  t_activities@{ shape: h-cyl, label: "activities" }
  t_bookmarks@{ shape: h-cyl, label: "bookmarks" }
  t_followers@{ shape: h-cyl, label: "followers" }
  t_instance@{ shape: h-cyl, label: "instance" }
  t_known_accounts@{ shape: h-cyl, label: "known_accounts" }
  t_known_servers@{ shape: h-cyl, label: "known_servers" }
  t_link_previews@{ shape: h-cyl, label: "link_previews" }
  t_me_links@{ shape: h-cyl, label: "me_links" }
  t_media@{ shape: h-cyl, label: "media" }
  t_oauth_apps@{ shape: h-cyl, label: "oauth_apps" }
  t_oauth_codes@{ shape: h-cyl, label: "oauth_codes" }
  t_oauth_tokens@{ shape: h-cyl, label: "oauth_tokens" }
  t_oidc_provider@{ shape: h-cyl, label: "oidc_provider" }
  t_organizations@{ shape: h-cyl, label: "organizations" }
  t_preferences@{ shape: h-cyl, label: "preferences" }
  t_raw_activities@{ shape: h-cyl, label: "raw_activities" }
  t_statuses@{ shape: h-cyl, label: "statuses" }
  t_timeline@{ shape: h-cyl, label: "timeline" }
  t_unknown_actors@{ shape: h-cyl, label: "unknown_actors" }
  t_users@{ shape: h-cyl, label: "users" }
  oidc([OpenID Connect provider])
  t_accounts --> api_c2s
  t_activities --> api_c2s
  api_c2s <--> t_bookmarks
  api_c2s <--> t_followers
  t_instance --> api_c2s
  t_known_accounts --> api_c2s
  api_c2s <--> t_known_servers
  t_link_previews --> api_c2s
  t_me_links --> api_c2s
  api_c2s <--> t_media
  api_c2s <--> t_oauth_apps
  api_c2s <--> t_oauth_codes
  api_c2s <--> t_oauth_tokens
  api_c2s <--> t_oidc_provider
  api_c2s <--> t_organizations
  api_c2s <--> t_preferences
  api_c2s --> t_raw_activities
  t_statuses --> api_c2s
  t_timeline --> api_c2s
  api_c2s --> t_unknown_actors
  api_c2s --> t_users
  client -. "HTTP API" .-> api_c2s
  api_c2s -. login .-> oidc
  class client,api_c2s component
  class t_accounts,t_activities,t_bookmarks,t_followers,t_instance,t_known_accounts,t_known_servers,t_link_previews,t_me_links,t_media,t_oauth_apps,t_oauth_codes,t_oauth_tokens,t_oidc_provider,t_organizations,t_preferences,t_raw_activities,t_statuses,t_timeline,t_users topic
  class t_unknown_actors state
  class oidc outside
```

## The API for Other Servers

What ProFed offers to other servers, and what it does with their activities.

```mermaid
---
config:
  themeCSS: '.flowchart-link[marker-start] { stroke: white; stroke-width: 2px; filter: drop-shadow(0 1px #777) drop-shadow(0 -1px #777) drop-shadow(1px 0 #777) drop-shadow(-1px 0 #777) }'
---
flowchart LR
  classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
  classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
  classDef state fill:#eeeaf7,stroke:#6b5ca5,color:#2a2140
  classDef outside fill:#ffffff,stroke:#777777,color:#222222
  api_s2s["api (servers)"]
  t_deliverable_activities@{ shape: h-cyl, label: "deliverable_activities" }
  t_followers@{ shape: h-cyl, label: "followers" }
  t_incoming_activities@{ shape: h-cyl, label: "incoming_activities" }
  t_instance@{ shape: h-cyl, label: "instance" }
  t_known_servers@{ shape: h-cyl, label: "known_servers" }
  t_organization_actors@{ shape: h-cyl, label: "organization_actors" }
  t_person@{ shape: h-cyl, label: "person" }
  t_remote_actors@{ shape: h-cyl, label: "remote_actors" }
  t_timeline@{ shape: h-cyl, label: "timeline" }
  t_unknown_actors@{ shape: h-cyl, label: "unknown_actors" }
  net([Other servers])
  t_deliverable_activities --> api_s2s
  t_followers --> api_s2s
  api_s2s --> t_incoming_activities
  t_instance --> api_s2s
  api_s2s <--> t_known_servers
  t_organization_actors --> api_s2s
  t_person --> api_s2s
  t_remote_actors --> api_s2s
  t_timeline --> api_s2s
  api_s2s --> t_unknown_actors
  net -. "ActivityPub, WebFinger, NodeInfo" .-> api_s2s
  class api_s2s component
  class t_deliverable_activities,t_followers,t_incoming_activities,t_instance,t_known_servers,t_organization_actors,t_person,t_remote_actors,t_timeline topic
  class t_unknown_actors state
  class net outside
```

## All Topics

"ActivityPub activities" stands for Create, Update, Delete, Follow, Accept, Reject, Undo, Like, EmojiReact,
Announce and Block.

### Content

These topics hold what users and other servers have done.

| Topic | Content | Events | Written by | Read by |
|---|---|---|---|---|
| `users` | What happened to the profiles of local persons | created, updated, profile_edited, avatar_changed, header_changed, image_scaled, cv_changed, keys_generated, deleted | `api` (clients), `profile_importer` | `delivery_distributor`, `profile_importer`, `user_person` |
| `organizations` | What happened to local organizations | founded, renamed, profile_edited, image_scaled, role_granted, role_revoked, transfer_offered, transfer_accepted, transfer_declined, transfer_withdrawn, admin_configured, deleted | `api` (clients) | `api` (clients), `delivery_distributor`, `organization_actor` |
| `person` | Local persons as ActivityPub actors, without the private key | created, updated, deleted | `user_person` | `actor_extractor`, `api` (servers), `me_links`, `person_account`, `person_activities`, `polish_activities`, `remote_outboxes` |
| `organization_actors` | Local organizations as ActivityPub actors | created, updated, deleted | `organization_actor` | `api` (servers), `me_links`, `organization_account`, `organization_activities`, `polish_activities`, `remote_outboxes` |
| `instance` | Key of the instance | set | `instance_actor` | `account_resolver`, `activity_resolver`, `api` (clients), `api` (servers), `delivery_distributor`, `instance_actor`, `me_links`, `polish_activities`, `remote_outboxes` |
| `media` | Metadata and variants of media files | uploaded, described, variants_added, deleted | `api` (clients), `preview_activities`, `profile_importer` | `api` (clients), `media_files`, `preview_activities`, `profile_importer` |
| `raw_activities` | Outgoing activities as they were created | ActivityPub activities | `api` (clients), `follow_handler`, `move_handler`, `organization_activities`, `person_activities` | `actor_extractor`, `polish_activities` |
| `activities` | Outgoing activities with resolved mentions and links | ActivityPub activities | `polish_activities` | `api` (clients), `link_previews`, `organization_account`, `own_statuses`, `person_account`, `preview_activities` |
| `deliverable_activities` | Outgoing activities, media previews are ready | ActivityPub activities | `preview_activities` | `api` (servers), `delivery_splitter` |
| `incoming_activities` | Incoming activities as they arrived | ActivityPub activities, including Move | `api` (servers), `local_delivery`, `reaction_collections`, `remote_outboxes` | `accept_handler`, `activity_resolver`, `actor_extractor`, `follow_handler`, `move_handler`, `normalize_reactions`, `remote_outboxes` |
| `local_delivery` | Activities for recipients on this server | ActivityPub activities | `activity_resolver`, `delivery_distributor` | `local_delivery` |
| `resolved_activities` | Incoming activities, everything needed is resolved | ActivityPub activities | `activity_resolver`, `normalize_reactions` | `incoming_timeline`, `link_previews`, `reaction_collections` |
| `followers` | Who follows whom | requested, accepted, rejected, deleted | `accept_handler`, `api` (clients), `follow_handler`, `move_handler` | `accept_handler`, `api` (clients), `api` (servers), `delivery_splitter`, `move_handler`, `organization_account`, `person_account`, `remote_outboxes` |
| `remote_actors` | Actors on other servers with their public key | discovered | `account_resolver` | `actor_extractor`, `api` (servers), `me_links`, `move_handler`, `polish_activities`, `remote_accounts`, `remote_outboxes` |
| `accounts` | Local persons and organizations as Mastodon accounts | created, updated, followers_changed, following_changed, statuses_changed, deleted | `organization_account`, `person_account` | `api` (clients), `local_accounts` |
| `known_accounts` | All known accounts, local and remote | created, updated, followers_changed, following_changed, statuses_changed, deleted | `local_accounts`, `remote_accounts` | `api` (clients) |
| `statuses` | Our own posts as Mastodon statuses | Create, Update, Delete, Announce, Like | `own_statuses` | `api` (clients), `own_timeline` |
| `timeline` | Own and incoming posts as Mastodon statuses | Create, Update, Delete, Announce, Like | `incoming_timeline`, `own_timeline` | `api` (clients), `api` (servers) |
| `known_servers` | Known servers with their software and features | discovered, observed, updated, lost | `api` (clients), `api` (servers), `delivery_distributor`, `known_servers`, `normalize_reactions` | `api` (clients), `api` (servers), `delivery_distributor`, `known_servers` |
| `link_previews` | Previews for links | fetched, absent, gone, deleted | `link_previews` | `api` (clients), `link_previews` |
| `me_links` | Results of the `rel="me"` check | verified, unverified, gone, deleted | `me_links` | `api` (clients), `me_links` |
| `bookmarks` | Bookmarks | added, removed | `api` (clients) | `api` (clients) |
| `preferences` | Settings of the users | updated | `api` (clients) | `api` (clients) |
| `oauth_apps` | Registered apps | created | `api` (clients) | `api` (clients) |
| `oauth_codes` | Authorization codes | issued, consumed | `api` (clients) | `api` (clients) |
| `oauth_tokens` | Access tokens | issued, revoked | `api` (clients) | `api` (clients) |
| `oidc_provider` | Configuration and public keys of the OpenID Connect provider | configuration_fetched, keys_fetched | `api` (clients) | `api` (clients) |

### State of Work

These topics tell the workers what is left to do, and what has been tried already.

| Topic | Content | Events | Written by | Read by |
|---|---|---|---|---|
| `deliveries` | Deliveries to other servers and their state | queued, attempting, failed, done, gave_up | `delivery_distributor`, `delivery_splitter`, `remote_outboxes` | `delivery_distributor` |
| `unknown_actors` | Actors that have to be resolved, or resolved again | discovered_url, discovered_acct, changed_url | `actor_extractor`, `api` (clients), `api` (servers), `polish_activities` | `account_resolver` |
| `account_resolution` | State of resolving an account | attempting, request_succeeded, request_failed, request_not_found, request_tombstone, resolved, unresolved | `account_resolver` | `account_resolver` |
| `resolution` | State of fetching an object | attempting, succeeded, failed, not_found, tombstone | `activity_resolver` | `activity_resolver` |
| `reactions_resolution` | State of fetching a collection of reactions | attempting, succeeded, failed, not_found, tombstone | `reaction_collections` | `reaction_collections` |
| `remote_outbox_resolution` | State of reading the outbox of somebody who has been silent | attempting, succeeded, failed, not_found, tombstone | `remote_outboxes` | `remote_outboxes` |
| `known_server_resolution` | State of asking a server for its software | attempting, succeeded, failed, not_found, tombstone | `known_servers` | `known_servers` |
| `link_preview_resolution` | State of fetching a link preview | attempting, succeeded, failed, not_found, tombstone | `link_previews` | `link_previews` |
| `me_link_resolution` | State of checking a `rel="me"` link | attempting, succeeded, failed, not_found, tombstone | `me_links` | `me_links` |

## Requests to Other Servers

Only these components send requests to the outside, and they do it in the background. The login is the exception.

| Component | What for |
|---|---|
| `account_resolver` | WebFinger and actor documents |
| `activity_resolver` | Objects and replies |
| `delivery_distributor` | Actor documents for the inbox, delivery of activities |
| `known_servers` | NodeInfo |
| `link_previews` | Web pages with OpenGraph and meta data, oEmbed |
| `me_links` | Linked pages for `rel="me"` |
| `profile_importer` | The profile page with its pictures |
| `reaction_collections` | Collections of reactions |
| `remote_outboxes` | Outboxes of accounts that have been silent |
| `api` (clients) | Login with OpenID Connect |
