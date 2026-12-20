#!/usr/bin/env python3
"""Create the demo accounts of the Docker Compose stack.

Accounts:
  demo-admin     realm role tenant-admin
  demo-consumer  realm role viewer

Environment:
  KEYCLOAK_ADMIN_PASSWORD  master admin password (required, from the generated .env)
  KEYCLOAK_ADMIN           master admin username (default: admin)
  KEYCLOAK_URL             default: http://localhost:${PORT_KEYCLOAK:-8080}
  DEMO_TENANT_ID           tenant_id attribute of both accounts (default: demo-tenant)

Generated passwords are saved in demo-users.txt (mode 0600) next to the .env in
the current directory, or in the Docker Compose directory if there is no local
.env. Stdout reports only account status and the path when the file is updated.
Existing accounts are left unchanged unless --rotate is given, which also restores
a missing role.

Use --show-once to display new passwords on the controlling terminal after
Keycloak accepts them, without creating or updating demo-users.txt.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import secrets
import string
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from contextlib import ExitStack
from pathlib import Path

REALM = "stoa"
DEMO_USERS = (("demo-admin", "tenant-admin"), ("demo-consumer", "viewer"))
PASSWORD_LENGTH = 24
SPECIALS = "!#%+-.:=?@^_~"
EMAIL_DOMAIN = "demo.invalid"


class Failure(Exception):
    """Value-free failure: the message never contains a secret or a response body."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Failure("redirect refused")


def generate_password(username: str) -> str:
    """Return a password satisfying the realm policy (length, classes, not the username)."""
    classes = (string.ascii_lowercase, string.ascii_uppercase, string.digits, SPECIALS)
    alphabet = "".join(classes)
    rng = secrets.SystemRandom()
    while True:
        chars = [secrets.choice(group) for group in classes]
        chars += [secrets.choice(alphabet) for _ in range(PASSWORD_LENGTH - len(chars))]
        rng.shuffle(chars)
        password = "".join(chars)
        if password.lower() != username.lower():
            return password


class Keycloak:
    def __init__(self, url: str, username: str, password: str):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise Failure("invalid KEYCLOAK_URL")
        self.url = url.rstrip("/")
        self.root = "/admin/realms/" + urllib.parse.quote(REALM, safe="")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        self.token = ""
        form = urllib.parse.urlencode(
            {
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": username,
                "password": password,
            }
        ).encode()
        try:
            result = self._send("POST", "/realms/master/protocol/openid-connect/token", form, form=True)
        except Failure:
            raise Failure("admin login failed (check KEYCLOAK_ADMIN_PASSWORD)") from None
        self.token = result.get("access_token", "") if isinstance(result, dict) else ""
        if not self.token:
            raise Failure("admin login failed (no access token)")

    def _send(self, method: str, path: str, data=None, *, form: bool = False):
        if form:
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            body = data
        else:
            headers = {"Content-Type": "application/json", "Authorization": "Bearer " + self.token}
            body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(self.url + path, data=body, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=15) as response:
                raw = response.read(1048577)
        except urllib.error.HTTPError as error:
            # Only the method, path and status are reported, never a body.
            raise Failure(f"{method} {path.split('?')[0]} returned HTTP {error.code}") from None
        except (urllib.error.URLError, OSError):
            raise Failure(f"cannot reach Keycloak at {self.url}") from None
        if len(raw) > 1048576:
            raise Failure("response too large")
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            raise Failure("invalid JSON response") from None

    def call(self, method: str, path: str, data=None):
        return self._send(method, self.root + path, data)

    def find_user(self, username: str):
        query = urllib.parse.urlencode({"username": username, "exact": "true"})
        users = self.call("GET", "/users?" + query)
        if not isinstance(users, list):
            raise Failure("invalid user search response")
        for user in users:
            if isinstance(user, dict) and user.get("username") == username:
                return user
        return None

    def create_user(self, username: str, tenant_id: str) -> str:
        self.call(
            "POST",
            "/users",
            {
                "username": username,
                # The realm profile requires an email and the realm verifies emails;
                # a non-routable, pre-verified address avoids a blocking first login.
                "email": f"{username}@{EMAIL_DOMAIN}",
                "emailVerified": True,
                "firstName": "Demo",
                "lastName": username.split("-", 1)[-1].capitalize(),
                "enabled": True,
                "attributes": {"tenant_id": [tenant_id]},
            },
        )
        user = self.find_user(username)
        if not user or not user.get("id"):
            raise Failure(f"{username} not found after creation")
        return user["id"]

    def has_realm_role(self, user_id: str, role_name: str) -> bool:
        mappings = self.call("GET", f"/users/{urllib.parse.quote(user_id, safe='')}/role-mappings/realm")
        if not isinstance(mappings, list):
            raise Failure("invalid role mapping response")
        return any(isinstance(m, dict) and m.get("name") == role_name for m in mappings)

    def grant_realm_role(self, user_id: str, role_name: str) -> None:
        role = self.call("GET", "/roles/" + urllib.parse.quote(role_name, safe=""))
        if not isinstance(role, dict) or not role.get("id"):
            raise Failure(f"realm role {role_name} not found")
        mapping = [{"id": role["id"], "name": role["name"]}]
        self.call("POST", f"/users/{urllib.parse.quote(user_id, safe='')}/role-mappings/realm", mapping)

    def set_password(self, user_id: str, password: str) -> None:
        self.call(
            "PUT",
            f"/users/{urllib.parse.quote(user_id, safe='')}/reset-password",
            {"type": "password", "value": password, "temporary": False},
        )


def set_demo_password(kc: Keycloak, user_id: str, username: str, password_file: Path) -> None:
    try:
        fd = os.open(password_file, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        lines = []
    else:
        with os.fdopen(fd, "rb") as saved:
            lines = saved.read().splitlines()

    password = generate_password(username)
    prefix = f"{username}\t".encode()
    with tempfile.TemporaryDirectory(dir=password_file.parent) as temp_dir:
        staged = Path(temp_dir) / password_file.name
        fd = os.open(staged, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as saved:
            os.fchmod(saved.fileno(), 0o600)
            saved.writelines(line + b"\n" for line in lines if not line.startswith(prefix))
            saved.write(prefix + password.encode() + b"\n")
        # Keep the previous file available until Keycloak accepts this password.
        kc.set_password(user_id, password)
        staged.replace(password_file)


def ensure_user(
    kc: Keycloak,
    username: str,
    role: str,
    tenant_id: str,
    rotate: bool,
    password_file: Path,
    terminal_fd: int | None = None,
) -> bool:
    existing = kc.find_user(username)
    if existing:
        user_id = existing.get("id")
        if not user_id:
            raise Failure(f"{username} has no id")
        has_role = kc.has_realm_role(user_id, role)
        if not rotate:
            # A plain rerun never modifies an existing account.
            note = "" if has_role else f"; role {role} missing, rerun with --rotate to repair"
            status = "password unchanged" if terminal_fd is None else "skipped"
            print(f"{username}: already exists, {status}{note}")
            return False
        action = "password rotated"
        if not has_role:
            # Repairs an account left without its role by an interrupted earlier run.
            kc.grant_realm_role(user_id, role)
            action += f", role {role} restored"
    else:
        user_id = kc.create_user(username, tenant_id)
        try:
            kc.grant_realm_role(user_id, role)
        except Failure as error:
            raise Failure(f"{username}: {error}; rerun with --rotate to finish setup") from None
        action = f"created with role {role}"
    try:
        if terminal_fd is None:
            set_demo_password(kc, user_id, username, password_file)
        else:
            password = generate_password(username)
            kc.set_password(user_id, password)
    except Failure as error:
        hint = "" if existing else "; rerun with --rotate to finish setup"
        raise Failure(f"{username}: {error}{hint}") from None
    if terminal_fd is not None:
        # Write the accepted password directly, without buffering it for a later flush.
        output = f"{username}\t{password}\n".encode("utf-8")
        try:
            while output:
                written = os.write(terminal_fd, output)
                if written == 0:
                    raise OSError("terminal write made no progress")
                output = output[written:]
        except OSError:
            raise Failure(f"{username}: password set but could not be displayed; rerun with --rotate") from None
    print(f"{username}: {action}", flush=True)
    return True


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--rotate",
        action="store_true",
        help="generate and save a new password for existing demo accounts",
    )
    mode.add_argument(
        "--show-once",
        action="store_true",
        help="display passwords for newly created demo accounts on the controlling terminal",
    )
    args = parser.parse_args(argv)

    admin_password = os.environ.get("KEYCLOAK_ADMIN_PASSWORD", "")
    if not admin_password:
        print("error: KEYCLOAK_ADMIN_PASSWORD is not set (source the generated .env)", file=sys.stderr)
        return 2
    admin_user = os.environ.get("KEYCLOAK_ADMIN") or "admin"
    port = os.environ.get("PORT_KEYCLOAK") or "8080"
    url = os.environ.get("KEYCLOAK_URL") or f"http://localhost:{port}"
    tenant_id = os.environ.get("DEMO_TENANT_ID") or "demo-tenant"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", tenant_id):
        print("error: DEMO_TENANT_ID is invalid", file=sys.stderr)
        return 2

    env_dir = Path.cwd()
    if not (env_dir / ".env").is_file():
        env_dir = Path(__file__).resolve().parents[1]
    password_file = env_dir / "demo-users.txt"
    updated = False
    try:
        with ExitStack() as stack:
            terminal_fd = None
            if args.show_once:
                try:
                    terminal_fd = os.open("/dev/tty", os.O_WRONLY | os.O_NOCTTY)
                except OSError:
                    raise Failure("--show-once requires a controlling terminal") from None
                stack.callback(os.close, terminal_fd)
                if not os.isatty(terminal_fd):
                    raise Failure("--show-once requires a controlling terminal")
            kc = Keycloak(url, admin_user, admin_password)
            dir_fd = os.open(env_dir, os.O_RDONLY | os.O_DIRECTORY)
            stack.callback(os.close, dir_fd)
            # Serialize account updates for this directory, regardless of the output mode.
            fcntl.flock(dir_fd, fcntl.LOCK_EX)
            for username, role in DEMO_USERS:
                if ensure_user(kc, username, role, tenant_id, args.rotate, password_file, terminal_fd):
                    updated = True
    except Failure as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except OSError:
        message = (
            "could not complete --show-once setup; use --rotate if a password was lost"
            if args.show_once
            else "could not update the demo accounts file"
        )
        print(f"error: {message}", file=sys.stderr)
        return 1
    finally:
        if updated and not args.show_once:
            print(password_file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
