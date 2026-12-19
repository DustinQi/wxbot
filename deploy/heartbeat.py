#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

TART = "/opt/homebrew/bin/tart"
VM_NAME = "wxbot-sonoma"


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


def check_guest(ip: str) -> tuple[bool, str, str]:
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
        return False, f"ssh failed: {exc}", ""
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
        return True, "", group
    error = payload.get("error")
    if not error:
        error = (proc.stderr or proc.stdout or "").strip()[-300:]
    return False, str(error or f"ssh exit {proc.returncode}"), group


def notify(message: str) -> None:
    try:
        subprocess.run(
            [
                "osascript",
                "-e",
                (
                    'display notification "'
                    + message.replace("\\", "\\\\").replace('"', '\\"')
                    + '" with title "wxbot heartbeat failed"'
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


def main() -> int:
    load_dotenv(ROOT / ".env")
    ip = guest_ip()
    if not ip:
        ok, error, group = False, f"VM {VM_NAME} not running / no IP", ""
    else:
        ok, error, group = check_guest(ip)
    status = {
        "ok": ok,
        "error": error,
        "group": group,
        "ip": ip,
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
        return 0
    log("ERROR", f"failed: {error} ip={ip}")
    notify(error or "heartbeat failed")
    return 1


if __name__ == "__main__":
    sys.exit(main())
