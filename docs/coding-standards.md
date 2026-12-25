# Coding Standards

**Code is communication.** Most of the time, code is read and not written: by
colleagues, by contributors we have never met, and by ourselves half a year later,
when we have forgotten everything. Today, the reader may also be an AI system. It
profits in the same way: code that communicates well takes less effort to understand,
and with an AI you can even see that on the bill. All the conventions below serve
these readers.

You don't have to learn this document by heart. If you look at the code around your
change and write yours the same way, you will get most of it right. Use this document
when you wonder why something looks the way it does.

Some of the existing code is older than these conventions. If you touch such a file, you
are welcome to bring it into line. Please don't send pull requests that only reformat
code, they make the history hard to read.

All code and all texts in the user interface are in English.

## Functional Style

ProFed is largely written in a functional style. You could also call it "programming in
expressions": a function describes what its result is, not step by step how to get
there.

```python
def visible_posts(posts, reader, blocked_authors):
    return [post
            for post in posts
            if post.is_visible_to(reader) and
               post.author not in blocked_authors]
```

Much of the rest follows from that:

- **Functions don't change their arguments.** They return a new value, and the caller
  assigns it. A function that silently modifies what it was given surprises the reader.
- **Conditional expressions** usually read better than chains of `if` and `return`.
- **Variables for intermediate results** are useful if they give a name to something
  complicated. For simple expressions they are just one more thing to remember. If the
  result is used only once, a local function can take the place of the variable.
- **Different behaviour is passed in as a function**, or as a dictionary of defaults that
  the caller can override. Boolean flags work for one decision, but the next decision
  needs a second flag, and then a third.

## No Comments

Comments are not executed, and nobody tests them. When the code changes, they stay as
they are. From then on, they lie to your face. After you have been fooled a few times,
you stop reading them, and all that is left is code that is hard to understand without
them.

So if you feel that a piece of code needs a comment, take that as a hint. A better name,
a smaller function or a different structure usually does the job. Docstrings are just
comments in disguise, so we don't use them either.

The reasons behind a decision belong in the commit message or in the
[architecture document](architecture.md).

The only comment in a file is the license header:

    # Copyright (C) <year> <your name>
    # SPDX-License-Identifier: AGPL-3.0-or-later

## Encapsulation

A leading underscore only asks nicely not to use a name. A closure really hides it.
That's why a helper that is needed by a single function lives inside that function.
Functions that share state live together in a closure, which returns the public ones:

```python
def create_registry():
    hosts = {}

    def remember(host, seen_at):
        hosts[host] = seen_at

    def last_seen(host):
        return hosts.get(host)

    return remember, last_seen


remember, last_seen = create_registry()
```

We also try to avoid constants on module level. Python doesn't protect them, so they are
global state in disguise. A function that returns the value does the same job:

```python
def public_collection():
    return "https://www.w3.org/ns/activitystreams#Public"
```

You will still find many underscores and module constants in the code. We replace them
step by step.

## Names and Imports

- Names of built-ins like `type` or `id` stay reserved for the built-ins.
- An import names its package: `from profed.topics import statuses` tells the reader more
  than `from ...topics import statuses`. A single dot for the own package is fine.
- If you have to rename an import, give it a meaningful name, not one with an underscore.
- We only add what is used right now, also known as YAGNI: "You aren't gonna need it". When
  the next step really comes, we will know better what it needs.

## Layout

The layout should show the structure of the code. That's more important to us than what is
considered usual in Python.

What fits on a line stays on that line. If it doesn't fit, every part gets a line of its
own, and the parts are aligned with each other:

```python
def deliver(activity, recipients, sender, retry_after, signature):
    return [{"activity": activity,
             "recipient": recipient,
             "sender": sender,
             "retry_after": retry_after,
             "signature": signature}
            for recipient in recipients
            if recipient != sender]
```

The limit is 120 characters, but it is a soft one. A few characters more are better than a
confusing line break.

Operators stay at the end of the line, so that the operands line up. In a condition, they line
up behind the `if`, as in the first example above. If they would then be at the same position
as the body of the `if`, a second space after `if` keeps the two apart:

```python
def accepts(message, known_hosts, blocked_hosts):
    if  (message.host in known_hosts and
         message.host not in blocked_hosts):
        return message.is_signed()
    return False
```

Similar assignments and keyword arguments may be aligned with spaces if that makes the
similarity visible.

There is no comma after the last element, and a file ends with one blank line.

## SQL

SQL follows the same idea. Keywords are uppercase. Each clause gets its own line, and what belongs to it is indented
below. `AND` and `OR` stay at the end of the line, like the operators in Python:

```sql
SELECT
    activity
FROM
    api.s2s_outbox
WHERE
    username = $1 AND
    published_at < $2
ORDER BY
    published_at
LIMIT 1
```

We write a query where it is used, in one piece. Queries that are put together from shared
fragments are hard to read and hard to search for.

Much of the existing SQL still looks different. If you change a query, please bring it into the
new format along the way.

## Tests

What matters is that the behaviour is covered. A few things have proven useful:

- One test per behaviour, with a name that says what is tested. Then the name of a failing
  test already tells you what is broken.
- Break your implementation on purpose once and see if the right test fails. You would be
  surprised how many tests pass anyway.
- Tests that look at SQL are more robust with regular expressions, because then a changed
  layout doesn't break them.

## Tools

    ruff check .
    pycodestyle src tests
    pyright

The settings are in `pyproject.toml` and `setup.cfg`. `pyright` checks the types in `src` and `scripts`,
and it also finds a forgotten `await` in a condition. It should report nothing.

Please don't run `ruff format`, `black` or similar tools on the code, they would undo the layout
described above.

