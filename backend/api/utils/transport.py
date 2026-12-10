"""Derive the browser-facing scheme from the immediate trusted peer."""


def effective_http_scheme(scope):
    from api.utils.security import _is_trusted_proxy

    scheme = {"ws": "http", "wss": "https"}.get(scope.get("scheme"), scope.get("scheme", "http"))
    if scheme == "https":
        return scheme

    peer = (scope.get("client") or (None,))[0]
    if _is_trusted_proxy(peer):
        value = dict(scope.get("headers", ())).get(b"x-forwarded-proto", b"").strip().lower()
        # The shipped nginx emits one authoritative value. A chain does not
        # describe which hop was allowed to set the browser-facing scheme.
        if value in (b"http", b"https"):
            return value.decode("ascii")
    return scheme
