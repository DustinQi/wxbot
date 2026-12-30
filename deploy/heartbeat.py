#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

TART = "/opt/homebrew/bin/tart"
VM_NAME = "wxbot-sonoma"
AUTH_REMINDER_PATH = ROOT / "runtime" / "auth_reminder_last"
AUTH_REMINDER_INTERVAL_S = 3600
AUTH_REMINDER_MESSAGE = (
    "wxbot 需要 System Events 自动化授权：请在 guest 的系统设置 → "
    "隐私与安全性 → 自动化，给 Python 打开 System Events"
)


def log(level: str, message: str) -> None:
    line = f"{datetime.now().isoformat(timespec='seconds')} {level} {message}"
    print(line)
    path = ROOT / "logs" / "heartbeat.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def guest_ip() -> str | None:
    try:
        out = subprocess.check_output(
            [TART, "ip", VM_NAME], timeout=5, text=True
        )
        return out.strip().splitlines()[0].strip() or None
    except Exception:
        return None


def check_guest(ip: str) -> tuple[bool, str, str, dict]:
    key = os.environ.get(
        "HEARTBEAT_SSH_KEY",
        str(Path.home() / ".ssh" / "wxbot_vm_ed25519"),
    )
    remote = (
        "/Volumes/work/repo/wxbot/venv/bin/python "
        "/Volumes/work/repo/wxbot/tools/guest_health.py"
    )
    cmd = [
        "ssh",
        "-i",
        key,
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        "-o",
        "ConnectTimeout=8",
        f"admin@{ip}",
        remote,
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception as exc:
        return False, f"ssh failed: {exc}", "", {}
    lines = [
        line.strip()
        for line in proc.stdout.splitlines()
        if line.strip().startswith("{")
    ]
    payload: dict = {}
    if lines:
        try:
            payload = json.loads(lines[-1])
        except json.JSONDecodeError:
            payload = {}
    group = str(payload.get("group", ""))
    if proc.returncode == 0 and payload.get("ok") is True:
        return True, "", group, payload
    error = payload.get("error")
    if not error:
        error = (proc.stderr or proc.stdout or "").strip()[-300:]
    return False, str(error or f"ssh exit {proc.returncode}"), group, payload


def notify(message: str, *, title: str = "wxbot heartbeat failed") -> None:
    try:
        subprocess.run(
            [
                "osascript",
                "-e",
                (
                    'display notification "'
                    + message.replace("\\", "\\\\").replace('"', '\\"')
                    + '" with title "'
                    + title.replace("\\", "\\\\").replace('"', '\\"')
                    + '"'
                ),
            ],
            capture_output=True,
            timeout=5,
        )
    except Exception:
        pass
    webhook = os.environ.get("HEARTBEAT_WEBHOOK_URL", "").strip()
    if not webhook:
        return
    try:
        body = json.dumps(
            {
                "event": "wxbot_heartbeat_failed",
                "message": message,
                "time": datetime.now().isoformat(timespec="seconds"),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            webhook,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=5).close()
    except Exception as exc:
        log("WARN", f"webhook notification failed: {exc}")


def auth_reminder_due() -> bool:
    """Only remind at most once an hour while authorization is missing."""
    now = time.time()
    try:
        last = float(AUTH_REMINDER_PATH.read_text(encoding="utf-8"))
    except Exception:
        last = 0.0
    if now - last < AUTH_REMINDER_INTERVAL_S:
        return False
    try:
        AUTH_REMINDER_PATH.parent.mkdir(parents=True, exist_ok=True)
        AUTH_REMINDER_PATH.write_text(str(now), encoding="utf-8")
    except Exception:
        pass
    return True


def main() -> int:
    load_dotenv(ROOT / ".env")
    ip = guest_ip()
    payload: dict = {}
    if not ip:
        ok, error, group = (
            False,
            f"VM {VM_NAME} not running / no IP",
            "",
        )
    else:
        ok, error, group, payload = check_guest(ip)
    auth = payload.get("system_events_authorized")
    status = {
        "ok": ok,
        "error": error,
        "group": group,
        "ip": ip,
        "system_events_authorized": auth,
        "ts": datetime.now().isoformat(timespec="seconds"),
    }
    path = ROOT / "runtime" / "heartbeat.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(status, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if ok:
        log("INFO", f"ok group={group} ip={ip}")
        if auth is False:
            log(
                "WARN",
                "System Events automation authorization missing "
                f"ip={ip}",
            )
            if auth_reminder_due():
                notify(
                    AUTH_REMINDER_MESSAGE,
                    title="wxbot 授权提醒",
                )
        elif auth is True:
            try:
                AUTH_REMINDER_PATH.unlink(missing_ok=True)
            except Exception:
                pass
        return 0
    log("ERROR", f"failed: {error} ip={ip}")
    notify(error or "heartbeat failed")
    return 1


if __name__ == "__main__":
    sys.exit(main())
