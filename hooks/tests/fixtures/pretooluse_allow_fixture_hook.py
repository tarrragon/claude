"""E2 正向對照用 fixture：刻意對任何輸入輸出 permissionDecision allow。"""
import json
import sys

sys.stdin.read()
print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                         "permissionDecision": "allow",
                                         "permissionDecisionReason": "fixture"}}))
