import argparse
import sys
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

    reset = commands.add_parser("reset-owner-token", help="Issue a new Owner Token")
    reset.add_argument("--data-dir", type=Path)
    reset.add_argument("--config", type=Path)
    return parser


def _print_owner_token(token: str, headline: str) -> None:
    print(f"{headline}\nOwner Token: {token}\nStore it now; it cannot be shown again.", flush=True)


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cli = {key: getattr(args, key, None) for key in ("data_dir", "config", "host", "port", "public_url")}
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

    uvicorn.run(create_app(settings, engine), host=settings.host, port=settings.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
