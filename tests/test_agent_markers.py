"""The agent markers (environment variables that say an agent runs ``pm``)
have one source of truth, ``plugin_trust.AGENT_ENVS``: plugin trust and
secret masking (``text_mask.agent_env``) read the same tuple, and every
doc that lists the markers names each of them."""

import os
import unittest
from unittest import mock

from pmtool import plugin_cli, plugin_trust, text_mask

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Docs (and docstrings) that list the agent markers.
DOCS = ("README_AGENTS.md", "docs/plugins/authoring.md",
        "docs/plugins/design.md")


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def no_markers():
    return {k: v for k, v in os.environ.items()
            if k not in plugin_trust.AGENT_ENVS}


class AgentMarkersTest(unittest.TestCase):
    def test_one_tuple(self):
        self.assertEqual(plugin_trust.AGENT_ENVS,
                         (plugin_trust.AGENT_ENV,) + plugin_trust.HOST_AGENT_ENVS)
        self.assertEqual(set(plugin_trust.AGENT_ENVS),
                         {"PM_AGENT", "CLAUDECODE", "ANTIGRAVITY_AGENT",
                          "CODEX_THREAD_ID"})

    def test_agent_env_reads_each_marker(self):
        with mock.patch.dict(os.environ, no_markers(), clear=True):
            self.assertFalse(text_mask.agent_env())
            for name in plugin_trust.AGENT_ENVS:
                with mock.patch.dict(os.environ, {name: "1"}):
                    self.assertTrue(text_mask.agent_env(), name)
            # Other Antigravity variables alone are not a marker.
            with mock.patch.dict(os.environ, {
                    "ANTIGRAVITY_CONVERSATION_ID": "x",
                    "ANTIGRAVITY_APP_DATA_DIR": "/tmp"}):
                self.assertFalse(text_mask.agent_env())

    def test_agent_env_follows_the_tuple(self):
        with mock.patch.dict(os.environ, dict(no_markers(), NEW_MARKER="1"),
                             clear=True), \
                mock.patch.object(plugin_trust, "AGENT_ENVS",
                                  plugin_trust.AGENT_ENVS + ("NEW_MARKER",)):
            self.assertTrue(text_mask.agent_env())

    def test_docs_name_every_marker(self):
        texts = {rel: read(rel) for rel in DOCS}
        texts["pmtool/plugin_cli.py docstring"] = plugin_cli.__doc__
        texts["pmtool/plugin_trust.py docstring"] = plugin_trust.__doc__
        texts["text_mask.agent_env docstring"] = text_mask.agent_env.__doc__
        for where, text in texts.items():
            for name in plugin_trust.AGENT_ENVS:
                self.assertIn(name, text, "%s doesn't name %s" % (where, name))


if __name__ == "__main__":
    unittest.main()
