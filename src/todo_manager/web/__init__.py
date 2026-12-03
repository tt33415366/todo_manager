from fastapi import FastAPI
from starlette.staticfiles import StaticFiles

from .render import WEB_DIR


def install_web(app: FastAPI) -> None:
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
