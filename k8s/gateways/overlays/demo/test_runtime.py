"""Local HTTP boundary tests; no cluster access."""
import http.client
import importlib.util
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class EchoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load('echo')
        cls.server = cls.module.ThreadingHTTPServer(('localhost', 0), cls.module.Echo)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, path, body=b'', headers=None):
        conn = http.client.HTTPConnection('localhost', self.server.server_port)
        conn.request('POST', path, body, headers or {})
        res = conn.getresponse()
        return res.status, res.read()

    def test_allowlisted_headers_and_body(self):
        forbidden = ['Authorization', 'Cookie', 'X-Forwarded-For', 'CF-Ray', 'X-Internal']
        headers = {name: name for name in forbidden}
        headers.update({'Content-Type': 'text/plain', 'User-Agent': 'probe'})
        status, raw = self.request('/apis/demo/echo?q=hello', b'payload', headers)
        value = json.loads(raw)
        self.assertEqual(status, 200)
        self.assertEqual(set(value), {'method', 'path', 'query', 'content_type', 'user_agent', 'body'})
        self.assertEqual(value['method'], 'POST')
        self.assertEqual(value['path'], '/apis/demo/echo')
        self.assertEqual(value['query'], 'q=hello')
        self.assertEqual(value['body'], 'payload')
        self.assertEqual(value['content_type'], 'text/plain')
        self.assertEqual(value['user_agent'], 'probe')
        for name in forbidden:
            self.assertNotIn(name.encode(), raw)

    def test_body_limit_and_fake_weather(self):
        self.assertEqual(self.request('/apis/demo/echo', b'x' * 65536)[0], 200)
        self.assertEqual(self.request('/apis/demo/echo', b'x' * 65537)[0], 413)
        status, raw = self.request('/apis/demo/meteo?url=ignored')
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw)['fictional'])
        self.assertEqual(self.request('/admin')[0], 404)


class Registry(BaseHTTPRequestHandler):
    """Admin route registry: stores posted routes and lists them back."""

    def do_POST(self):
        route = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.routes[route['id']] = route
        self.reply({})

    def do_GET(self):
        self.reply(list(self.server.routes.values()))

    def reply(self, value):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(value).encode())

    def log_message(self, *args):
        pass


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(('localhost', 0), Registry)
        self.server.routes = {}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        env = patch.dict('os.environ', ADMIN_URL=f'http://localhost:{self.server.server_port}',
                         STOA_ADMIN_API_TOKEN='unit-test')
        env.start()
        self.addCleanup(env.stop)
        self.bootstrap = load('bootstrap')

    def test_routes_are_declared_public(self):
        self.bootstrap.reconcile()
        self.assertEqual({k: v.get('public') for k, v in self.server.routes.items()},
                         {'demo-echo': True, 'demo-meteo': True})
        self.bootstrap.reconcile(check=True)

    def test_check_rejects_a_registry_without_public_routes(self):
        self.bootstrap.reconcile()
        for route in self.server.routes.values():
            route.pop('public', None)
        with self.assertRaises(ValueError):
            self.bootstrap.reconcile(check=True)


if __name__ == '__main__':
    unittest.main()
