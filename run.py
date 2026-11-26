#!/usr/bin/env python3
"""Start the Open Poker server:  python run.py [--host 127.0.0.1] [--port 5187]

With --ssl-certfile/--ssl-keyfile the server speaks HTTPS itself (no reverse proxy needed);
--http-redirect-port then sends plain-HTTP visitors to it.
"""
import argparse
import logging
import threading

import uvicorn

from openpoker import config
from openpoker.redirect import https_redirect_app
from openpoker.server import create_app

app = create_app()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=config.HOST)
    parser.add_argument("--port", type=int, default=config.PORT)
    parser.add_argument("--ssl-certfile", default=config.SSL_CERTFILE)
    parser.add_argument("--ssl-keyfile", default=config.SSL_KEYFILE)
    parser.add_argument("--http-redirect-port", type=int, default=config.HTTP_REDIRECT_PORT,
                        help="also listen here and redirect to https (needs --ssl-certfile)")
    args = parser.parse_args()
    if bool(args.ssl_certfile) != bool(args.ssl_keyfile):
        parser.error("--ssl-certfile and --ssl-keyfile go together")
    if args.http_redirect_port and not args.ssl_certfile:
        parser.error("--http-redirect-port needs --ssl-certfile")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # One process only: the tables live in memory.
    if args.http_redirect_port:
        # In a thread uvicorn installs no signal handlers, so Ctrl-C / systemd stop reach the main server.
        threading.Thread(target=uvicorn.run, daemon=True, kwargs=dict(
            app=https_redirect_app(args.port), host=args.host, port=args.http_redirect_port,
            lifespan="off", log_level="warning")).start()
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=True, log_level="info",
                ssl_certfile=args.ssl_certfile or None, ssl_keyfile=args.ssl_keyfile or None)
