"""Inloggen, rollen en logboek voor Trivias (MVP, volledig lokaal).

- Lokale accounts in <TRIVIAS_AUTH_DIR>/users.json (standaard ./auth, naast
  ./recordings). Wachtwoorden met scrypt (stdlib), nooit in klare tekst.
- Ingelogd = een HMAC-ondertekende cookie (sleutel in <auth>/secret.key, één keer
  gegenereerd). Stateless, dus een serverherstart logt niemand uit. Een nieuw
  wachtwoord of een geblokkeerd account maakt bestaande cookies ongeldig (pwver).
- Logboek: <auth>/audit.jsonl, alleen toevoegen (wie, wat, wanneer, waarop).
- Rollen: "hoormedewerker" en "beheerder". Accounts beheren gaat via de
  commandoregel (user 2026-12-06), niet via de UI:

    wlk-user add <naam> --role hoormedewerker|beheerder [--full-name "..."]
    wlk-user passwd <naam>
    wlk-user disable <naam> | enable <naam>
    wlk-user list
    wlk-user audit [--tail 50]

  (zonder geïnstalleerd entrypoint: python -m whisperlivekit.auth ...)

Niets hiervan gaat naar buiten (CLAUDE.md: on-premises only). Later kan een
centrale overheidsinlog (OIDC/SSO) user_from_request() vervangen; de rest
(rollen, logboek) blijft dan gelijk.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

ROLES = ("hoormedewerker", "beheerder")
COOKIE_NAME = "trivias_session"
SESSION_TTL_S = 12 * 3600
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
MIN_PASSWORD_LEN = 10

# scrypt-parameters (OWASP-minimum voor scrypt: N=2^17 is beter, maar 2^15 houdt
# inloggen onder ~100 ms op een gewone server; ruim voldoende voor een lokaal systeem).
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2 ** 15, 8, 1

# Brute-force-rem: na zoveel fouten per gebruikersnaam even blokkeren.
MAX_FAILURES = 5
LOCKOUT_S = 60

_lock = threading.Lock()
_users_cache: dict = {"mtime": None, "data": None}
_failures: dict[str, list[float]] = {}


def auth_dir() -> Path:
    return Path(os.environ.get("TRIVIAS_AUTH_DIR", "auth"))


def _users_path() -> Path:
    return auth_dir() / "users.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------- wachtwoorden ----------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P,
                        maxmem=128 * _SCRYPT_N * _SCRYPT_R * 2, dklen=32)
    return "scrypt${}${}${}${}${}".format(_SCRYPT_N, _SCRYPT_R, _SCRYPT_P,
                                         base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_b64, dk_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        n, r, p = int(n), int(r), int(p)
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(dk_b64)
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                            maxmem=128 * n * r * 2, dklen=len(expected))
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


# ---------- gebruikers ----------

def load_users() -> dict:
    """{naam: {role, pw, active, pwver, full_name, created}}; gecachet op mtime."""
    path = _users_path()
    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        return {}
    with _lock:
        if _users_cache["mtime"] != mtime:
            _users_cache["data"] = json.loads(path.read_text(encoding="utf-8")).get("users", {})
            _users_cache["mtime"] = mtime
        return _users_cache["data"]


def _save_users(users: dict) -> None:
    path = _users_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"users": users}, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


def has_users() -> bool:
    return bool(load_users())


def _public(name: str, u: dict) -> dict:
    return {"username": name, "role": u.get("role"), "full_name": u.get("full_name") or name}


# ---------- sessiecookie ----------

def _secret() -> bytes:
    path = auth_dir() / "secret.key"
    with _lock:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(secrets.token_bytes(32))
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        return path.read_bytes()


def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def make_token(username: str) -> str:
    u = load_users()[username]
    payload = f"{username}|{u.get('pwver', 1)}|{int(time.time()) + SESSION_TTL_S}"
    raw = base64.urlsafe_b64encode(payload.encode("utf-8")).decode().rstrip("=")
    return f"{raw}.{_sign(payload)}"


def user_from_token(token: Optional[str]) -> Optional[dict]:
    """Geldige cookie van een actief account -> {username, role, full_name}, anders None.
    De rol komt altijd uit users.json, nooit uit de cookie."""
    if not token or "." not in token:
        return None
    raw, sig = token.rsplit(".", 1)
    try:
        payload = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8")
        username, pwver, exp = payload.split("|")
    except Exception:
        return None
    if not hmac.compare_digest(sig, _sign(payload)):
        return None
    if int(exp) < time.time():
        return None
    u = load_users().get(username)
    if not u or not u.get("active", True) or str(u.get("pwver", 1)) != pwver:
        return None
    return _public(username, u)


# ---------- inloggen ----------

def check_login(username: str, password: str) -> tuple[Optional[dict], str]:
    """-> (gebruiker, "") of (None, reden). Reden alleen voor het logboek; de
    gebruiker krijgt altijd dezelfde melding (geen hint of de naam bestaat)."""
    username = (username or "").strip().lower()
    now = time.time()
    with _lock:
        recent = [t for t in _failures.get(username, []) if now - t < LOCKOUT_S]
        _failures[username] = recent
        if len(recent) >= MAX_FAILURES:
            return None, "tijdelijk geblokkeerd (te veel pogingen)"
    u = load_users().get(username)
    ok = bool(u) and u.get("active", True) and verify_password(password or "", u.get("pw", ""))
    if not ok:
        with _lock:
            _failures.setdefault(username, []).append(now)
        reason = "onbekende gebruiker" if not u else ("account geblokkeerd" if not u.get("active", True)
                                                     else "verkeerd wachtwoord")
        return None, reason
    with _lock:
        _failures.pop(username, None)
    return _public(username, u), ""


def is_locked_out(username: str) -> bool:
    now = time.time()
    with _lock:
        return len([t for t in _failures.get((username or "").strip().lower(), []) if now - t < LOCKOUT_S]) >= MAX_FAILURES


# ---------- logboek ----------

# Hash-keten: elke regel draagt "prev" = sha256 van de vorige regel (zoals geschreven).
# Een weggehaalde of aangepaste regel breekt de keten vanaf dat punt -> zichtbaar met
# `wlk-user audit --verify`. Geen volledige manipulatiebestendigheid (wie schrijfrechten
# heeft kan de hele keten herschrijven); daarvoor later externe verankering van de
# laatste hash. Voorbereid, niet uitgebouwd (afspraak 2026-12-06).
_GENESIS = "0" * 64


def _line_hash(line: str) -> str:
    return hashlib.sha256(line.rstrip("\r\n").encode("utf-8")).hexdigest()


def _tail_hash(path: Path) -> str:
    """Hash van de laatste regel van het bestand (zonder alles in te lezen)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            end = f.tell()
            if end == 0:
                return _GENESIS
            pos, buf = end, b""
            while pos > 0 and buf.rstrip(b"\n").count(b"\n") < 1:
                step = min(4096, pos)
                pos -= step
                f.seek(pos)
                buf = f.read(step) + buf
            last = buf.rstrip(b"\r\n").split(b"\n")[-1].decode("utf-8")
            return _line_hash(last)
    except FileNotFoundError:
        return _GENESIS


def audit(action: str, user: Optional[dict] = None, ip: Optional[str] = None, **details) -> None:
    """Eén regel in audit.jsonl. Nooit wachtwoorden of transcripttekst meegeven
    (behalve bij correcties, waar oud/nieuw juist het bewijs is)."""
    entry = {"ts": _now_iso(), "action": action,
             "user": (user or {}).get("username"), "role": (user or {}).get("role"), "ip": ip}
    entry.update({k: v for k, v in details.items() if v is not None})
    path = auth_dir() / "audit.jsonl"
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Elke keer de staart lezen: goedkoop, en blijft correct als de CLI (ander
        # proces) tussendoor ook schreef.
        entry["prev"] = _tail_hash(path)
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        # newline="\n": op Windows schrijft tekstmodus anders \r\n
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())


def verify_audit() -> tuple[int, list[str]]:
    """-> (aantal regels, problemen). Regels van vóór de hash-keten (zonder "prev")
    worden overgeslagen; vanaf de eerste regel met "prev" moet de keten sluiten."""
    path = auth_dir() / "audit.jsonl"
    if not path.exists():
        return 0, []
    problems, prev_line, chained, n = [], None, False, 0
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            entry = json.loads(line)
        except Exception:
            problems.append(f"regel {n}: geen geldige JSON")
            prev_line = line
            continue
        if "prev" in entry:
            expected = _line_hash(prev_line) if prev_line is not None else _GENESIS
            if entry["prev"] != expected:
                problems.append(f"regel {n}: keten breekt (vorige regel gewijzigd of verwijderd)")
            chained = True
        elif chained:
            problems.append(f"regel {n}: mist de ketenverwijzing")
        prev_line = line
    return n, problems


# ---------- commandoregel ----------

def _read_new_password(from_stdin: bool) -> str:
    if from_stdin:
        pw = sys.stdin.readline().rstrip("\n")
    else:
        pw = getpass.getpass("Nieuw wachtwoord: ")
        if pw != getpass.getpass("Nog een keer: "):
            sys.exit("Wachtwoorden verschillen.")
    if len(pw) < MIN_PASSWORD_LEN:
        sys.exit(f"Wachtwoord te kort (minimaal {MIN_PASSWORD_LEN} tekens).")
    return pw


def main(argv: Optional[list] = None) -> None:
    ap = argparse.ArgumentParser(prog="wlk-user", description="Trivias-accounts beheren (lokaal).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="nieuw account")
    a.add_argument("username")
    a.add_argument("--role", choices=ROLES, required=True)
    a.add_argument("--full-name", default=None)
    a.add_argument("--password-stdin", action="store_true", help="wachtwoord van stdin (scripts)")
    p = sub.add_parser("passwd", help="wachtwoord wijzigen (logt bestaande sessies uit)")
    p.add_argument("username")
    p.add_argument("--password-stdin", action="store_true")
    for name, hlp in (("disable", "account blokkeren (logt direct uit)"), ("enable", "account deblokkeren")):
        sub.add_parser(name, help=hlp).add_argument("username")
    sub.add_parser("list", help="accounts tonen")
    au = sub.add_parser("audit", help="laatste regels van het logboek")
    au.add_argument("--tail", type=int, default=50)
    au.add_argument("--verify", action="store_true", help="controleer de hash-keten")
    args = ap.parse_args(argv)

    users = dict(load_users())
    actor = {"username": f"cli:{getpass.getuser()}", "role": "cli"}
    if args.cmd == "add":
        name = args.username.strip().lower()
        if not USERNAME_RE.match(name):
            sys.exit("Ongeldige gebruikersnaam (kleine letters, cijfers, . _ -; 2-64 tekens).")
        if name in users:
            sys.exit(f"{name} bestaat al.")
        users[name] = {"role": args.role, "pw": hash_password(_read_new_password(args.password_stdin)),
                       "active": True, "pwver": 1, "full_name": args.full_name, "created": _now_iso()}
        _save_users(users)
        audit("account_aangemaakt", actor, target=name, target_role=args.role)
        print(f"Account {name} ({args.role}) aangemaakt.")
    elif args.cmd == "passwd":
        u = users.get(args.username) or sys.exit("Onbekend account.")
        u["pw"] = hash_password(_read_new_password(args.password_stdin))
        u["pwver"] = int(u.get("pwver", 1)) + 1
        _save_users(users)
        audit("wachtwoord_gewijzigd", actor, target=args.username)
        print("Wachtwoord gewijzigd; bestaande sessies zijn uitgelogd.")
    elif args.cmd in ("disable", "enable"):
        u = users.get(args.username) or sys.exit("Onbekend account.")
        u["active"] = args.cmd == "enable"
        u["pwver"] = int(u.get("pwver", 1)) + 1
        _save_users(users)
        audit(f"account_{'gedeblokkeerd' if u['active'] else 'geblokkeerd'}", actor, target=args.username)
        print(f"{args.username}: {'actief' if u['active'] else 'geblokkeerd'}.")
    elif args.cmd == "list":
        if not users:
            print("Nog geen accounts. Maak er een aan met: wlk-user add <naam> --role beheerder")
        for name, u in sorted(users.items()):
            print(f"{name:20} {u.get('role'):15} {'actief' if u.get('active', True) else 'GEBLOKKEERD':11} "
                  f"{u.get('full_name') or ''}")
    elif args.cmd == "audit" and args.verify:
        n, problems = verify_audit()
        print("\n".join(problems) if problems else f"Logboek intact ({n} regels, keten sluit).")
        sys.exit(1 if problems else 0)
    elif args.cmd == "audit":
        path = auth_dir() / "audit.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        print("\n".join(lines[-args.tail:]) or "(logboek is leeg)")


if __name__ == "__main__":
    main()
