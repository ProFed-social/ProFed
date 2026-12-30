# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import importlib.util
import shutil
from pathlib import Path

import pytest


def script():
    spec = importlib.util.spec_from_file_location("topicflow",
                                                  Path(__file__).parent.parent / "scripts" / "topicflow.py")
    assert spec is not None and spec.loader is not None
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def written(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def sources() -> dict[str, str]:
    return {"src/profed/topics/__init__.py": "from profed.topics import orders_topic, bills_topic\n"
                                             "orders = orders_topic.topic\n"
                                             "bills = bills_topic.topic\n",
            "src/profed/topics/orders_topic.py": "topic = {'name': 'orders'}\n",
            "src/profed/topics/bills_topic.py": "topic = {'name': 'bills'}\n"
                                                "async def publish_bill(bill):\n"
                                                "    async with message_bus().topic('bills').publish() as publish:\n"
                                                "        await publish(bill)\n",
            "src/profed/http/client.py": "class HttpClient: pass\n",
            "src/profed/shared.py": "from profed.topics import orders\n"
                                    "from profed.http.client import HttpClient\n"
                                    "def on_orders(build): return build(orders)\n"
                                    "def fetched(url): return client().get(url)\n"
                                    "def client(): return HttpClient()\n"
                                    "def unused(): message_bus().topic('orders').publish()\n",
            "src/profed/tools/__init__.py": "from .orders import on_orders\n",
            "src/profed/tools/orders.py": "from ..shared import on_orders\n"}


def flows(root: Path, code: str, component: str = "shop") -> set[tuple[str, str, str]]:
    written(root, {**sources(), f"src/profed/components/{component}/worker.py": code})
    return {tuple(flow) for flow in script().flows(root / "src")}


@pytest.mark.parametrize("code, direction, topic",
                         [("from profed.topics import orders\nbuild_projection(topic=orders)\n", "reads", "orders"),
                          ("from profed.topics import orders as topic\nbuild_projection(topic=topic)\n",
                           "reads",
                           "orders"),
                          ("from profed.topics.orders_topic import topic\nbuild_projection(topic)\n",
                           "reads",
                           "orders"),
                          ("async def run():\n    await message_bus().topic('orders').last_snapshot()\n",
                           "reads",
                           "orders"),
                          ("async def run():\n    message_bus().topic('orders').subscribe(0)\n", "reads", "orders"),
                          ("async def run():\n    message_bus().topic('orders').publish()\n", "writes", "orders"),
                          ("topic = message_bus().topic('orders', lookup_message_ids=True)\n", "writes", "orders"),
                          ("from profed.shared import on_orders\nhandle = on_orders(documents)\n", "reads", "orders"),
                          ("from profed import shared\nhandle = shared.on_orders(documents)\n", "reads", "orders"),
                          ("from profed.tools import on_orders\nhandle = on_orders(documents)\n", "reads", "orders"),
                          ("from profed.topics.bills_topic import publish_bill\nrun(publish_bill)\n",
                           "writes",
                           "bills"),
                          ("from profed.shared import fetched\nfetched('https://example.com')\n", "asks", "http")])
def test_each_way_to_use_a_topic_is_recognized(tmp_path, code, direction, topic):
    assert flows(tmp_path, code) == {("shop", direction, topic)}


def test_a_shared_module_counts_only_with_what_is_used_of_it(tmp_path):
    assert flows(tmp_path, "from profed.shared import client\n") == set()


def test_a_topic_counts_only_for_the_component_that_uses_it(tmp_path):
    written(tmp_path, {"src/profed/components/till/worker.py": "def paid(): message_bus().topic('bills').publish()\n"})

    assert flows(tmp_path, "from profed.components.till.worker import paid\npaid()\n") == {("till", "writes", "bills")}


@pytest.mark.parametrize("side", ["c2s", "s2s"])
def test_the_two_sides_of_the_api_are_told_apart(tmp_path, side):
    code = "from ..shared import listed\nlisted()\nmessage_bus().topic('orders').publish()\n"

    assert flows(tmp_path, code, f"api/{side}/orders") == {(f"api_{side}", "writes", "orders")}


def test_what_both_sides_of_the_api_share_is_no_component(tmp_path, capsys):
    written(described(tmp_path, shop()), {"src/profed/components/api/config.py": "x = 1\n"})

    assert script().main(tmp_path) == 0
    assert "component" not in capsys.readouterr().out


def picture(arrows: str = "") -> str:
    return ("flowchart TB\n"
            "  classDef topic fill:#fff3df\n"
            '  subgraph money["Money"]\n'
            '    t_bills@{ shape: h-cyl, label: "bills" }\n'
            "  end\n"
            '  subgraph trade["Trade"]\n'
            '    shop["shop"]\n'
            '    t_orders@{ shape: h-cyl, label: "orders" }\n'
            "  end\n"
            "  net([Other servers])\n"
            f"{arrows}"
            '  shop -. "asks" .-> net\n'
            "  class shop component\n")


def between_the_boxes(element: str) -> str:
    return picture().replace(f"    {element}\n", "").replace("  end\n", f"  end\n  {element}\n", 1)


def document(arrows: str = "", writers: str = "nobody", readers: str = "nobody") -> str:
    return (f"# Graph\n\nSome words.\n\n```mermaid\n{picture(arrows)}```\n\n"
            "| Topic | Content | Events | Written by | Read by |\n|---|---|---|---|---|\n"
            f"| `bills` | What to pay | sent | nobody | {readers} |\n"
            f"| `orders` | What to do | placed | {writers} | nobody |\n\n"
            "| Component | What for |\n|---|---|\n| `shop` | Prices |\n")


def arrows() -> str:
    return "  t_bills --> shop\n  shop --> t_orders\n"


def shop() -> str:
    return ("from profed.topics import bills\n"
            "from profed.http.client import HttpClient\n"
            "build_projection(topic=bills)\n"
            "message_bus().topic('orders').publish()\n"
            "HttpClient()\n")


def described(root: Path, code: str) -> Path:
    return written(root, {**sources(),
                          "src/profed/components/shop/worker.py": code,
                          "docs/topic-graph.md": document("  shop <--> t_bills\n", "`till`"),
                          "docs/topic-graph.mermaid": picture()})


def test_arrows_and_tables_follow_the_code_and_the_words_stay(tmp_path, capsys):
    assert script().main(described(tmp_path, shop())) == 0

    assert (tmp_path / "docs/topic-graph.md").read_text() == document(arrows(), "`shop`", "`shop`")
    assert (tmp_path / "docs/topic-graph.mermaid").read_text() == picture(arrows())
    assert "docs/topic-graph.svg" in capsys.readouterr().out


def test_a_topic_that_is_written_and_read_gets_one_arrow_with_two_heads(tmp_path):
    script().main(described(tmp_path, shop() + "message_bus().topic('bills').publish()\n"))

    assert "  shop <--> t_bills\n" in (tmp_path / "docs/topic-graph.mermaid").read_text()


def test_the_first_arrows_come_before_the_colors(tmp_path):
    described(tmp_path, shop())
    written(tmp_path, {"docs/topic-graph.mermaid": picture().replace('  shop -. "asks" .-> net\n', "")})
    script().main(tmp_path)

    assert f"{arrows()}  class shop" in (tmp_path / "docs/topic-graph.mermaid").read_text()


def test_a_component_may_stand_between_the_boxes(tmp_path):
    described(tmp_path, shop())
    written(tmp_path, {"docs/topic-graph.mermaid": between_the_boxes('shop["shop"]')})

    assert script().main(tmp_path) == 0
    assert arrows() in (tmp_path / "docs/topic-graph.mermaid").read_text()


def up_to_date() -> str:
    return "docs/topic-graph.md: up to date\ndocs/topic-graph.mermaid: up to date\n"


def test_a_second_run_changes_nothing(tmp_path, capsys):
    script().main(described(tmp_path, shop()))
    capsys.readouterr()

    assert script().main(tmp_path) == 0
    assert capsys.readouterr().out == up_to_date()


@pytest.mark.parametrize("change, complaint",
                         [({"src/profed/components/bank/worker.py": "x = 1\n"},
                           "component bank is missing in the picture"),
                          ({"src/profed/topics/coins_topic.py": "topic = {'name': 'coins'}\n"},
                           "topic coins is missing in the tables"),
                          ({"docs/topic-graph.mermaid": between_the_boxes(
                              't_bills@{ shape: h-cyl, label: "bills" }')},
                           "topic bills is in none of the boxes of the picture"),
                          ({"docs/topic-graph.mermaid": picture().replace("shop", "till")},
                           "component till is in the picture, but not in the code"),
                          ({"src/profed/components/shop/worker.py": shop().replace("HttpClient()\n", "").replace(
                              "from profed.http.client import HttpClient\n", "")},
                           "component shop is in the table of requests, but not in the code"),
                          ({"docs/topic-graph.md": document().replace("  t_orders@", "  orders@")},
                           "no diagram shows that shop writes orders")])
def test_what_has_to_be_added_by_hand_is_named(tmp_path, capsys, change, complaint):
    written(described(tmp_path, shop()), change)

    assert script().main(tmp_path) == 1
    assert complaint in capsys.readouterr().out.splitlines()


def test_the_documentation_shows_what_the_code_does(tmp_path, capsys):
    repository = Path(__file__).parent.parent
    shutil.copytree(repository / "docs", tmp_path / "docs")
    (tmp_path / "src").symlink_to(repository / "src")

    script().main(tmp_path)
    report = capsys.readouterr().out

    assert report == up_to_date(), f"please run python3 scripts/topicflow.py\n\n{report}"

