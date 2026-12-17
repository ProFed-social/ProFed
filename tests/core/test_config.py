# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
import sys
from types import ModuleType

import profed.core.config.raw as raw
from profed import identity
from profed.core.config import config

from _fakes import configured


class Cfg:
    def __init__(self, tmp_path=None, files=None, argv=None, env=None):
        self.tmp_path = tmp_path
        self.files = files or []
        self.argv = argv or []
        self.env = env or {}

    def __enter__(self):
        self.saved = (os.environ, raw.paths, raw.argv, raw._raw, config._config, config._defaults)
        os.environ = self.env
        raw.paths = []
        raw.argv = self.argv

        for name, content in self.files:
            f = self.tmp_path / name
            f.write_text(content)
            raw.paths.append(f)

        config.reset()

    def __exit__(self, exc_type, exc_val, exc_tb):
        for f in raw.paths:
            f.unlink()
        os.environ, raw.paths, raw.argv, raw._raw, config._config, config._defaults = self.saved


def test_simple_config_file(tmp_path):
    with Cfg(tmp_path, files=[("config.ini", "[profed]\nrun=example\n[example]\nfoo=bar\n")]):
        assert config()["example"]["foo"] == "bar"


def test_environment():
    with Cfg(env={"PROFED_EXAMPLE__FOO": "bar", "PROFED_PROFED__RUN": "example"}):
        assert config()["example"]["foo"] == "bar"


def test_command_line():
    with Cfg(argv=["", "--example.foo=bar", "--profed.run=example"]):
        assert config()["example"]["foo"] == "bar"


def test_a_hyphenated_section_in_a_file_is_reachable_from_the_environment(tmp_path):
    with Cfg(tmp_path,
             files=[("config.ini", "[profed]\nrun=example\n[web-server]\ndomain=from.file\n")],
             env={"PROFED_WEB_SERVER__PROXY_TOKEN": "from-env"}):
        assert config()["web_server"] == {"domain": "from.file", "proxy_token": "from-env"}
        assert "web-server" not in config()


def test_a_hyphenated_section_on_the_command_line_lands_in_the_same_place():
    with Cfg(env={"PROFED_PROFED__RUN": "example"}, argv=["", "--web-server.domain=from.cli"]):
        assert config()["web_server"]["domain"] == "from.cli"


def test_the_environment_overrides_a_hyphenated_file_section(tmp_path):
    with Cfg(tmp_path,
             files=[("config.ini", "[profed]\nrun=example\n[web-server]\ndomain=from.file\n")],
             env={"PROFED_WEB_SERVER__DOMAIN": "from.env"}):
        assert config()["web_server"]["domain"] == "from.env"


def test_files_override(tmp_path):
    with Cfg(tmp_path, files=[("config1.ini", "[example]\nfoo=bar\n"),
                              ("config2.ini", "[profed]\nrun=example\n[example]\nfoo=blub\n")]):
        assert config()["example"]["foo"] == "blub"


def test_environment_override_file(tmp_path):
    with Cfg(tmp_path,
             files=[("config.ini", "[profed]\nrun=example\n[example]\nfoo=bar\n")],
             env={"PROFED_EXAMPLE__FOO": "blub"}):
        assert config()["example"]["foo"] == "blub"


def test_command_line_override_file(tmp_path):
    with Cfg(tmp_path,
             files=[("config.ini", "[profed]\nrun=example\n[example]\nfoo=bar\n")],
             argv=["", "--example.foo=blub"]):
        assert config()["example"]["foo"] == "blub"


def test_command_line_override_environment():
    with Cfg(env={"PROFED_EXAMPLE__FOO": "bar", "PROFED_PROFED__RUN": "example"}, argv=["", "--example.foo=blub"]):
        assert config()["example"]["foo"] == "blub"


def test_component_parser(monkeypatch):
    mod = ModuleType("profed.components.example.config")
    monkeypatch.setitem(sys.modules, "profed.components.example.config", mod)
    exec("def parse(cfg):\n" "    cfg['foo'] = \"blub\"\n" "    return cfg\n", mod.__dict__)

    with Cfg(argv=["", "--example.foo=bar", "--profed.run=example"]):
        assert config()["example"]["foo"] == "blub"


def _example(monkeypatch, body):
    mod = ModuleType("profed.components.example.config")
    monkeypatch.setitem(sys.modules, "profed.components.example.config", mod)
    exec(body, mod.__dict__)

    return mod


CAPTURING = ("from profed.core.config import capture_config\n"
             "cfg = {}\n"
             "@capture_config(cfg)\n"
             "def parse(section, database):\n"
             "    return section | {'dsn': database.get('dsn', 'none')}\n")


def test_a_captured_parse_fills_the_module_dict(monkeypatch):
    mod = _example(monkeypatch, CAPTURING)

    with Cfg(argv=["", "--example.foo=bar", "--profed.run=example"]):
        assert mod.cfg == {"foo": "bar", "dsn": "none"}
        assert config()["example"] is mod.cfg


def test_a_captured_config_is_refreshed_in_place(monkeypatch):
    mod = _example(monkeypatch, CAPTURING)

    with Cfg(argv=["", "--example.foo=bar", "--profed.run=example"]):
        captured = mod.cfg
        first = captured["foo"]
        raw.argv = ["", "--example.foo=blub", "--profed.run=example"]
        config.reset()

        assert (first, captured["foo"], mod.cfg is captured) == ("bar", "blub", True)


def test_a_captured_parse_keeps_its_section_dependencies(monkeypatch):
    mod = _example(monkeypatch, CAPTURING)

    with Cfg(argv=["", "--example.foo=bar", "--database.dsn=postgres://x", "--profed.run=example"]):
        assert mod.cfg["dsn"] == "postgres://x"


def test_every_test_starts_from_the_neutral_configuration():
    assert config() == {"profed": {"run": ""}}


def test_a_configuration_ends_with_its_block():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "elsewhere.example"}}):
        assert identity.domain() == "elsewhere.example"

    assert identity.domain() == "example.com"
    assert raw.argv == ["", "--profed.run="]

