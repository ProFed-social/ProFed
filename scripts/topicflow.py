# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import ast
import functools
import re
import sys
from pathlib import Path
from typing import Iterator, NamedTuple, Optional


class Flow(NamedTuple):
    component: str
    direction: str
    topic: str


class Origin(NamedTuple):
    module: str
    name: Optional[str]


class Module(NamedTuple):
    name: str
    tree: ast.Module
    origins: dict[str, Origin]
    definitions: dict[str, ast.stmt]


def reading() -> tuple[str, ...]:
    return ("subscribe", "last_snapshot")


def module_file(source: Path, name: str) -> Optional[Path]:
    path = source.joinpath(*name.split("."))
    return next((file for file in (path.with_suffix(".py"), path / "__init__.py") if file.is_file()), None)


@functools.cache
def module(source: Path, name: str) -> Module:
    file = module_file(source, name)
    tree = ast.parse(file.read_text(encoding="utf-8") if file is not None else "")

    def package(level: int) -> str:
        return ".".join(name.split(".")[:len(name.split(".")) - level + (file is not None and file.stem == "__init__")])

    def imported(node: ast.ImportFrom) -> str:
        return ".".join(filter(None, (package(node.level) if node.level else "", node.module)))

    def origin(target: str, attribute: str) -> Origin:
        return (Origin(f"{target}.{attribute}", None)
                if module_file(source, f"{target}.{attribute}") is not None else
                Origin(target, attribute))

    def defined(statement: ast.stmt) -> list[str]:
        targets = (statement.targets
                   if isinstance(statement, ast.Assign) else
                   [statement.target]
                   if isinstance(statement, ast.AnnAssign) else
                   [])
        return ([statement.name]
                if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else
                [node.id for target in targets for node in ast.walk(target) if isinstance(node, ast.Name)])

    return Module(name,
                  tree,
                  {alias.asname or alias.name: origin(imported(node), alias.name)
                   for node in ast.walk(tree)
                   if isinstance(node, ast.ImportFrom)
                   for alias in node.names},
                  {defined_name: statement for statement in tree.body for defined_name in defined(statement)})


def topic_name(topics: Module) -> str:
    return next(ast.literal_eval(value)
                for node in ast.walk(topics.definitions["topic"])
                if isinstance(node, ast.Dict)
                for key, value in zip(node.keys, node.values)
                if isinstance(key, ast.Constant) and key.value == "name")


def touched(source: Path, home: Module) -> set[tuple[str, str]]:
    seen = set()

    def on_the_bus(node: ast.AST) -> set[tuple[str, str]]:
        def named(call: ast.AST) -> Optional[str]:
            return (call.args[0].value
                    if (isinstance(call, ast.Call) and
                        isinstance(call.func, ast.Attribute) and
                        call.func.attr == "topic" and
                        call.args and
                        isinstance(call.args[0], ast.Constant) and
                        isinstance(call.args[0].value, str)) else
                    None)

        read = [part.value for part in ast.walk(node) if isinstance(part, ast.Attribute) and part.attr in reading()]

        return ({("reads", topic) for topic in map(named, read) if topic is not None} |
                {("writes", topic)
                 for part in ast.walk(node)
                 if part not in read
                 for topic in [named(part)]
                 if topic is not None})

    def looked_up(target: Origin) -> set[tuple[str, str]]:
        def found(there: Module) -> set[tuple[str, str]]:
            return (followed(there, there.definitions[target.name])
                    if target.name in there.definitions else
                    looked_up(there.origins[target.name])
                    if target.name in there.origins else
                    set())

        return ({("asks", "http")}
                if target == Origin("profed.http.client", "HttpClient") else
                {("reads", topic_name(module(source, target.module)))}
                if target.module.startswith("profed.topics.") and target.name == "topic" else
                found(module(source, target.module))
                if target.name is not None and not target.module.startswith("profed.components.") else
                set())

    def followed(here: Module, node: ast.AST) -> set[tuple[str, str]]:
        def named(part: ast.AST) -> Iterator[Origin]:
            if isinstance(part, ast.Attribute) and isinstance(part.value, ast.Name) and part.value.id in here.origins:
                yield Origin(here.origins[part.value.id].module, part.attr)
            if isinstance(part, ast.Name) and part.id in here.origins:
                yield here.origins[part.id]
            if isinstance(part, ast.Name) and part.id in here.definitions:
                yield Origin(here.name, part.id)

        if (here.name, id(node)) in seen:
            return set()

        seen.add((here.name, id(node)))
        return on_the_bus(node).union(*(looked_up(target) for part in ast.walk(node) for target in named(part)))

    return followed(home, home.tree)


def components(source: Path) -> dict[str, list[str]]:
    def owner(parts: tuple[str, ...]) -> str:
        return {"api/c2s": "api_c2s", "api/s2s": "api_s2s"}.get("/".join(parts[:2]), parts[0])

    def named(parts: tuple[str, ...]) -> str:
        return ".".join(("profed", "components", *parts)).removesuffix(".py").removesuffix(".__init__")

    folder = source / "profed" / "components"
    files = [file.relative_to(folder).parts for file in sorted(folder.rglob("*.py"))]
    return {component: [named(parts) for parts in files if len(parts) > 1 and owner(parts) == component]
            for component in sorted({owner(parts) for parts in files if len(parts) > 1})}


def flows(source: Path) -> set[Flow]:
    return {Flow(component, direction, topic)
            for component, names in components(source).items()
            for name in names
            for direction, topic in touched(source, module(source, name))}


def topic_names(source: Path) -> set[str]:
    return {topic_name(module(source, f"profed.topics.{file.stem}"))
            for file in (source / "profed" / "topics").glob("*_topic.py")}


def drawn_components(diagram: str) -> list[str]:
    return re.findall(r'^ +(\w+)\["', diagram, re.MULTILINE)


def drawn_topics(diagram: str) -> list[str]:
    return re.findall(r"^ +t_(\w+)@\{", diagram, re.MULTILINE)


def outside_the_boxes(diagram: str) -> str:
    return re.sub(r"^  subgraph .*?^  end$", "", diagram, flags=re.MULTILINE | re.DOTALL)


def drawn_flows(diagram: str, known: set[Flow]) -> set[Flow]:
    return {flow
            for flow in known
            if flow.component in drawn_components(diagram) and flow.topic in drawn_topics(diagram)}


def redrawn(diagram: str, known: set[Flow]) -> str:
    def arrow(component: str, topic: str) -> Optional[str]:
        return {(True, True): f"  {component} <--> t_{topic}",
                (True, False): f"  {component} --> t_{topic}",
                (False, True): f"  t_{topic} --> {component}"}.get((Flow(component, "writes", topic) in known,
                                                                    Flow(component, "reads", topic) in known))

    def is_arrow(line: str) -> bool:
        return re.fullmatch(r"  (\w+ <?--> t_\w+|t_\w+ --> \w+)", line) is not None

    def with_arrows(lines: list[str], arrows: list[str]) -> list[str]:
        start = next((number
                      for number, line in enumerate(lines)
                      if is_arrow(line) or " -. " in line or line.startswith("  class ")),
                     len(lines))
        return lines[:start] + arrows + [line for line in lines[start:] if not is_arrow(line)]

    return "\n".join(with_arrows(diagram.split("\n"),
                                 [line
                                  for topic in drawn_topics(diagram)
                                  for component in drawn_components(diagram)
                                  for line in [arrow(component, topic)]
                                  if line is not None]))


def diagrams(document: str) -> list[str]:
    return re.findall(r"(?<=```mermaid\n).*?(?=\n```)", document, re.DOTALL)


def described_topics(document: str) -> list[str]:
    return [name for _, name, _, _ in re.findall(topic_row(), document, re.MULTILINE)]


def topic_row() -> str:
    return r"^(\| `(\w+)` \|[^|\n]*\|[^|\n]*\|)([^|\n]*)\|([^|\n]*)\|$"


def asking(document: str) -> set[str]:
    def component(cell: str) -> str:
        return {"`api` (clients)": "api_c2s", "`api` (servers)": "api_s2s"}.get(cell, cell.strip("`"))

    return {component(cell)
            for cell in re.findall(r"^\| (`\w+`[^|\n]*?) \|[^|\n]*\|$", document, re.MULTILINE)}


def rewritten(document: str, known: set[Flow]) -> str:
    def shown(component: str) -> str:
        return {"api_c2s": "`api` (clients)", "api_s2s": "`api` (servers)"}.get(component, f"`{component}`")

    def listed(direction: str, topic: str) -> str:
        return ", ".join(shown(flow.component)
                         for flow in sorted(known)
                         if (flow.direction, flow.topic) == (direction, topic)) or "nobody"

    return re.sub(topic_row(),
                  lambda row: f"{row[1]} {listed('writes', row[2])} | {listed('reads', row[2])} |",
                  re.sub(r"(?<=```mermaid\n).*?(?=\n```)",
                         lambda diagram: redrawn(diagram[0], known),
                         document,
                         flags=re.DOTALL),
                  flags=re.MULTILINE)


def gaps(source: Path, known: set[Flow], picture: str, document: str) -> list[str]:
    def compared(what: str, in_code: set[str], described: set[str], where: str) -> list[str]:
        return ([f"{what} {name} is missing in {where}" for name in sorted(in_code - described)] +
                [f"{what} {name} is in {where}, but not in the code" for name in sorted(described - in_code)])

    def undrawn() -> set[Flow]:
        return known.difference(*(drawn_flows(diagram, known) for diagram in diagrams(document)))

    return (compared("component", set(components(source)) - {"api"}, set(drawn_components(picture)), "the picture") +
            compared("topic", topic_names(source), set(drawn_topics(picture)), "the picture") +
            [f"topic {topic} is in none of the boxes of the picture"
             for topic in sorted(drawn_topics(outside_the_boxes(picture)))] +
            compared("topic", topic_names(source), set(described_topics(document)), "the tables") +
            compared("component",
                     {flow.component for flow in known if flow.direction == "asks"},
                     asking(document),
                     "the table of requests") +
            [f"no diagram shows that {flow.component} {flow.direction} {flow.topic}"
             for flow in sorted(undrawn())
             if flow.direction != "asks"])


def main(root: Path) -> int:
    source, picture, document = root / "src", root / "docs" / "topic-graph.mermaid", root / "docs" / "topic-graph.md"
    known = flows(source)

    def renewed(file: Path, text: str) -> bool:
        changed = text != file.read_text(encoding="utf-8")
        file.write_text(text, encoding="utf-8")
        print(f"{file.relative_to(root)}: {'changed' if changed else 'up to date'}")
        return changed

    def reported(problems: list[str]) -> int:
        print(*problems, sep="\n", end="\n" if problems else "")
        return 1 if problems else 0

    renewed(document, rewritten(document.read_text(encoding="utf-8"), known))
    if renewed(picture, redrawn(picture.read_text(encoding="utf-8"), known)):
        print("draw it again: mmdc -b white -i docs/topic-graph.mermaid -o docs/topic-graph.svg")

    return reported(gaps(source, known, picture.read_text(encoding="utf-8"), document.read_text(encoding="utf-8")))


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent))

