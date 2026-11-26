"""Tiny ASGI app for the plain-HTTP port when the server itself terminates TLS."""


def https_redirect_app(https_port: int = 443):
    suffix = "" if https_port == 443 else f":{https_port}"

    async def app(scope, receive, send):
        if scope["type"] == "websocket":
            # A page loaded before the switch to HTTPS is still trying ws://; it has to reload.
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            return
        headers = dict(scope["headers"])
        host = headers.get(b"host", b"").decode("latin-1").rsplit(":", 1)[0] if b"host" in headers else ""
        if not host or any(c in host for c in "/\\@ \r\n"):
            await send({"type": "http.response.start", "status": 400, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        target = f"https://{host}{suffix}{scope.get('raw_path', scope['path'].encode()).decode('latin-1')}"
        if scope.get("query_string"):
            target += "?" + scope["query_string"].decode("latin-1")
        await send({"type": "http.response.start", "status": 308,
                    "headers": [(b"location", target.encode("latin-1")), (b"content-length", b"0")]})
        await send({"type": "http.response.body", "body": b""})

    return app
