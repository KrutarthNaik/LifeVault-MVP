from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import plistlib
import subprocess
import sys
from urllib.parse import urlparse
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx

from .runner import DesktopBackupRunner, host_platform

SERVICE = "LifeVault Desktop Backup Agent"


def config_dir() -> Path:
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    elif sys.platform == "darwin":
        root = Path.home() / "Library/Application Support"
    else:
        raise RuntimeError("LifeVault desktop agent installer supports Windows and macOS")
    return root / "LifeVault"


def _keyring():
    try:
        import keyring
        return keyring
    except ImportError as exc:
        raise RuntimeError("Install backend requirements to enable secure OS credential storage") from exc


def install(args) -> None:
    current = host_platform()
    if current != args.platform:
        raise RuntimeError(f"Agent was enrolled for {args.platform}, but this computer is {current}")
    parsed = urlparse(args.api_url)
    if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Desktop agent credentials require HTTPS except for a local development server")
    root = config_dir()
    root.mkdir(parents=True, exist_ok=True)
    config = {"api_url": args.api_url.rstrip("/"), "agent_id": args.agent_id, "platform": current,
              "backend_dir": str(Path(__file__).resolve().parents[2]), "python": sys.executable}
    temp = root / "desktop-agent.json.tmp"
    temp.write_text(json.dumps(config, indent=2), encoding="utf-8")
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    temp.replace(root / "desktop-agent.json")
    credential = args.agent_token or getpass.getpass("Paste the one-time LifeVault desktop agent token: ")
    if len(credential) < 40:
        raise RuntimeError("Desktop agent token is invalid")
    _keyring().set_password(SERVICE, str(args.agent_id), credential)
    _register_os_job(root, config)
    print(f"LifeVault desktop agent installed for {current}. Logs: {root / 'desktop-agent.log'}")


def _register_os_job(root: Path, config: dict) -> None:
    backend = config["backend_dir"]
    python = config["python"]
    if sys.platform == "win32":
        launcher = root / "run-agent.cmd"
        launcher.write_text(f'@echo off\r\ncd /d "{backend}"\r\n"{python}" -m app.desktop_agent run-due\r\n', encoding="utf-8")
        subprocess.run(["schtasks.exe", "/Create", "/SC", "MINUTE", "/MO", "5", "/TN", "LifeVault Desktop Backup Agent", "/TR", f'"{launcher}"', "/F"], check=True, capture_output=True, text=True)
    elif sys.platform == "darwin":
        agents = Path.home() / "Library/LaunchAgents"
        agents.mkdir(parents=True, exist_ok=True)
        plist_path = agents / "com.lifevault.desktop-agent.plist"
        content = {"Label": "com.lifevault.desktop-agent", "ProgramArguments": [python, "-m", "app.desktop_agent", "run-due"],
                   "WorkingDirectory": backend, "StartInterval": 300, "RunAtLoad": True,
                   "StandardOutPath": str(root / "desktop-agent.log"), "StandardErrorPath": str(root / "desktop-agent.log")}
        plist_path.write_bytes(plistlib.dumps(content))
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist_path)], check=True, capture_output=True, text=True)
    else:
        raise RuntimeError("LifeVault desktop agent installer supports Windows and macOS")


def _logger(root: Path) -> logging.Logger:
    root.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("lifevault.desktop_agent")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        logger.addHandler(RotatingFileHandler(root / "desktop-agent.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8"))
    return logger


def run_due() -> None:
    root = config_dir()
    config = json.loads((root / "desktop-agent.json").read_text(encoding="utf-8"))
    token = _keyring().get_password(SERVICE, str(config["agent_id"]))
    if not token:
        raise RuntimeError("Desktop agent credential is missing; run the install command again")
    logger = _logger(root)
    try:
        with httpx.Client(timeout=httpx.Timeout(120.0, connect=20.0)) as client:
            runner = DesktopBackupRunner(config["api_url"], token, client=client, logger=logger)
            results = runner.run_due()
        for result in results:
            logger.info("Scheduled backup result: %s", result)
    except Exception:
        logger.exception("Desktop agent run failed")
        raise


def uninstall() -> None:
    root = config_dir()
    config_path = root / "desktop-agent.json"
    if not config_path.exists():
        print("LifeVault desktop agent is not configured")
        return
    config = json.loads(config_path.read_text(encoding="utf-8"))
    token = _keyring().get_password(SERVICE, str(config["agent_id"]))
    if sys.platform == "win32":
        subprocess.run(["schtasks.exe", "/Delete", "/TN", "LifeVault Desktop Backup Agent", "/F"], check=False, capture_output=True)
    elif sys.platform == "darwin":
        plist_path = Path.home() / "Library/LaunchAgents/com.lifevault.desktop-agent.plist"
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(plist_path)], check=False, capture_output=True)
        plist_path.unlink(missing_ok=True)
    if token:
        try:
            response = httpx.post(f"{config['api_url']}/launch/desktop-agent/revoke", headers={"X-LifeVault-Agent": token}, timeout=20)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError("OS runner was removed, but remote agent revocation failed; retain this credential and retry uninstall") from exc
    _keyring().delete_password(SERVICE, str(config["agent_id"]))
    config_path.unlink(missing_ok=True)
    print("LifeVault desktop agent removed")


def main() -> None:
    parser = argparse.ArgumentParser(prog="lifevault-desktop-agent")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("install", help="Install and register the OS scheduled runner")
    setup.add_argument("--agent-id", type=int, required=True)
    setup.add_argument("--platform", choices=("windows", "macos"), required=True)
    setup.add_argument("--api-url", required=True, help="LifeVault API base URL, ending in /api/v1")
    setup.add_argument("--agent-token", help="One-time credential (if omitted, securely prompted)")
    commands.add_parser("run-due", help="Run due jobs (normally invoked by Task Scheduler or launchd)")
    commands.add_parser("uninstall", help="Remove the OS runner and revoke this desktop agent")
    args = parser.parse_args()
    if args.command == "install":
        install(args)
    elif args.command == "run-due":
        run_due()
    else:
        uninstall()


if __name__ == "__main__":
    main()
