"""Tests voor whisperlivekit/auth.py: rollen -> rechten, migratie oude rollen, CLI.
Standalone: python tests/test_auth.py (laadt de module los van het pakket)."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["TRIVIAS_AUTH_DIR"] = tempfile.mkdtemp()
spec = importlib.util.spec_from_file_location("auth", ROOT / "whisperlivekit" / "auth.py")
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)
CLI = [sys.executable, str(ROOT / "whisperlivekit" / "auth.py")]


def cli(*args, stdin=None):
    return subprocess.run(CLI + list(args), input=stdin, text=True, capture_output=True,
                          env=os.environ, encoding="utf-8")


def fresh_user(name):
    A._users_cache["mtime"] = None
    tok = A.make_token(name)
    return A.user_from_token(tok)


def test_multi_role_permissions():
    r = cli("add", "gt", "--role", "admin", "--role", "user", "--full-name", "G T", "--password-stdin",
            stdin="een-lang-wachtwoord\n")
    assert r.returncode == 0, r.stderr
    u = fresh_user("gt")
    assert u["roles"] == ["admin", "user"]
    assert u["role_labels"] == ["Beheerder", "Hoormedewerker"]
    for p in ("session.delete", "transcript.correct", "transcript.vaststellen", "session.record"):
        assert A.has_perm(u, p), p


def test_single_roles():
    cli("add", "beh", "--role", "admin", "--password-stdin", stdin="een-lang-wachtwoord\n")
    cli("add", "adv", "--role", "external", "--password-stdin", stdin="een-lang-wachtwoord\n")
    admin, ext = fresh_user("beh"), fresh_user("adv")
    assert A.has_perm(admin, "session.delete") and A.has_perm(admin, "session.view")
    assert not A.has_perm(admin, "transcript.correct") and not A.has_perm(admin, "session.record")
    assert not A.has_perm(ext, "session.view") and A.has_perm(ext, "session.view_shared")
    assert not A.has_perm(ext, "transcript.correct") and not A.has_perm(ext, "report.export")
    assert not A.has_perm(None, "session.view")


def test_roles_command_logs_out():
    cli("add", "wis", "--role", "user", "--password-stdin", stdin="een-lang-wachtwoord\n")
    A._users_cache["mtime"] = None
    tok = A.make_token("wis")
    assert A.user_from_token(tok)
    r = cli("roles", "wis", "admin")
    assert r.returncode == 0, r.stderr
    A._users_cache["mtime"] = None
    assert A.user_from_token(tok) is None, "nieuwe rollen gelden pas na opnieuw inloggen"
    assert fresh_user("wis")["roles"] == ["admin"]


def test_legacy_roles_migrated():
    path = A.auth_dir() / "users.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["users"]["oud1"] = {"role": "beheerder", "pw": A.hash_password("een-lang-wachtwoord"), "active": True, "pwver": 1}
    data["users"]["oud2"] = {"role": "hoormedewerker", "pw": A.hash_password("een-lang-wachtwoord"), "active": True, "pwver": 1}
    path.write_text(json.dumps(data), encoding="utf-8")
    assert fresh_user("oud1")["roles"] == ["admin"]
    assert fresh_user("oud2")["roles"] == ["user"]


def test_audit_records_roles_and_chain():
    A.audit("test", {"username": "gt", "roles": ["admin", "user"]})
    last = (A.auth_dir() / "audit.jsonl").read_text(encoding="utf-8").splitlines()[-1]
    assert json.loads(last)["roles"] == ["admin", "user"]
    n, problems = A.verify_audit()
    assert not problems, problems


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    order = ["test_multi_role_permissions", "test_single_roles", "test_roles_command_logs_out",
             "test_legacy_roles_migrated", "test_audit_records_roles_and_chain"]
    for name in order:
        globals()[name]()
        print(f"OK  {name}")
    print(f"{len(order)} tests geslaagd")
