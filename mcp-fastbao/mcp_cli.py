#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地 MCP stdio 调用器：python mcp_cli.py <tool> [json_args]"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "server.py")


def call(tool, args):
    p = subprocess.Popen([sys.executable, SERVER], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", bufsize=1)
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                    "clientInfo": {"name": "mcp-cli", "version": "1.0"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": tool, "arguments": args}},
    ]
    out, err = p.communicate("\n".join(json.dumps(x, ensure_ascii=False) for x in reqs) + "\n", timeout=60)
    results = {}
    for line in out.splitlines():
        try:
            m = json.loads(line)
        except Exception:
            continue
        if m.get("id") == 2:
            results["call"] = m
    if "call" not in results:
        raise RuntimeError("MCP 未返回调用结果: %s / %s" % (out[:500], err[:500]))
    content = results["call"].get("result", {}).get("content", [])
    text = content[0].get("text", "") if content else ""
    try:
        return json.loads(text)
    except Exception:
        return {"raw": text, "isError": results["call"].get("result", {}).get("isError")}


def main():
    if len(sys.argv) < 2:
        print("用法: python mcp_cli.py <tool> [json_args]")
        sys.exit(1)
    tool = sys.argv[1]
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    print(json.dumps(call(tool, args), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
