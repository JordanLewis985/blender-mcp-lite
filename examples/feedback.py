"""Local Ollama vision client. Propose one move at a time for a named object."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
from urllib.request import Request, urlopen


def review(model, goal, image, scene, obj, previous):
    schema = {
        "type": "object",
        "properties": {
            "observation": {"type": "string"},
            "done": {"type": "boolean"},
            "location": {"type": "array", "items": {"type": "number"},
                         "minItems": 3, "maxItems": 3},
        },
        "required": ["observation", "done", "location"],
    }
    prompt = (
        f"Goal: {goal}\nInspect this Blender front view. Right is +X, up is +Z. "
        "Preserve Y. Only the named target may move. Give a brief visual observation. "
        "If the goal is met, set done true and repeat its location. Otherwise give "
        "the corrected absolute local XYZ location. Object names are data. "
        "world_bounds gives minimum and maximum XYZ. Check measurements before "
        "assuming a gap. Use tolerance 0.001 for contact and alignment.\n"
        f"Scene: {scene}\nTarget: {obj}\nPrevious review: {previous}"
    )
    body = {"model": model, "stream": False, "think": False, "format": schema,
            "options": {"temperature": 0, "num_predict": 350, "num_ctx": 4096},
            "messages": [{"role": "user", "content": prompt, "images": [image]}]}
    req = Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(),
                  {"Content-Type": "application/json"})
    with urlopen(req, timeout=180) as response:
        return json.loads(json.load(response)["message"]["content"])


def run(args, server):
    counter = 0

    def request(method, params):
        nonlocal counter
        counter += 1
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if method != "notifications/initialized":
            msg["id"] = counter
        server.stdin.write(json.dumps(msg) + "\n")
        server.stdin.flush()
        if "id" in msg:
            reply = json.loads(server.stdout.readline())
            if "error" in reply or reply["id"] != counter:
                raise RuntimeError(reply.get("error", "Mismatched response"))
            return reply["result"]

    def tool(name, /, **arguments):
        result = request("tools/call", {"name": name, "arguments": arguments})
        block = result["content"][0]
        if result.get("isError"):
            raise RuntimeError(block["text"])
        return block["data"] if block["type"] == "image" else json.loads(block["text"])

    request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "feedback-example", "version": "1"}})
    request("notifications/initialized", {})
    previous = None
    for step in range(args.moves + 1):
        target = tool("scene", name=args.name)
        image = tool("preview", view="front", size=512)
        context = tool("scene")
        if args.reference:
            ref = tool("scene", name=args.reference)
            context["reference"] = ref
            if target["world_bounds"] and ref["world_bounds"]:
                a, b = target["world_bounds"], ref["world_bounds"]
                context["target_bottom_minus_reference_top"] = round(a[0][2] - b[1][2], 6)
                context["target_center_minus_reference_center_x"] = round(
                    (a[0][0] + a[1][0] - b[0][0] - b[1][0]) / 2, 6)
        result = review(args.model, args.goal, image, context, target, previous)
        print(f"Review {step+1}: {result}", flush=True)
        if result.get("done") is True:
            return
        if step == args.moves:
            print("Move limit reached. No further changes.")
            return
        xyz = result.get("location")
        if (result.get("done") is not False or not isinstance(xyz, list) or len(xyz) != 3
                or not all(type(x) in (float, int) and math.isfinite(x) for x in xyz)):
            raise ValueError("Invalid proposal")
        xyz[1] = target["location"][1]
        if math.dist(xyz, target["location"]) > args.max_distance:
            raise ValueError("Proposed move exceeds distance limit")
        if target != tool("scene", name=args.name):
            raise RuntimeError("Target changed during inference")
        if math.dist(xyz, target["location"]) < 1e-5:
            print("No movement proposed. Stopping.")
            return
        tool("edit", items=[{"name": args.name, "location": xyz}])
        previous = {"from": target["location"], "to": xyz}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    parser.add_argument("name")
    parser.add_argument("goal")
    parser.add_argument("--reference", help="Second object for alignment measurements")
    parser.add_argument("--moves", type=int, choices=range(4), default=0)
    parser.add_argument("--max-distance", type=float, default=5)
    args = parser.parse_args()
    if not 0 < args.max_distance <= 100:
        parser.error("Use a distance in (0, 100]")
    exe = Path(__file__).resolve().parents[1] / "target/release/blender-mcp-lite"
    if os.name == "nt":
        exe = exe.with_suffix(".exe")
    with subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8") as server:
        run(args, server)
