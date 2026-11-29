import json
import re
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

import config
from server import Handler


class DemoServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(
            patch.multiple(
                config, BRAND="Vireleth Test", PROVIDER="demo", DEMO_MODE=True, ENGINE_NAME="demo"
            )
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.addClassCleanup(server.server_close)
        cls.port = server.server_port
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)

    def request(self, method, path, data=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            body = None if data is None else json.dumps(data).encode("utf-8")
            conn.request(method, path, body=body, headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            return response.status, response.headers, response.read().decode("utf-8")
        finally:
            conn.close()

    def chat(self, prompt, mode="general"):
        status, _, body = self.request(
            "POST",
            "/api/chat",
            {"messages": [{"role": "user", "content": prompt}], "mode": mode},
        )
        self.assertEqual(status, 200)
        reply = json.loads(body)
        self.assertIs(reply["demo"], True)
        return reply

    def test_app_shell_serves_vireleth(self):
        status, headers, html = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "text/html")
        self.assertTrue(headers["Server"].startswith("Vireleth/"))
        self.assertIn("<title>Vireleth</title>", html)
        self.assertNotIn("__APP_CONFIG__", html)

    def test_client_config_and_manifest_use_brand(self):
        status, headers, body = self.request("GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "application/json")
        settings = json.loads(body)
        self.assertEqual(settings["brand"], "Vireleth Test")
        self.assertEqual(settings["model"], "demo")
        self.assertIs(settings["demo"], True)
        self.assertEqual([mode["id"] for mode in settings["modes"]], ["general", "domain", "business"])

        status, headers, body = self.request("GET", "/manifest.webmanifest")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "application/manifest+json")
        manifest = json.loads(body)
        self.assertEqual(manifest["name"], settings["brand"])
        self.assertEqual(manifest["short_name"], settings["brand"])

    def test_demo_intro_gives_a_working_calculator_example(self):
        intro = self.chat("Hello!")
        self.assertEqual(intro["tools_used"], [])
        self.assertIn("Vireleth Test (demo mode)", intro["reply"])
        calculator_example = re.search(r"`(What is .+?\?)`", intro["reply"])
        self.assertIsNotNone(calculator_example)
        reply = self.chat(calculator_example.group(1))
        self.assertEqual(reply["tools_used"], ["calculator"])
        self.assertIn("**434**", reply["reply"])

    def test_demo_forecasts_known_linear_series(self):
        reply = self.chat("Forecast the trend of 2, 4, 6", mode="domain")
        self.assertEqual(reply["tools_used"], ["forecast_trend"])
        self.assertIn("Trend is rising", reply["reply"])
        self.assertIn("8.0, 10.0, 12.0", reply["reply"])

    def test_demo_clock_returns_local_and_utc_time(self):
        reply = self.chat("What time is it?")
        self.assertEqual(reply["tools_used"], ["current_datetime"])
        self.assertIn("Local time:", reply["reply"])
        self.assertRegex(reply["reply"], r"UTC time:\s+\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC")

    def test_empty_chat_has_a_client_error(self):
        status, _, body = self.request("POST", "/api/chat", {"messages": []})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body), {"error": "No messages provided"})

    def test_chat_requires_a_json_object(self):
        status, _, body = self.request("POST", "/api/chat", ["Hello"])
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body), {"error": "Expected a JSON object"})

    def test_chat_requires_message_objects(self):
        status, _, body = self.request("POST", "/api/chat", {"messages": ["Hello"]})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body), {"error": "Messages must be JSON objects"})

    def test_chat_with_empty_message_content_has_a_client_error(self):
        status, _, body = self.request("POST", "/api/chat", {"messages": [{"content": ""}]})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body), {"error": "No messages provided"})

    def test_chat_falls_back_to_general_for_a_non_string_mode(self):
        reply = self.chat("Hello!", mode=["domain"])
        general = self.chat("Hello!", mode="general")
        self.assertEqual(reply, general)
