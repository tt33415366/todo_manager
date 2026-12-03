from fastapi import FastAPI
from sqlalchemy.orm import Session

from todo_manager.cli import _print_owner_token, main, prepare
from todo_manager.config import load_settings
from todo_manager.domain.tokens import verify_owner_token


def test_prepare_returns_the_owner_token_only_once(tmp_path):
    settings = load_settings(cli={"data_dir": tmp_path}, env={})

    engine, first = prepare(settings)
    _engine, second = prepare(settings)

    assert first is not None and second is None
    with Session(engine) as session:
        assert verify_owner_token(session, first)
    engine.dispose()
    _engine.dispose()


def test_reset_owner_token_prints_a_working_new_token(tmp_path, capsys):
    prepare_settings = load_settings(cli={"data_dir": tmp_path}, env={})
    engine, old = prepare(prepare_settings)

    assert main(["reset-owner-token", "--data-dir", str(tmp_path)]) == 0

    printed = capsys.readouterr().out
    new = printed.split("Owner Token:")[1].split()[0]
    with Session(engine) as session:
        assert verify_owner_token(session, new)
        assert not verify_owner_token(session, old)
    engine.dispose()


def test_serve_prints_the_owner_token_and_starts_uvicorn(tmp_path, monkeypatch, capsys):
    started = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: started.update(app=app, **kwargs))

    code = main(["serve", "--data-dir", str(tmp_path), "--host", "0.0.0.0", "--port", "9123"])

    assert code == 0
    assert isinstance(started["app"], FastAPI)
    assert (started["host"], started["port"]) == ("0.0.0.0", 9123)
    assert "Owner Token:" in capsys.readouterr().out
    started["app"].state.session_factory.kw["bind"].dispose()


def test_owner_token_print_is_flushed(monkeypatch):
    calls = []
    monkeypatch.setattr("builtins.print", lambda *args, **kwargs: calls.append(kwargs))

    _print_owner_token("tok", "headline")

    assert calls == [{"flush": True}]


def test_invalid_config_is_reported_without_a_traceback(tmp_path, capsys):
    (tmp_path / "config.toml").write_text("port = 0\n", encoding="utf-8")

    assert main(["serve", "--data-dir", str(tmp_path)]) == 2
    assert "port" in capsys.readouterr().err
