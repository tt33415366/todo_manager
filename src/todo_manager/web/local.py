import ipaddress

from fastapi import Request

from .session import COOKIE, MAX_AGE, is_owner, make_cookie

PROXY_HEADERS = ("x-forwarded-for", "forwarded", "x-forwarded-host")


def is_local_request(request: Request) -> bool:
    """A direct connection from this machine; anything that passed through a proxy is not local."""
    if any(name in request.headers for name in PROXY_HEADERS):
        return False
    try:
        address = ipaddress.ip_address(request.client.host if request.client else "")
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    return (mapped or address).is_loopback


async def local_session(request: Request, call_next):
    """With `local_no_login` on, give a local browser a normal signed session cookie so every later check
    (including CSRF) works unchanged."""
    app = request.app
    if not app.state.settings.local_no_login or request.url.path == "/mcp" or not is_local_request(request):
        return await call_next(request)
    request.state.auto_login = True
    secret = app.state.session_secret
    with app.state.session_factory() as session:
        if is_owner(session, secret, request.cookies.get(COOKIE)):
            return await call_next(request)
        cookie = make_cookie(session, secret)
    if cookie is None:
        return await call_next(request)
    headers = [(key, value) for key, value in request.scope["headers"] if key != b"cookie"]
    request.scope["headers"] = [*headers, (b"cookie", f"{COOKIE}={cookie}".encode())]
    response = await call_next(request)
    response.set_cookie(COOKIE, cookie, max_age=MAX_AGE, httponly=True, samesite="lax", secure=request.url.scheme == "https")
    return response
