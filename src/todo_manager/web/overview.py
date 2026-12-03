from fastapi import Request

from .render import render
from .router import protected


@protected.get("/")
def overview_page(request: Request):
    return render(request, "overview.html", nav=True, active="overview")
