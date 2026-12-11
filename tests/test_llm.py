"""The model client, tested against a small stand-in for the provider's HTTP API running on the local machine.

The stand-in sends scripted replies (success, rate limit, overload, error bodies, malformed JSON, slow answers) and records what the
client sent, so the real HTTP code path is exercised without a key or a network.
"""
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from app.llm import API_VERSION, Client, LLMError, load_env_file

KEY = "test-key-not-a-real-secret-123456"


class StandIn:
    """A local HTTP server that answers with a scripted list of (status, headers, body) and records every request."""

    def __init__(self, script, delay=0.0):
        self.script, self.requests, self.delay = list(script), [], delay
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("content-length", 0))
                outer.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                       "body": self.rfile.read(length).decode("utf-8")})
                if outer.delay:
                    time.sleep(outer.delay)
                status, headers, body = outer.script.pop(0) if outer.script else (500, {}, "{}")
                payload = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.01), daemon=True)
        self.thread.start()

    @property
    def url(self):
        return "http://127.0.0.1:%d" % self.server.server_address[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def ok(content, stop="end_turn", usage=None):
    return (200, {}, {"id": "msg_1", "type": "message", "role": "assistant", "model": "stand-in", "content": content,
                      "stop_reason": stop, "usage": usage or {"input_tokens": 11, "output_tokens": 7}})


def error(status, message, headers=None):
    return (status, headers or {}, {"type": "error", "error": {"type": "some_error", "message": message}})


class ClientTests(unittest.TestCase):
    def serve(self, script, delay=0.0):
        server = StandIn(script, delay)
        self.addCleanup(server.close)
        return server

    def client(self, server, **kwargs):
        self.sleeps = []
        return Client(api_key=KEY, base_url=server.url, sleep=self.sleeps.append, environ={}, **kwargs)

    # ----------------------------------------------------------------------------------------------- what is sent and returned
    def test_the_request_has_the_documented_shape(self):
        server = self.serve([ok([{"type": "text", "text": "hello"}])])
        tools = [{"name": "t", "description": "d", "input_schema": {"type": "object", "properties": {}}}]
        reply = self.client(server, model="claude-test-1").messages("system text", [{"role": "user", "content": "hi"}], tools=tools, max_tokens=99)
        [seen] = server.requests
        self.assertEqual(seen["path"], "/v1/messages")
        self.assertEqual(seen["headers"]["x-api-key"], KEY)
        self.assertEqual(seen["headers"]["anthropic-version"], API_VERSION)
        self.assertEqual(seen["headers"]["content-type"], "application/json")
        body = json.loads(seen["body"])
        self.assertEqual((body["model"], body["max_tokens"], body["system"]), ("claude-test-1", 99, "system text"))
        self.assertEqual(body["messages"], [{"role": "user", "content": "hi"}])
        self.assertEqual(body["tools"], tools)
        self.assertNotIn(KEY, seen["body"], "the key travels in a header only")
        self.assertEqual(reply["content"], [{"type": "text", "text": "hello"}])
        self.assertEqual((reply["stop_reason"], reply["usage"]["output_tokens"]), ("end_turn", 7))

    def test_a_tool_call_reply_is_returned_as_blocks(self):
        block = {"type": "tool_use", "id": "toolu_1", "name": "assess_risk", "input": {"material_plant_id": "MP-1"}}
        reply = self.client(self.serve([ok([block], "tool_use")])).messages("s", [{"role": "user", "content": "q"}])
        self.assertEqual((reply["stop_reason"], reply["content"]), ("tool_use", [block]))

    def test_no_tools_key_is_sent_when_there_are_no_tools(self):
        server = self.serve([ok([])])
        self.client(server).messages("s", [{"role": "user", "content": "q"}])
        self.assertNotIn("tools", json.loads(server.requests[0]["body"]))

    def test_the_model_and_base_url_come_from_the_environment_when_not_given(self):
        client = Client(environ={"ANTHROPIC_API_KEY": KEY, "ANTHROPIC_MODEL": "claude-test-1", "ANTHROPIC_BASE_URL": "http://localhost:1/"})
        self.assertEqual((client.model, client.base_url, client.available), ("claude-test-1", "http://localhost:1", True))
        self.assertFalse(Client(environ={}).available)
        self.assertEqual(client.describe(), {"provider": "Anthropic", "model": "claude-test-1"})
        self.assertNotIn(KEY, json.dumps(client.describe()))

    # ------------------------------------------------------------------------------------------------------------- retries
    def test_a_model_setting_that_is_not_a_model_id_is_never_shown_or_sent(self):
        """A key pasted on the model line must not be echoed in a briefing or sent as a model name."""
        for bad in (KEY, "gpt-4", "", "claude sonnet", "claude-" + "x" * 80):
            client = Client(api_key=KEY, environ={"ANTHROPIC_MODEL": bad}) if bad else Client(api_key=KEY, model=KEY)
            self.assertFalse(client.model_ok)
            self.assertNotIn(KEY, json.dumps(client.describe()))
            with self.assertRaises(LLMError) as caught:
                client.messages("s", [{"role": "user", "content": "x"}])
            self.assertEqual(caught.exception.kind, "config")
            self.assertNotIn(KEY, str(caught.exception))
        self.assertTrue(Client(api_key=KEY, model="claude-sonnet-5-5").model_ok)

    def test_a_rate_limit_is_retried_and_the_wait_is_honoured_but_capped(self):
        server = self.serve([error(429, "slow down", {"retry-after": "3"}), error(529, "overloaded", {"retry-after": "999"}), ok([])])
        self.client(server).messages("s", [{"role": "user", "content": "q"}])
        self.assertEqual(len(server.requests), 3)
        self.assertEqual(self.sleeps, [3.0, 20])

    def test_a_persistent_overload_ends_in_an_error_after_three_attempts(self):
        server = self.serve([error(529, "overloaded")] * 5)
        with self.assertRaises(LLMError) as caught:
            self.client(server).messages("s", [{"role": "user", "content": "q"}])
        self.assertEqual(len(server.requests), 3)
        self.assertEqual(caught.exception.kind, "http")
        self.assertIn("529", str(caught.exception))
        self.assertIn("overloaded", str(caught.exception))

    def test_a_bad_request_is_not_retried_and_the_providers_message_is_kept(self):
        server = self.serve([error(400, "max_tokens: too large")])
        with self.assertRaises(LLMError) as caught:
            self.client(server).messages("s", [{"role": "user", "content": "q"}])
        self.assertEqual(len(server.requests), 1)
        self.assertIn("max_tokens: too large", str(caught.exception))

    def test_a_rejected_key_is_not_retried_and_the_key_is_never_in_the_message(self):
        server = self.serve([error(401, "invalid x-api-key")])
        with self.assertRaises(LLMError) as caught:
            self.client(server).messages("s", [{"role": "user", "content": "q"}])
        self.assertEqual(len(server.requests), 1)
        self.assertNotIn(KEY, str(caught.exception))

    def test_an_error_body_that_is_not_json_still_gives_a_safe_message(self):
        server = self.serve([(400, {}, "<html>bad gateway</html>")])
        with self.assertRaises(LLMError) as caught:
            self.client(server).messages("s", [{"role": "user", "content": "q"}])
        self.assertIn("400", str(caught.exception))
        self.assertNotIn("<html>", str(caught.exception))

    def test_an_unreachable_service_is_a_network_error_after_retries(self):
        server = StandIn([])
        url = server.url
        server.close()
        sleeps = []
        client = Client(api_key=KEY, base_url=url, sleep=sleeps.append, environ={})
        with self.assertRaises(LLMError) as caught:
            client.messages("s", [{"role": "user", "content": "q"}])
        self.assertEqual(caught.exception.kind, "network")
        self.assertEqual(len(sleeps), 2)
        self.assertNotIn(KEY, str(caught.exception))

    def test_a_slow_answer_times_out(self):
        server = self.serve([ok([])] * 3, delay=0.35)
        with self.assertRaises(LLMError) as caught:
            self.client(server, timeout=0.1).messages("s", [{"role": "user", "content": "q"}])
        self.assertEqual(caught.exception.kind, "network")

    # ---------------------------------------------------------------------------------------------------- bad or odd replies
    def test_replies_that_cannot_be_used_are_errors_with_a_kind(self):
        cases = [((200, {}, "not json at all"), "format"),
                 ((200, {}, "[1, 2]"), "format"),
                 ((200, {}, {"content": "text", "stop_reason": "end_turn"}), "format"),
                 (ok([{"type": "text", "text": "cut"}], "max_tokens"), "truncated"),
                 (ok([], "refusal"), "refused"),
                 (ok([], "something_new"), "format")]
        for reply, kind in cases:
            with self.subTest(kind=kind, reply=str(reply)[:40]):
                server = self.serve([reply])
                with self.assertRaises(LLMError) as caught:
                    self.client(server).messages("s", [{"role": "user", "content": "q"}])
                self.assertEqual(caught.exception.kind, kind)

    def test_without_a_key_nothing_is_sent(self):
        server = self.serve([ok([])])
        client = Client(api_key="", base_url=server.url, environ={})
        with self.assertRaises(LLMError) as caught:
            client.messages("s", [{"role": "user", "content": "q"}])
        self.assertEqual((caught.exception.kind, server.requests), ("no_key", []))


class EnvFileTests(unittest.TestCase):
    def write(self, text):
        import tempfile
        from pathlib import Path
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        path = Path(folder) / ".env"
        path.write_text(text, encoding="utf-8")
        return path

    def test_values_are_read_without_overriding_the_environment(self):
        env = {"ANTHROPIC_MODEL": "already-set"}
        load_env_file(self.write('# comment\nANTHROPIC_API_KEY="quoted-value"\nANTHROPIC_MODEL=from-file\n\nEMPTY=\nnot a line\n'), env)
        self.assertEqual(env, {"ANTHROPIC_MODEL": "already-set", "ANTHROPIC_API_KEY": "quoted-value"})

    def test_a_missing_file_changes_nothing(self):
        env = {}
        load_env_file("no-such-file.env", env)
        self.assertEqual(env, {})


if __name__ == "__main__":
    unittest.main()
