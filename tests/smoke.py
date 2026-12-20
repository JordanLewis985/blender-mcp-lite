"""Run in factory-startup background Blender only."""
import base64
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
    requests.extend([
        ("tools/call", {"name": "preview", "arguments": {"size": 256, "view": "front"}}),
        ("tools/call", {"name": "edit", "arguments": {"items": [
            {"name": "sphere", "location": [-3, 0, 0]}
        ]}}),
        ("tools/call", {"name": "preview", "arguments": {"size": 256, "view": "front"}}),
        ("tools/call", {"name": "preview", "arguments": {"name": "sphere"}}),
        ("tools/call", {"name": "preview", "arguments": {"size": 4096}}),
        ("tools/call", {"name": "preview", "arguments": {"name": "absent"}}),
    ])
    scene = bpy.context.scene
    original = (scene.camera, scene.render.filepath, scene.render.engine,
                len(bpy.data.scenes), len(bpy.data.cameras))
    lines = []
    for i, (method, params) in enumerate(requests):
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if i != 1:
            msg["id"] = i
        lines.append(json.dumps(msg) + "\n")
    try:
        with subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True) as proc:
            timer = threading.Timer(90, proc.kill)
            timer.start()
            try:
                proc.stdin.write("".join(lines))
                proc.stdin.close()
                replies = []
                reader = threading.Thread(target=lambda: replies.extend(json.loads(line) for line in proc.stdout))
                reader.start()
                import time
                while proc.poll() is None:
                    addon.tick()
                    time.sleep(0.005)
                reader.join()
            finally:
                timer.cancel()
    finally:
        addon.unregister()
    print([r for r in replies if r["result"].get("isError")])
    assert [r["id"] for r in replies] == [0, *range(2, len(requests))]
    assert replies[0]["result"]["protocolVersion"] == "2025-06-18"
    assert len(replies[1]["result"]["tools"]) == 3
    assert all(not r["result"].get("isError") for r in replies[:6])
    obj = json.loads(replies[5]["result"]["content"][0]["text"])
    assert obj["location"] == [1, 2, 3] and obj["rgb"] == [1, 0, 0]
    assert abs(obj["world_bounds"][0][2] - 2) < 0.001
    assert abs(obj["rotation"][0] - 90) < 0.001
    assert all(replies[i]["result"]["isError"] for i in (6, 7, 12, 13))
    assert original == (bpy.context.scene.camera, scene.render.filepath, scene.render.engine,
                        len(bpy.data.scenes), len(bpy.data.cameras))
    images = []
    for i, size in [(8, 256), (10, 256), (11, 512)]:
        block = replies[i]["result"]["content"][0]
        assert block["type"] == "image" and block["mimeType"] == "image/png"
        raw = base64.b64decode(block["data"], validate=True)
        assert raw.startswith(b"\x89PNG") and int.from_bytes(raw[16:20], "big") == size
        path = Path(tmp) / "check.png"
        path.write_bytes(raw)
        image = bpy.data.images.load(str(path))
        pixels = image.pixels[:]
        bpy.data.images.remove(image)
        images.append([i for i in range(0, len(pixels), 4) if pixels[i] > pixels[i+1] + 0.2])
        assert images[-1]
    assert images[0] != images[1]
    print("Smoke test passed")
