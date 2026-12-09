"""Local dashboard accounts and in-memory HTTPS sessions."""
import argparse
from collections import deque
from dataclasses import dataclass
from getpass import getpass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
from tempfile import NamedTemporaryFile
from threading import Lock
import time


ROLES = {"viewer": 0, "operator": 1, "motion_operator": 2}
USERNAME = re.compile(r"[a-zA-Z0-9_.-]{1,48}")
ITERATIONS = 600_000
SESSION_SECONDS = 30 * 60


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)


def atomic_write(path, contents):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as pending:
        temp = Path(pending.name)
        try:
            pending.write(contents)
            pending.flush()
            os.fsync(pending.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def read_accounts(path):
    if path.stat().st_mode & 0o077:
        raise ValueError(f"Restrict dashboard account file permissions to 0600 ({path})")
    accounts = json.loads(path.read_text())
    if not isinstance(accounts, dict):
        raise ValueError("Invalid dashboard account file")
    for name, account in accounts.items():
        if (not USERNAME.fullmatch(name) or account["role"] not in ROLES
                or len(bytes.fromhex(account["salt"])) != 16
                or len(bytes.fromhex(account["hash"])) != 32):
            raise ValueError("Invalid dashboard account entry")
    return accounts


@dataclass
class Session:
    username: str
    role: str
    csrf: str
    expires: float
    teach_frame: object = None


class DashboardAuth:
    def __init__(self, accounts=None, *, session_seconds=SESSION_SECONDS):
        self.accounts = accounts or {}
        self.session_seconds = session_seconds
        self.sessions = {}
        self.attempts = deque()
        self.lock = Lock()
        self.dummy_salt = secrets.token_bytes(16)

    def login(self, peer, username, password, old_token):
        now = time.monotonic()
        with self.lock:
            while self.attempts and self.attempts[0][0] <= now - 60:
                self.attempts.popleft()
            if len(self.attempts) >= 60 or sum(address == peer for _, address in self.attempts) >= 8:
                return 429, None, None
            self.attempts.append((now, peer))
        if (not isinstance(username, str) or not USERNAME.fullmatch(username)
                or not isinstance(password, str) or len(password) > 256):
            return 401, None, None
        account = self.accounts.get(username)
        try:
            digest = password_hash(password, bytes.fromhex(account["salt"]) if account else self.dummy_salt)
        except UnicodeError:
            return 401, None, None
        if not hmac.compare_digest(digest, bytes.fromhex(account["hash"]) if account else bytes(32)):
            return 401, None, None
        now = time.monotonic()
        token = secrets.token_urlsafe(32)
        session = Session(username, account["role"], secrets.token_urlsafe(32), now + self.session_seconds)
        with self.lock:
            self.sessions = {key: value for key, value in self.sessions.items() if value.expires > now}
            self.sessions.pop(old_token, None)
            self.sessions[token] = session
        return 200, token, session

    def session(self, token):
        with self.lock:
            session = self.sessions.get(token)
            if session and session.expires <= time.monotonic():
                del self.sessions[token]
                return None
            return session

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)


def main():
    parser = argparse.ArgumentParser(description="Create or update a dashboard account")
    parser.add_argument("file", type=Path)
    parser.add_argument("username")
    parser.add_argument("role", choices=ROLES)
    args = parser.parse_args()
    if not USERNAME.fullmatch(args.username):
        parser.error("Use 1–48 ASCII letters, digits, periods, underscores or hyphens")
    accounts = read_accounts(args.file) if args.file.exists() else {}
    password = getpass("Password (12–256 characters): ")
    if not 12 <= len(password) <= 256 or password != getpass("Repeat password: "):
        parser.error("Password length or confirmation is invalid")
    salt = secrets.token_bytes(16)
    accounts[args.username] = {"role": args.role, "salt": salt.hex(),
                              "hash": password_hash(password, salt).hex()}
    atomic_write(args.file, json.dumps(accounts, indent=2) + "\n")


if __name__ == "__main__":
    main()
