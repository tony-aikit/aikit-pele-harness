#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""A tiny stdio MCP server fixture for the offline test suite (no network)."""
import argparse
import json
import os
import sys
import time

TOOLS = [
    {
        "name": "lookup",
        "description": "Echo the lookup query.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "add",
        "description": "Add two numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
    },
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="normal")
    ap.add_argument("--pidfile")
    args = ap.parse_args()
    if args.pidfile:
        with open(args.pidfile, "w") as fh:
            fh.write(str(os.getpid()))

    def send(message):
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        method = message.get("method")
        mid = message.get("id")
        if method == "initialize":
            if args.mode == "crash-on-init":
                print("boom on initialize", file=sys.stderr, flush=True)
                return 1
            if args.mode == "hang-on-init":
                time.sleep(30)
                continue
            params = message.get("params") or {}
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": params.get("protocolVersion") or "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fixture", "version": "1.0"},
            }})
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            if args.mode == "hang-on-call":
                time.sleep(30)
                continue
            if args.mode == "crash-on-call":
                print("boom on call", file=sys.stderr, flush=True)
                return 1
            params = message.get("params") or {}
            name = params.get("name")
            arguments = params.get("arguments") or {}
            if name == "add":
                text = str(arguments.get("a", 0) + arguments.get("b", 0))
            else:
                text = json.dumps(arguments, sort_keys=True)
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": text}],
            }})
        elif mid is not None:
            send({"jsonrpc": "2.0", "id": mid, "error": {
                "code": -32601, "message": "method not found",
            }})
    return 0


if __name__ == "__main__":
    sys.exit(main())
