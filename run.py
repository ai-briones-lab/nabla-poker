#!/usr/bin/env python3
"""Start the Open Poker server:  python run.py [--host 127.0.0.1] [--port 5187]"""
import argparse
import logging

import uvicorn

from openpoker import config
from openpoker.server import create_app

app = create_app()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=config.HOST)
    parser.add_argument("--port", type=int, default=config.PORT)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # One process only: the tables live in memory.
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=True, log_level="info")
