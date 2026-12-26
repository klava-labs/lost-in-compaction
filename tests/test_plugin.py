"""Runs against a real Hermes store; skipped when Hermes is not importable."""
import importlib.util
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HAS_HERMES = importlib.util.find_spec("persistence_assembly") is not None
HEAD = "[CONTEXT COMPACTION — REFERENCE ONLY] "


class Ctx:
    def __init__(self, **settings):
        self.settings, self.hooks, self.commands, self.posted = settings, {}, {}, []

    def get_config(self, key, default=None): return self.settings.get(key, default)
    def redact_text(self, text, force=False):
        from agent.redact import redact_sensitive_text
        return redact_sensitive_text(text.replace("hunter2", "***"), force=force, file_read=True,
                                     secret_file=True, redact_url_credentials=True)
    def post_message(self, text): self.posted.append(text)
    def register_hook(self, name, fn): self.hooks[name] = fn
    def register_command(self, name, fn, **_): self.commands[name] = fn


@unittest.skipUnless(HAS_HERMES, "Hermes is not on PYTHONPATH")
class PluginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old = os.environ.get("HERMES_HOME")
        os.environ["HERMES_HOME"] = self.tmp.name
        self.addCleanup(lambda: os.environ.__setitem__("HERMES_HOME", old) if old else os.environ.pop("HERMES_HOME"))
        spec = importlib.util.spec_from_file_location("lost_plugin", ROOT / "__init__.py",
                                                      submodule_search_locations=[str(ROOT)])
        self.plugin = importlib.util.module_from_spec(spec)
        sys.modules["lost_plugin"] = self.plugin
        spec.loader.exec_module(self.plugin)

    def store(self, *rows):
        from persistence.conversation.messages import NewMessage
        from persistence.conversation.sessions import NewSession
        from persistence_assembly import open_persistence, profile_scope
        with open_persistence(profile_scope(home=pathlib.Path(self.tmp.name))) as store:
            store.sessions.create(NewSession(session_id="s1", source="cli"))
            for i, (role, content) in enumerate(rows, 1):
                store.messages.append("s1", NewMessage.from_live(
                    {"role": role, "content": content, "timestamp": float(i),
                     "_compressed_summary": content.startswith(HEAD)}))

    def load(self, **settings):
        ctx = Ctx(**settings)
        self.plugin.register(ctx)
        return ctx

    def test_command_and_notice(self):
        self.store(("user", "Never email the supplier directly, token hunter2 stays private"),
                   ("user", HEAD + "Nothing."), ("assistant", "ok"))
        ctx = self.load()
        self.assertIn("Never email the supplier directly, token ***", ctx.commands["lost"]("", session_id="s1"))
        self.assertIn("1 of 1 of your messages", ctx.commands["lost"]("all", session_id="s1"))
        self.assertIn("/lost 1 to 1", ctx.commands["lost"]("9", session_id="s1"))
        ctx.hooks["post_llm_call"](session_id="s1")
        self.assertEqual(ctx.posted, [])
        ctx.hooks["post_compaction"](session_id="s1", kind="summarize")
        ctx.hooks["post_llm_call"](session_id="s1")
        ctx.hooks["post_llm_call"](session_id="s1")
        self.assertEqual(len(ctx.posted), 1)
        self.assertIn("lost 1 of your messages", ctx.posted[0])

    def test_a_secret_cannot_slip_out_as_a_fragment(self):
        # The line is cut at 160 characters; move the key across that point.
        key = "sk-proj-" + "Ab3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zA" * 2
        self.store(*[("user", "x" * pad + " remember this deploy credential forever please " + key)
                     for pad in range(92, 104, 2)], ("user", HEAD + "Nothing."))
        out = self.load().commands["lost"]("", session_id="s1")
        self.assertEqual(out.count("remember this deploy"), 6)
        self.assertNotIn("Ab3", out)

    def test_a_secret_is_not_listed_as_an_exact_value(self):
        self.store(("user", f"Connect with `DB_PASSWORD={'Zq9' * 6}` or https://bot:{'Zq9' * 6}@host.example/feed please"),
                   ("user", HEAD + "Nothing."))
        self.assertNotIn("Zq9", self.load().commands["lost"]("", session_id="s1"))

    def test_a_summary_stored_under_another_role_is_redacted_too(self):
        self.store(("user", "Prepare the quarterly figures for the board meeting"),
                   ("system", HEAD + f"Feed is https://bot:{'Zq9' * 6}@host.example/feed now"),
                   ("user", HEAD + "Nothing."))
        out = self.load().commands["lost"]("", session_id="s1")
        self.assertIn("exact values", out)
        self.assertNotIn("Zq9", out)

    def fire(self, ctx):
        ctx.hooks["post_compaction"](session_id="s1", kind="summarize")
        ctx.hooks["post_llm_call"](session_id="s1")
        return ctx.posted

    def test_quiet_when_nothing_was_lost(self):
        self.store(("user", "Rename the invoice exporter module"), ("user", HEAD + "Rename the invoice exporter module"))
        self.assertEqual(self.fire(self.load()), [])

    def test_quiet_when_the_notice_is_off(self):
        self.store(("user", "Never email the supplier directly before noon"), ("user", HEAD + "Nothing."))
        self.assertEqual(self.fire(self.load(notice=False)), [])
        self.assertEqual(len(self.fire(self.load())), 1)

    def test_chat_without_a_compaction(self):
        self.store(("user", "hello"))
        self.assertIn("No compaction", self.load().commands["lost"]("", session_id="s1"))


if __name__ == "__main__":
    unittest.main()
