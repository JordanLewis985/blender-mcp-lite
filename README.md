# blender-mcp-lite

A small stdio MCP server for controlling a running Blender session. Any MCP host that supports local stdio tools can use it. The model needs tool calling. No model service, vault, or cloud account is required at runtime.

Rust handles JSON-RPC using one direct dependency, `serde_json`. A single Python add-on uses Blender's bundled Python and runs scene operations on the main thread.

## Connect

1. Build with stable Rust using `cargo build --release --locked`. The executable is in `target/release`.
2. In Blender, open Preferences → Add-ons → menu → Install from Disk. Pick `blender_mcp_lite.py` and enable **Blender MCP Lite**. Keep Blender in Object Mode for edits.
3. In your MCP host, add a stdio server with the absolute executable path. For clients using `mcpServers`, adapt this example.

```json
{
  "mcpServers": {
    "blender": {
      "command": "C:/path/to/blender-mcp-lite/target/release/blender-mcp-lite.exe"
    }
  }
}
```

On macOS and Linux omit `.exe`. Restart the host and ask it to list the scene, then create a small red sphere named Beacon at (0, 0, 2). Use Material Preview to see its color.

## Three tools

- `scene` with `{}` returns up to 24 name/type pairs and a total. Use `{"offset":24}` for the next page or `{"name":"Beacon"}` for one object's local transform, world bounds (minimum and maximum XYZ) and active material diffuse color. Rotation reports Euler channels. Quaternion and axis-angle objects may have inactive Euler channels.
- `preview` returns an MCP PNG image block. The default is a 512 px square isometric view. Try `{"view":"front","size":256}` or `{"name":"Beacon","view":"top","size":768}`. Views are `iso`, `front`, `right` and `top`. Use a host that forwards image blocks to a vision model.
- `edit` takes 1–32 ordered items and returns only the affected names. Include a shape to create a uniquely named mesh. Omit shape to update an existing object. Supported shapes are cube, sphere, cylinder, cone, plane and torus. Rotation sets XYZ Euler angles in degrees. RGB replaces the active material on a single-user mesh with a new simple material.

```json
{"items":[
  {"name":"Base","shape":"cylinder","scale":[1,1,0.2]},
  {"name":"Beacon","shape":"sphere","location":[0,0,2],"scale":[0.3,0.3,0.3],"rgb":[1,0,0]}
]}
```

Edits affect the live scene and can change selection. Save a copy first. A failed batch stops at the first error without rollback. Inspect the scene before retrying a timeout. The server exposes no arbitrary Python, delete, or file save tools.

For small context windows, batch related edits and inspect only the objects you need. An optional vault note can store stable names, dimensions and design choices. Check live state with `scene` before making changes.

## Local visual feedback with Ollama

The optional [example client](examples/feedback.py) starts the Rust server, requests a front preview, and sends the PNG and measurements to a local Ollama vision model. It uses Python 3.10+ with no pip packages. Run it from the repository root with the add-on enabled. Replace MODEL with an installed vision model that supports structured JSON output.

For a reproducible task, use a new scene with a cube named Base at the origin scaled to [2, 0.6, 0.25] and a sphere named Ball at [1.4, 0, 2] scaled to [0.6, 0.6, 0.6]. Use unparented objects without constraints. Run a review first.

```sh
python examples/feedback.py MODEL Ball "Center Ball on Base so it touches the top. Check the measured offsets." --reference Base
```

The default only prints a proposal. Append `--moves 2` to allow two corrections, each followed by a fresh review. The client can move only the named target in local X and Z. It stops on model approval, negligible movement, or the move limit (up to three). The default distance limit is five Blender units per move. Set it with `--max-distance`. Inspect the result yourself. Bounding boxes can overestimate contact on irregular or rotated shapes.

Previews auto-fit visible, render-enabled geometry using Blender Workbench in a temporary scene. They show shapes and basic colors. Lighting, shader nodes, instances and simulations can differ from a final render. Preview generation runs synchronously and replaces Blender's Render Result. It leaves the original scene camera and output settings in place. The example sends the visible preview and object metadata to localhost only.

## Local connection

Enabling the add-on opens a loopback socket on a random port and writes the port and a fresh session key to `~/.blender-mcp-lite`. Keep this file private. Processes able to read it can use the tools. Disable the add-on to stop listening. The last enabled instance wins. Set `BLENDER_MCP_FILE` to the same private absolute path in both processes to isolate multiple sessions.

## Test

After building, run the following with Blender on PATH from the repository root.

```sh
blender --background --factory-startup --python-exit-code 1 --python tests/smoke.py
```

The test uses a temporary connection file and a factory scene. It drives the actual executable over stdio, checks discovery and scene reads, creates all six shapes, changes transforms, decodes previews before and after a move and checks invalid requests. It runs without Ollama.

## License

[MIT](LICENSE) © 2026 Jordan Lewis
