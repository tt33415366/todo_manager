import argparse
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from .config import ConfigError, Settings, load_settings
from .domain.db import init_db, make_engine, sqlite_url
from .domain.tokens import ensure_owner_token, reset_owner_token
from .server.app import create_app


def prepare(settings: Settings) -> tuple[Engine, str | None]:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(sqlite_url(settings.data_dir))
    init_db(engine)
    with Session(engine) as session:
        owner_token = ensure_owner_token(session)
        session.commit()
    return engine, owner_token


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="todo-manager")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="Run the web UI and MCP server")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    serve.add_argument("--data-dir", type=Path)
    serve.add_argument("--config", type=Path)
    serve.add_argument("--public-url")
    serve.add_argument(
        "--local-no-login", action="store_true", default=None,
        help="Let requests from this machine use the web UI without signing in",
    )
    serve.add_argument("--no-browser", action="store_true", help="Do not open the web UI in a browser")

    reset = commands.add_parser("reset-owner-token", help="Issue a new Owner Token")
    reset.add_argument("--data-dir", type=Path)
    reset.add_argument("--config", type=Path)
    return parser


def _print_owner_token(token: str, headline: str) -> None:
    print(f"{headline}\nOwner Token: {token}\nStore it now; it cannot be shown again.", flush=True)


def browser_url(host: str, port: int) -> str:
    """Address a local browser can open. A wildcard listen address is not one."""
    if host in {"0.0.0.0", "::", ""}:
        host = "127.0.0.1"
    elif ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}"


def _wait_until_listening(host: str, port: int, timeout: float = 15) -> bool:
    connect_host = "127.0.0.1" if host in {"0.0.0.0", "::", ""} else host
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((connect_host, port), timeout=0.2):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def _open_ui(host: str, port: int) -> None:
    if _wait_until_listening(host, port):
        webbrowser.open(browser_url(host, port))


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cli = {key: getattr(args, key, None) for key in ("data_dir", "config", "host", "port", "public_url", "local_no_login")}
    try:
        settings = load_settings(cli=cli)
    except ConfigError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    engine, first_token = prepare(settings)

    if args.command == "reset-owner-token":
        with Session(engine) as session:
            token = reset_owner_token(session)
            session.commit()
        _print_owner_token(token, "A new Owner Token was issued.")
        engine.dispose()
        return 0

    if first_token:
        _print_owner_token(first_token, "First start: an Owner Token was generated.")

    import uvicorn  # imported here so tests can patch uvicorn.run

    if not args.no_browser:
        threading.Thread(target=_open_ui, args=(settings.host, settings.port), daemon=True).start()
    uvicorn.run(create_app(settings, engine), host=settings.host, port=settings.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
