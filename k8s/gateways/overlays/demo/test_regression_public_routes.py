"""The bootstrap must declare the demo routes public; no cluster access."""
import importlib.util
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch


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


class PublicRoutesRegressionTests(unittest.TestCase):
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
        spec = importlib.util.spec_from_file_location(
            'bootstrap', Path(__file__).with_name('bootstrap.py'))
        self.bootstrap = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.bootstrap)

    def test_regression_routes_are_declared_public(self):
        self.bootstrap.reconcile()
        self.assertEqual({k: v.get('public') for k, v in self.server.routes.items()},
                         {'demo-echo': True, 'demo-meteo': True})
        self.bootstrap.reconcile(check=True)

    def test_regression_check_rejects_routes_that_are_not_public(self):
        self.bootstrap.reconcile()
        for route in self.server.routes.values():
            route.pop('public', None)
        with self.assertRaises(ValueError):
            self.bootstrap.reconcile(check=True)


if __name__ == '__main__':
    unittest.main()
