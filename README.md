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

## Two tools

- `scene` with `{}` returns up to 24 name/type pairs and a total. Use `{"offset":24}` for the next page or `{"name":"Beacon"}` for one object's local transform and active material diffuse color. Rotation reports Euler channels. Quaternion and axis-angle objects may have inactive Euler channels.
- `edit` takes 1–32 ordered items and returns only the affected names. Include a shape to create a uniquely named mesh. Omit shape to update an existing object. Supported shapes are cube, sphere, cylinder, cone, plane and torus. Rotation sets XYZ Euler angles in degrees. RGB replaces the active material on a single-user mesh with a new simple material.

```json
{"items":[
  {"name":"Base","shape":"cylinder","scale":[1,1,0.2]},
  {"name":"Beacon","shape":"sphere","location":[0,0,2],"scale":[0.3,0.3,0.3],"rgb":[1,0,0]}
]}
```

Edits affect the live scene and can change selection. Save a copy first. A failed batch stops at the first error without rollback. Inspect the scene before retrying a timeout. The server exposes no arbitrary Python, delete, save, or render operations.

For small context windows, batch related edits and inspect only the objects you need. An optional vault note can store stable names, dimensions and design choices. Check live state with `scene` before making changes.

## Local connection

Enabling the add-on opens a loopback socket on a random port and writes the port and a fresh session key to `~/.blender-mcp-lite`. Keep this file private. Processes able to read it can use the tools. Disable the add-on to stop listening. The last enabled instance wins. Set `BLENDER_MCP_FILE` to the same private absolute path in both processes to isolate multiple sessions.

## Test

After building, run the following with Blender on PATH from the repository root.

```sh
blender --background --factory-startup --python-exit-code 1 --python tests/smoke.py
```

The test uses a temporary connection file and a factory scene. It drives the actual executable over stdio, checks discovery and scene reads, creates all six shapes, changes transforms and checks invalid edits.

## License

[MIT](LICENSE) © 2026 Jordan Lewis
