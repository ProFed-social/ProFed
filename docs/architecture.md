# Architecture

This document describes how ProFed works on the inside, and why it is built that way. If you
want to contribute more than a small fix, it is the best place to start.

How ProFed talks to other servers is a different topic. You find it in
[architecture_outwards.md](architecture_outwards.md).

## What ProFed Has to Cope With

Three requirements shaped the architecture more than anything else.

**ProFed runs at very different sizes.** One person wants to run a server for themselves, on a
small host and in their spare time. A company or a big community wants to serve many users
from a cloud environment. Both should use the same software.

**Other servers are slow, broken or gone.** A federated system constantly talks to machines
that nobody here controls. Some take seconds to answer, some never do. Our users should not
have to wait for them.

**The code has to stay manageable.** Resolving accounts, building timelines, checking links,
delivering posts: these are many different jobs. You should be able to understand and change
one of them without having all the others in your head.

## The Basic Idea

ProFed is an **event-sourcing modular monolith**.

- *Modular*: ProFed consists of many small components, and each of them does one job.
- *Monolith*: they all live in one code base and are installed as one package. By default,
  they also run in a single process.
- *Event sourcing*: we don't store the current state of things, but everything that has
  happened. The current state is calculated from that.

The combination is what makes both sizes possible. For a small server, you start everything
at once and have a single process to look after. For a big one, you start several processes on
one or more servers, choose which components run in each of them, and run components more than once
if you like. The components don't notice the difference, because they never talk to each other
directly.

```mermaid
flowchart LR
    classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
    classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
    T@{ shape: h-cyl, label: "Topic" }
    A[Component A] -- publishes --> T
    T -- subscribes --> B[Component B]
    T -- subscribes --> C[Component C]
    B --> P1[(Projection of B)]
    C --> P2[(Projection of C)]
    class A,B,C component
    class T topic
```

### Components

A component is a Python package in `src/profed/components`. Examples are `api`, which answers
requests, `link_previews`, which fetches previews for links, and `delivery_distributor`, which
sends activities to other servers. [components.md](components.md) describes how to write one.

The web client is a component too, but a special one. It doesn't use the message bus at all. It
talks to the rest of ProFed through the API, like any other client would.

### Topics and the Message Bus

A topic is a list of events in the order in which they happened. Events are only appended, and
they are never changed. The message bus stores the topics and tells the subscribers when there
is something new.

**The topics are the truth.** Everything else in the database can be calculated from them.

### Projections

An event log is a good memory, but a bad place to look something up. So each component builds the
tables it needs from the topics it is interested in. Such a set of tables is called a projection.
Two components may well store the same information, each in the shape that suits it best.

## An Example: Someone Writes a Post

```mermaid
flowchart TD
    classDef component fill:#e8f0f3,stroke:#2f6e78,color:#0f3338
    classDef topic fill:#fff3df,stroke:#c79100,color:#3a2a00
    api
    raw_activities@{ shape: h-cyl, label: "raw_activities" }
    activities@{ shape: h-cyl, label: "activities" }
    statuses@{ shape: h-cyl, label: "statuses" }
    timeline@{ shape: h-cyl, label: "timeline" }
    deliverable_activities@{ shape: h-cyl, label: "deliverable_activities" }
    deliveries@{ shape: h-cyl, label: "deliveries" }
    other([Other servers])

    api --> raw_activities --> polish_activities --> activities
    activities --> own_statuses --> statuses --> own_timeline --> timeline --> api
    activities --> preview_activities --> deliverable_activities --> delivery_splitter
    delivery_splitter --> deliveries --> delivery_distributor --> other

    class api,polish_activities,own_statuses,own_timeline,preview_activities component
    class delivery_splitter,delivery_distributor component
    class raw_activities,activities,statuses,timeline,deliverable_activities,deliveries topic
```

The blue boxes are components, the yellow tubes are topics. This is only a small part of the system. The
[topic graph](topic-graph.md) shows all of it.

The `api` component writes the new post to the topic `raw_activities` and answers the request.
Everything else happens after that. One branch brings the post to the timeline, the other one
to the servers of the followers. If one of these servers is down, only the last step has to try
again. The author doesn't notice any of it.

## Principles

These are the decisions the rest of the system relies on. If one of them stands in the way of
your idea, please talk to us. Maybe there is another way, and maybe the principle needs to change.

### Requests Don't Wait

A request handler looks into its projections, puts the answer together and sends it. If the request
changes something, the handler publishes an event to a topic, and other components take it from
there. The handler doesn't wait for them, and certainly not for other servers. If some information is
missing, the answer contains what we know now, and a component gets the rest in the background. The
next request will have it.

This keeps ProFed fast, no matter how slow the rest of the network is. It also protects us: if a
request could make ProFed contact another server, anybody could use that to keep it busy.

The one exception is the login, because ProFed has to ask the OpenID Connect provider.

### Components Talk Through Topics

Components don't import each other, and they don't call each other over HTTP. If a component needs
to know something, it subscribes to a topic.

That's why you can change a component without looking at all the others, and why it doesn't matter
if they run in the same process or on different machines, once or several times.

The web client is the exception, because it uses the API. When both run in the same process, its
requests just skip the network.

### Projections Are Rebuilt on Every Start

A projection stays in the database when ProFed stops. But when it starts again, ProFed throws
the old projection away and builds a new one from the topics. So never put anything into a
projection that can't be calculated from the topics. It will be gone after the next start.

In return, we don't need migrations for these tables. If you want to change a projection, you
change the code and restart. A bug in a projection doesn't leave any damage behind either, because
the corrected version starts from scratch.

### The Message Bus Can Be Replaced

At the moment, there is one implementation of the message bus, and it uses PostgreSQL. That's a
good fit for small servers, because they need a database anyway. It doesn't have to stay the only
one. So please use the message bus only through its interface, and don't rely on PostgreSQL being
behind it.

### One Way to Do a Thing

If there is a mechanism for a task, we use it everywhere, even if a shortcut would be possible in a
special case. Two ways to do the same thing are two ways to get it wrong.

### Easy When Small, Possible When Big

Installing ProFed on a small server has to be easy, also at a small web host. That's why we avoid
requirements that are hard to meet there, for example additional subdomains.

A big installation may take more work. Nobody expects to run a cloud environment without knowing
what they are doing. But the effort has to stay reasonable, and nothing in the design should make it
impossible. If you add something that only works with a single process, it breaks this promise.

## Growing and Staying Available

ProFed stores two kinds of data:

- **The bus** holds the topics. All processes share it, and it is the one that needs a backup.
- **The components' data** are the projections. They can be calculated again at any time.

On a small server, both can live in the same database, because they use separate schemata. In a bigger
setup, you put them into different databases, or on different servers.

There are two ways to use more than one process, and you can combine them:

- **Distribute the components.** Each process runs some of them. The setting `run` in the section
  `[profed]` decides which ones.
- **Run the same components several times.** Then each process needs a components database of its own,
  because each of them builds its own projections. They still share the bus. With a load balancer in
  front, this gives you a hot failover: every process is up to date all the time, and if one of them
  dies, the others just carry on.

When a component can't go on, for example because its database connection broke, the whole process ends.
That is on purpose, because a process that keeps answering with old data would be worse. So run ProFed
under something that starts it again, like the Docker setup does.

The processes share only the bus and the uploaded media files, so there are no caches to keep in sync.
The limit is what the message bus can handle, and that is one more reason to keep it replaceable.

Components that run several times will sometimes do the same work. An event that is derived from another
one can carry an ID that is calculated from its source. The bus stores each ID only once, so the second
result is simply dropped.

The same trick decides who talks to other servers, for example to fetch a link preview or to verify a link
in a profile. Before a component asks, it claims the work with an event that has such an ID. Only one claim
is stored, and only the process that wrote it asks. The result goes to the same topic, together with the
time of the next look. So nobody asks twice, also after a restart, and a server that doesn't answer is asked
less and less often. The code for that is in `profed/federation/rounds.py` and `profed/federation/claims.py`.
A new component of this kind only brings its topic, the table of what to look at, and a function that looks
once.

## What It Costs

No architecture is free. This is what we pay:

- **Information arrives with a delay.** Shortly after a change, parts of the system may still show
  the old state.
- **Starting takes longer** the more history there is, because the projections have to be rebuilt.
  Until that is done, ProFed answers requests with `503`. We are working on snapshots, so that a
  projection doesn't have to start from the very first event.
- **Information is stored more than once**, because each component keeps its own view.
- **Following a process through the code takes practice.** There is no function that calls all the steps
  one after the other. Look at which component publishes to a topic and which ones subscribe to it.

We think that this is a good deal for a federated system. The network around us works that way anyway.
