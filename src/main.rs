use serde_json::{json, Value};
use std::{
    env, fs,
    io::{self, BufRead, BufReader, Read, Write},
    net::TcpStream,
    path::PathBuf,
    time::Duration,
};

fn tools() -> Value {
    let vec3 = json!({"type":"array","items":{"type":"number"},"minItems":3,"maxItems":3});
    let item = json!({
        "type":"object", "additionalProperties":false, "required":["name"],
        "properties":{
            "name":{"type":"string"},
            "shape":{"type":"string","enum":["cube","sphere","plane","cylinder","cone","torus"]},
            "location":vec3, "rotation":vec3, "scale":vec3, "rgb":vec3
        }
    });
    json!([
        {
            "name":"preview",
            "description":"Inspect visible geometry as a PNG. Optionally isolate one object by name. Compare after edits.",
            "inputSchema":{
                "type":"object","additionalProperties":false,
                "properties":{
                    "name":{"type":"string"},
                    "view":{"type":"string","enum":["iso","front","right","top"]},
                    "size":{"type":"integer","enum":[256,512,768]}
                }
            }
        },
        {
            "name":"scene",
            "description":"List 24 objects from offset or inspect one by exact name.",
            "inputSchema":{
                "type":"object","additionalProperties":false,
                "properties":{"name":{"type":"string"},"offset":{"type":"integer","minimum":0}}
            }
        },
        {
            "name":"edit",
            "description":"Apply in order. Supply shape to create, omit to update. XYZ local transforms, rotation in degrees, RGB 0..1. Stops on error, earlier edits remain.",
            "inputSchema":{
                "type":"object","additionalProperties":false,"required":["items"],
                "properties":{"items":{"type":"array","minItems":1,"maxItems":32,"items":item}}
            }
        }
    ])
}

fn call(params: &Value) -> Result<Value, String> {
    let name = params["name"].as_str().ok_or("Missing tool")?;
    if !matches!(name, "scene" | "edit" | "preview") {
        return Err("Unknown tool".into());
    }
    let args = params.get("arguments").cloned().unwrap_or(json!({}));
    let home = env::var_os(if cfg!(windows) { "USERPROFILE" } else { "HOME" })
        .ok_or("No home directory")?;
    let file = env::var_os("BLENDER_MCP_FILE")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(home).join(".blender-mcp-lite"));
    let offline = "Start Blender MCP Lite in Blender";
    let info = fs::read_to_string(file).map_err(|_| offline)?;
    let (port, key) = info.trim().split_once(' ').ok_or(offline)?;
    let port = port.parse::<u16>().map_err(|_| offline)?;
    let mut sock =
        TcpStream::connect_timeout(&([127, 0, 0, 1], port).into(), Duration::from_secs(2))
            .map_err(|_| offline)?;
    let preview = name == "preview";
    let timeout = Some(Duration::from_secs(if preview { 60 } else { 10 }));
    sock.set_read_timeout(timeout).map_err(|_| offline)?;
    sock.set_write_timeout(timeout).map_err(|_| offline)?;
    let request = json!({"key":key,"name":name,"args":args}).to_string();
    if request.len() > 65535 {
        return Err("Request too large".into());
    }
    let uncertain = "Connection lost or Blender busy. Inspect scene before retrying.";
    writeln!(sock, "{request}").map_err(|_| uncertain)?;
    let mut line = String::new();
    BufReader::new(sock)
        .take(if preview { 4 * 1024 * 1024 } else { 131072 })
        .read_line(&mut line)
        .map_err(|_| uncertain)?;
    let reply: Value = serde_json::from_str(&line).map_err(|_| uncertain)?;
    if let Some(e) = reply["error"].as_str() {
        return Err(e.into());
    }
    reply.get("result").cloned().ok_or(uncertain.into())
}

fn handle(req: Value) -> Option<Value> {
    let id = &req["id"];
    let error = |code: i32, message: &str| {
        Some(json!({"jsonrpc":"2.0","id":id,"error":{"code":code,"message":message}}))
    };
    if req["jsonrpc"] != "2.0" || !req["method"].is_string() {
        return error(-32600, "Invalid request");
    }
    req.get("id")?;
    let p = &req["params"];
    let result = match req["method"].as_str()? {
        "initialize" => {
            let v = match p["protocolVersion"].as_str() {
                Some(v @ ("2024-11-05" | "2025-03-26" | "2025-06-18" | "2025-11-25")) => v,
                _ => "2025-11-25",
            };
            json!({"protocolVersion":v,"capabilities":{"tools":{}},"serverInfo":{"name":env!("CARGO_PKG_NAME"),"version":env!("CARGO_PKG_VERSION")}})
        }
        "ping" => json!({}),
        "tools/list" => json!({"tools":tools()}),
        "tools/call" => match call(p) {
            Ok(v) if p["name"] == "preview" && v.is_string() => {
                json!({"content":[{"type":"image","mimeType":"image/png","data":v}]})
            }
            Ok(v) => json!({"content":[{"type":"text","text":v.to_string()}]}),
            Err(e) => json!({"isError":true,"content":[{"type":"text","text":e}]}),
        },
        _ => return error(-32601, "Method not found"),
    };
    Some(json!({"jsonrpc":"2.0","id":id,"result":result}))
}

fn main() -> io::Result<()> {
    let mut input = io::stdin().lock();
    let mut line = Vec::new();
    loop {
        line.clear();
        if input.by_ref().take(262145).read_until(b'\n', &mut line)? == 0 {
            break;
        }
        if line.len() > 262144 {
            if !line.ends_with(b"\n") {
                input.skip_until(b'\n')?;
            }
        } else if let Ok(req) = serde_json::from_slice(&line) {
            if let Some(response) = handle(req) {
                writeln!(io::stdout(), "{response}")?;
            }
            continue;
        }
        writeln!(
            io::stdout(),
            "{}",
            json!({"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"Invalid or oversized JSON"}})
        )?;
    }
    Ok(())
}
