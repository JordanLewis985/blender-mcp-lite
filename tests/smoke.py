"""Run in factory-startup background Blender only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

import bpy

assert bpy.app.background and not bpy.data.filepath
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
exe = root / "target/release/blender-mcp-lite"
if os.name == "nt":
    exe = exe.with_suffix(".exe")

with tempfile.TemporaryDirectory() as tmp:
    os.environ["BLENDER_MCP_FILE"] = str(Path(tmp) / "session")
    import blender_mcp_lite as addon

    addon.register()
    requests = [
        ("initialize", {"protocolVersion": "2025-06-18"}),
        ("notifications/initialized", {}),
        ("tools/list", {}),
        ("tools/call", {"name": "scene"}),
        ("tools/call", {"name": "edit", "arguments": {"items": [
            {"name": shape, "shape": shape, "rgb": [1, 0, 0]} for shape in sorted(addon.SHAPES)
        ]}}),
        ("tools/call", {"name": "edit", "arguments": {"items": [
            {"name": "sphere", "location": [1, 2, 3], "rotation": [90, 0, 0]}
        ]}}),
        ("tools/call", {"name": "scene", "arguments": {"name": "sphere"}}),
        ("tools/call", {"name": "edit", "arguments": {"items": [
            {"name": "sphere", "shape": "cube"}
        ]}}),
        ("tools/call", {"name": "edit", "arguments": {"items": [
            {"name": "sphere", "location": [1]}
        ]}}),
    ]
    lines = []
    for i, (method, params) in enumerate(requests):
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if i != 1:
            msg["id"] = i
        lines.append(json.dumps(msg) + "\n")
    try:
        with subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True) as proc:
            timer = threading.Timer(20, proc.kill)
            timer.start()
            try:
                proc.stdin.write("".join(lines))
                proc.stdin.close()
                import time
                while proc.poll() is None:
                    addon.tick()
                    time.sleep(0.005)
                replies = [json.loads(line) for line in proc.stdout]
            finally:
                timer.cancel()
    finally:
        addon.unregister()
    print(replies)
    assert [r["id"] for r in replies] == [0, 2, 3, 4, 5, 6, 7, 8]
    assert replies[0]["result"]["protocolVersion"] == "2025-06-18"
    assert len(replies[1]["result"]["tools"]) == 2
    assert all(not r["result"].get("isError") for r in replies[:6])
    obj = json.loads(replies[5]["result"]["content"][0]["text"])
    assert obj["location"] == [1, 2, 3] and obj["rgb"] == [1, 0, 0]
    assert abs(obj["rotation"][0] - 90) < 0.001
    assert all(r["result"]["isError"] for r in replies[6:])
    print("Smoke test passed")
