#!/usr/bin/env python3
"""Throwaway spike helper: summarize a `claude -p --output-format stream-json --verbose` log.

Usage: python3 docs/spike/summarize_stream.py LOG.jsonl
Prints the init line (session id, tools, permission mode), each tool call and
tool result (subagent calls marked with `sub`), system task events, and every
`result` event. A session that ran background subagents or got cross-session
messages emits more than one `result`; the last one is the final state.
"""
import json
import sys


def main(path):
    for line in open(path):
        d = json.loads(line)
        t, st = d.get("type"), d.get("subtype")
        if t == "system" and st == "init":
            print("INIT sid=%s mode=%s model=%s tools=%s" % (
                d["session_id"], d.get("permissionMode"), d.get("model"), d.get("tools")))
        elif t == "system" and st in ("task_started", "task_notification", "permission_denied"):
            print("SYS", st, d.get("description") or "", d.get("status") or "")
        elif t in ("assistant", "user") and isinstance(d["message"].get("content"), list):
            who = "sub" if d.get("parent_tool_use_id") else "lead"
            for c in d["message"]["content"]:
                if c.get("type") == "tool_use":
                    print(who, "CALL", c["name"], json.dumps(c["input"])[:160])
                elif c.get("type") == "tool_result":
                    print(who, "RESULT", str(c.get("content"))[:160].replace("\n", " | "))
        elif t == "result":
            print("RESULT subtype=%s reason=%s turns=%s cost=%.4f denials=%d" % (
                st, d.get("terminal_reason"), d.get("num_turns"),
                d.get("total_cost_usd") or 0, len(d.get("permission_denials") or [])))


if __name__ == "__main__":
    main(sys.argv[1])
