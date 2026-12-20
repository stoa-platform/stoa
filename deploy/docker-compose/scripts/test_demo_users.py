"""Run demo_users.py against a local stub of the Keycloak admin endpoints it uses.

Run: cd deploy/docker-compose/scripts && python3 -m unittest test_demo_users -v
"""

import errno
import json
import os
import pty
import re
import select
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, call, patch

import demo_users

SCRIPT = Path(__file__).resolve().parent / "demo_users.py"
# Generated per run so no credential-like literal lives in the source.
STUB_ADMIN_SECRET = "stub-admin-" + uuid.uuid4().hex
TOKEN = "stub-access-token"
ROLES = {"tenant-admin": "role-tenant-admin", "viewer": "role-viewer"}
EXPECTED = {"demo-admin": "tenant-admin", "demo-consumer": "viewer"}


class StubState:
    def __init__(self):
        self.users = {}  # id -> representation
        self.passwords = {}  # id -> current password
        self.attempted_passwords = []
        self.roles = {}  # id -> [role names]
        self.calls = []
        self.reject_login = False
        self.fail_role_grant = False
        self.fail_password_reset_for = None
        self.lock = threading.Lock()


class StubHandler(BaseHTTPRequestHandler):
    state: StubState

    def log_message(self, *args):
        pass

    def _reply(self, status, payload=None, headers=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        self.send_response(status)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        if body:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _handle(self):
        state = self.state
        parsed = urllib.parse.urlsplit(self.path)
        path, query = parsed.path, urllib.parse.parse_qs(parsed.query)
        raw = self._body()
        with state.lock:
            state.calls.append((self.command, path))
            if path == "/realms/master/protocol/openid-connect/token" and self.command == "POST":
                form = urllib.parse.parse_qs(raw.decode())
                if state.reject_login or form.get("password") != [STUB_ADMIN_SECRET]:
                    return self._reply(401, {"error": "invalid_grant"})
                return self._reply(200, {"access_token": TOKEN})
            if self.headers.get("Authorization") != "Bearer " + TOKEN:
                return self._reply(401)
            root = "/admin/realms/stoa"
            if path == root + "/users" and self.command == "GET":
                name = query.get("username", [""])[0]
                found = [u for u in state.users.values() if u["username"] == name]
                return self._reply(200, found)
            if path == root + "/users" and self.command == "POST":
                rep = json.loads(raw)
                if any(u["username"] == rep["username"] for u in state.users.values()):
                    return self._reply(409)
                user_id = str(uuid.uuid4())
                state.users[user_id] = dict(rep, id=user_id)
                state.roles[user_id] = []
                return self._reply(201, headers={"Location": f"{root}/users/{user_id}"})
            match = re.fullmatch(root + r"/roles/([^/]+)", path)
            if match and self.command == "GET":
                name = urllib.parse.unquote(match.group(1))
                if name not in ROLES:
                    return self._reply(404)
                return self._reply(200, {"id": ROLES[name], "name": name})
            match = re.fullmatch(root + r"/users/([^/]+)/role-mappings/realm", path)
            if match and self.command == "GET" and match.group(1) in state.users:
                names = state.roles[match.group(1)]
                return self._reply(200, [{"id": ROLES[n], "name": n} for n in names])
            if match and self.command == "POST" and match.group(1) in state.users:
                if state.fail_role_grant:
                    return self._reply(500)
                state.roles[match.group(1)] += [r["name"] for r in json.loads(raw)]
                return self._reply(204)
            match = re.fullmatch(root + r"/users/([^/]+)/reset-password", path)
            if match and self.command == "PUT" and match.group(1) in state.users:
                cred = json.loads(raw)
                if cred.get("type") != "password" or cred.get("temporary") is not False:
                    return self._reply(400)
                state.attempted_passwords.append(cred["value"])
                if state.users[match.group(1)]["username"] == state.fail_password_reset_for:
                    return self._reply(500)
                state.passwords[match.group(1)] = cred["value"]
                return self._reply(204)
            return self._reply(404)

    do_GET = do_POST = do_PUT = _handle


def policy_compliant(password, username):
    return (
        len(password) == 24
        and re.search(r"[a-z]", password)
        and re.search(r"[A-Z]", password)
        and re.search(r"[0-9]", password)
        and re.search(r"[^A-Za-z0-9]", password)
        and password.lower() != username.lower()
    )


def read_terminal_lines(master_fd, terminal_fd):
    # Mark the end after the child exits, keeping the slave open while we drain it.
    # A PTY hangup can discard buffered output, and a quiet run still needs an end marker.
    end_marker = b"\x04"
    os.write(terminal_fd, end_marker)
    os.set_blocking(master_fd, False)
    output = bytearray()
    deadline = time.monotonic() + 5
    while not output.endswith(end_marker):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([master_fd], [], [], remaining)[0]:
            raise TimeoutError("timed out draining pseudo-terminal output")
        try:
            chunk = os.read(master_fd, 4096)
        except BlockingIOError:
            continue
        if not chunk:
            raise EOFError("pseudo-terminal closed before the end marker")
        output.extend(chunk)
    return output[:-1].decode("utf-8").splitlines()


class DemoUsersCliTest(unittest.TestCase):
    def test_regression_terminal_reader_retries_after_eagain(self):
        master_fd, terminal_fd = pty.openpty()
        self.addCleanup(os.close, master_fd)
        self.addCleanup(os.close, terminal_fd)
        os.write(terminal_fd, b"first line\nsecond line\n")

        terminal_read = os.read

        def read_after_eagain(fd, size):
            if read.call_count == 1:
                raise BlockingIOError(errno.EAGAIN, "try again")
            return terminal_read(fd, size)

        with patch.object(os, "read", side_effect=read_after_eagain) as read:
            self.assertEqual(read_terminal_lines(master_fd, terminal_fd), ["first line", "second line"])

    def test_regression_show_once_keeps_password_out_of_status_output(self):
        kc = Mock(spec=demo_users.Keycloak)
        kc.find_user.return_value = None
        kc.create_user.return_value = "demo-user-id"
        master_fd, terminal_fd = pty.openpty()
        self.addCleanup(os.close, master_fd)
        self.addCleanup(os.close, terminal_fd)

        with patch.object(demo_users, "print", create=True) as status:
            updated = demo_users.ensure_user(
                kc, "demo-admin", "tenant-admin", "custom-demo", False, Path(os.devnull), terminal_fd
            )
        terminal_lines = read_terminal_lines(master_fd, terminal_fd)

        self.assertTrue(updated)
        kc.create_user.assert_called_once_with("demo-admin", "custom-demo")
        kc.grant_realm_role.assert_called_once_with("demo-user-id", "tenant-admin")
        self.assertEqual(kc.set_password.call_count, 1)
        password = kc.set_password.call_args.args[1]
        self.assertTrue(
            status.call_args_list == [call("demo-admin: created with role tenant-admin", flush=True)],
            "unexpected status output",
        )
        self.assertTrue(terminal_lines == [f"demo-admin\t{password}"], "unexpected terminal output")

    def test_regression_show_once_names_account_when_terminal_write_fails(self):
        kc = Mock(spec=demo_users.Keycloak)
        kc.find_user.return_value = None
        kc.create_user.return_value = "demo-user-id"
        master_fd, terminal_fd = pty.openpty()
        self.addCleanup(os.close, terminal_fd)
        master = os.fdopen(master_fd, "rb", buffering=0)
        self.addCleanup(master.close)
        kc.set_password.side_effect = lambda *_: master.close()

        with patch.object(demo_users, "print", create=True) as status:
            with self.assertRaisesRegex(
                demo_users.Failure,
                r"^demo-admin: password set but could not be displayed; rerun with --rotate$",
            ):
                demo_users.ensure_user(
                    kc, "demo-admin", "tenant-admin", "custom-demo", False, Path(os.devnull), terminal_fd
                )

        self.assertEqual(kc.set_password.call_count, 1)
        status.assert_not_called()

    def test_regression_show_once_requires_controlling_terminal(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--show-once"],
            env={
                **os.environ,
                "KEYCLOAK_ADMIN_PASSWORD": STUB_ADMIN_SECRET,
                "KEYCLOAK_URL": "invalid",
                "DEMO_TENANT_ID": "demo-tenant",
            },
            capture_output=True,
            text=True,
            start_new_session=True,
            timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("--show-once requires a controlling terminal", result.stderr)


class DemoUsersTest(unittest.TestCase):
    def setUp(self):
        self.state = StubState()
        handler = type("Handler", (StubHandler,), {"state": self.state})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workdir = Path(self.tmp.name).resolve()
        (self.workdir / ".env").touch()
        self.password_file = self.workdir / "demo-users.txt"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def run_script(self, *args, terminal_fd=None, script=SCRIPT, admin_password=STUB_ADMIN_SECRET):
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.lower().endswith("_proxy") and not key.startswith("KEYCLOAK")
        }
        env.update(
            KEYCLOAK_URL=f"http://127.0.0.1:{self.server.server_address[1]}",
            DEMO_TENANT_ID="demo-tenant",
            PYTHONDONTWRITEBYTECODE="1",
            HOME=self.tmp.name,
        )
        if admin_password is not None:
            env["KEYCLOAK_ADMIN_PASSWORD"] = admin_password
        command = [sys.executable]
        pass_fds = ()
        if terminal_fd is not None:
            pass_fds = (terminal_fd,)
            # Attach the terminal independently of the three standard streams.
            command += [
                "-c",
                "import fcntl, os, sys, termios\n"
                "terminal_fd = int(sys.argv.pop(1))\n"
                "fcntl.ioctl(terminal_fd, termios.TIOCSCTTY, 0)\n"
                "os.close(terminal_fd)\n"
                "os.execv(sys.executable, [sys.executable, *sys.argv[1:]])",
                str(terminal_fd),
            ]
        result = subprocess.run(
            [*command, str(script), *args],
            cwd=self.workdir,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            start_new_session=True,
            pass_fds=pass_fds,
            timeout=60,
        )
        combined = result.stdout + result.stderr
        passwords = [*self.state.attempted_passwords, STUB_ADMIN_SECRET]
        for password in passwords:
            self.assertFalse(password in combined, "password found in command output")
        self.assert_no_password_in_files(passwords)
        return result

    def run_interactively(self, *args, script=SCRIPT):
        master_fd, terminal_fd = pty.openpty()
        try:
            result = self.run_script(*args, terminal_fd=terminal_fd, script=script)
            return result, read_terminal_lines(master_fd, terminal_fd)
        finally:
            os.close(terminal_fd)
            os.close(master_fd)

    def user_by_name(self, username):
        return next(u for u in self.state.users.values() if u["username"] == username)

    def assert_no_password_in_files(self, passwords):
        for path in self.workdir.rglob("*"):
            if path != self.password_file and path.is_file():
                content = path.read_bytes()
                for password in passwords:
                    self.assertFalse(password.encode() in content, f"password found in {path}")

    def saved_passwords(self, result, *usernames):
        self.assertIn(str(self.password_file), result.stdout)
        self.assertTrue(self.password_file.is_file())
        self.assertEqual(stat.S_IMODE(self.password_file.stat().st_mode), 0o600)
        entries = self.password_file.read_text(encoding="utf-8").splitlines()
        passwords = dict(line.split("\t", 1) for line in entries)
        self.assertTrue(set(passwords) == set(usernames), "unexpected account names in password file")
        self.assertEqual(len(entries), len(usernames))
        for username, password in passwords.items():
            self.assertTrue(policy_compliant(password, username), "policy violation")
            self.assertTrue(
                self.state.passwords[self.user_by_name(username)["id"]] == password,
                f"saved password does not match Keycloak for {username}",
            )
        return passwords

    def mutating_calls(self):
        return [
            (m, p)
            for m, p in self.state.calls
            if (m == "POST" and (p.endswith("/users") or p.endswith("/role-mappings/realm")))
            or p.endswith("/reset-password")
        ]

    def first_run(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.saved_passwords(result, *EXPECTED)

    def test_first_run_creates_both_accounts(self):
        saved = self.first_run()
        for username, role in EXPECTED.items():
            user = self.user_by_name(username)
            self.assertTrue(user["enabled"])
            self.assertEqual(user["email"], f"{username}@demo.invalid")
            self.assertIs(user["emailVerified"], True)
            self.assertTrue(user["firstName"] and user["lastName"])
            self.assertEqual(user["attributes"], {"tenant_id": ["demo-tenant"]})
            self.assertEqual(self.state.roles[user["id"]], [role])
        self.assertTrue(saved["demo-admin"] != saved["demo-consumer"], "passwords match")

    def test_tty_with_dotenv_in_script_parent_keeps_passwords_off_terminal(self):
        self.password_file = self.workdir / "compose" / "demo-users.txt"
        script = self.password_file.parent / "scripts" / SCRIPT.name
        script.parent.mkdir(parents=True)
        shutil.copyfile(SCRIPT, script)
        (self.workdir / ".env").unlink()
        (self.password_file.parent / ".env").touch()

        result, terminal = self.run_interactively(script=script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(terminal, "unexpected terminal output")
        self.saved_passwords(result, *EXPECTED)

    def test_regression_show_once_displays_only_new_passwords_on_terminal(self):
        first, terminal = self.run_interactively("--show-once")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(len(terminal), len(EXPECTED))
        self.assertFalse(STUB_ADMIN_SECRET in "\n".join(terminal), "admin password displayed")
        for username, role in EXPECTED.items():
            user = self.user_by_name(username)
            password = self.state.passwords[user["id"]]
            self.assertTrue(policy_compliant(password, username), "policy violation")
            self.assertTrue(f"{username}\t{password}" in terminal, "saved password not displayed")
            self.assertIn(f"{username}: created with role {role}", first.stdout)
            self.assertEqual(user["attributes"], {"tenant_id": ["demo-tenant"]})
            self.assertEqual(self.state.roles[user["id"]], [role])
        self.assertFalse(self.password_file.exists())

        self.state.calls.clear()
        second, terminal = self.run_interactively("--show-once")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertFalse(terminal, "rerun displayed terminal output")
        self.assertEqual(self.mutating_calls(), [])
        self.assertFalse(self.password_file.exists())

    def test_regression_show_once_displays_no_password_for_failed_update(self):
        self.state.fail_password_reset_for = "demo-consumer"

        result, terminal = self.run_interactively("--show-once")

        self.assertEqual(result.returncode, 1)
        self.assertIn("demo-consumer:", result.stderr)
        admin_id = self.user_by_name("demo-admin")["id"]
        consumer_id = self.user_by_name("demo-consumer")["id"]
        self.assertNotIn(consumer_id, self.state.passwords)
        self.assertEqual(len(self.state.attempted_passwords), 2)
        first_password = self.state.attempted_passwords[0]
        self.assertTrue(self.state.passwords[admin_id] == first_password, "first password changed")
        self.assertEqual(len(terminal), 1)
        self.assertTrue(terminal[0] == f"demo-admin\t{first_password}", "unexpected terminal output")
        self.assertFalse(self.password_file.exists())

        self.state.calls.clear()
        rerun, terminal = self.run_interactively("--show-once")
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        self.assertIn("demo-consumer: already exists, skipped", rerun.stdout)
        self.assertFalse(terminal, "rerun displayed terminal output")
        self.assertEqual(self.mutating_calls(), [])
        self.assertNotIn(consumer_id, self.state.passwords)

    def test_rerun_leaves_existing_accounts_unchanged(self):
        self.first_run()
        before = self.password_file.stat()
        content = self.password_file.read_bytes()
        self.state.calls.clear()
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.mutating_calls(), [])
        self.assertEqual(result.stdout.count("already exists, password unchanged"), 2)
        after = self.password_file.stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.assertTrue(self.password_file.read_bytes() == content, "password file changed")

    def test_rotate_replaces_saved_passwords(self):
        old = self.first_run()
        self.password_file.chmod(0o644)
        self.state.calls.clear()
        result = self.run_script("--rotate")
        self.assertEqual(result.returncode, 0, result.stderr)
        new = self.saved_passwords(result, *EXPECTED)
        self.assertFalse(any(m == "POST" and p.endswith("/users") for m, p in self.state.calls))
        for username in EXPECTED:
            self.assertTrue(new[username] != old[username], f"password unchanged for {username}")

    def test_partial_rotation_keeps_passwords_in_sync_with_keycloak(self):
        old = self.first_run()
        self.state.fail_password_reset_for = "demo-consumer"

        result = self.run_script("--rotate")
        self.assertEqual(result.returncode, 1)
        saved = self.saved_passwords(result, *EXPECTED)
        self.assertTrue(saved["demo-admin"] != old["demo-admin"], "first password did not rotate")
        self.assertTrue(saved["demo-consumer"] == old["demo-consumer"], "second password changed")

    def test_regression_rejected_login_prints_no_password(self):
        self.state.reject_login = True
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("admin login failed", result.stderr)
        self.assertFalse(self.password_file.exists())
        self.assertEqual(self.state.users, {})
        self.assertEqual(self.state.passwords, {})

    def test_regression_role_grant_failure_is_repaired_by_rotate(self):
        self.state.fail_role_grant = True
        failed = self.run_script()
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("rerun with --rotate", failed.stderr)
        self.assertFalse(self.password_file.exists())
        admin_id = self.user_by_name("demo-admin")["id"]
        self.assertEqual(self.state.roles[admin_id], [])
        self.assertEqual(self.state.passwords, {})

        # A plain rerun reports the missing role but leaves the existing account untouched
        # (it still creates demo-consumer, which the failed run never reached).
        self.state.fail_role_grant = False
        self.state.calls.clear()
        rerun = self.run_script()
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        self.assertEqual([c for c in self.mutating_calls() if admin_id in c[1]], [])
        self.assertIn("demo-admin: already exists, password unchanged; role tenant-admin missing", rerun.stdout)
        self.assertEqual(self.state.roles[admin_id], [])
        self.assertEqual(self.state.passwords.get(admin_id), None)
        self.saved_passwords(rerun, "demo-consumer")

        # --rotate restores the role and sets a password, without duplicating roles.
        rotated = self.run_script("--rotate")
        self.assertEqual(rotated.returncode, 0, rotated.stderr)
        self.saved_passwords(rotated, *EXPECTED)
        self.assertIn("role tenant-admin restored", rotated.stdout)
        for username, role in EXPECTED.items():
            user_id = self.user_by_name(username)["id"]
            self.assertEqual(self.state.roles[user_id], [role])

    def test_missing_admin_password_is_refused(self):
        result = self.run_script(admin_password=None)
        self.assertEqual(result.returncode, 2)
        self.assertIn("KEYCLOAK_ADMIN_PASSWORD is not set", result.stderr)
        self.assertEqual(self.state.calls, [])
        self.assertFalse(self.password_file.exists())


if __name__ == "__main__":
    unittest.main()
