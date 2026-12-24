#!/usr/bin/env python3
"""Run the allowlist CONNECT proxy in the foreground, for a container stack's proxy service.

usage: proxy.py [--port 3128] [--log FILE] [--allow host,host]
"""
import argparse
import signal
import sys

import sandbox


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=3128)
    ap.add_argument("--log")
    ap.add_argument("--allow", default=",".join(sandbox.ALLOWED_HOSTS))
    args = ap.parse_args()
    srv = sandbox.Proxy(allowed=args.allow.split(","), log_path=args.log, host="0.0.0.0", port=args.port)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print(f"proxy listening on :{args.port}, allowing {args.allow}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
