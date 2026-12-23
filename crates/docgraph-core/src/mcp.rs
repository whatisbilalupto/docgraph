use crate::xml_scan::{parse_dita_str, safe_resolve_under_root};
use rusqlite::{params, Connection, OpenFlags};
use serde_json::{json, Value};
use std::io::{BufRead, Write};
use std::path::Path;

const READER_TOOLS: &[&str] = &["search_docs", "get_section"];

fn reader_tool_definitions() -> Value {
    json!([
        {
            "name": "search_docs",
            "description": "Search indexed documentation topics (read-only).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": { "type": "string" },
                    "product": { "type": ["string", "null"] },
                    "version": { "type": ["string", "null"] },
                    "top_k": { "type": "integer", "default": 5, "minimum": 1 }
                },
                "required": ["query"]
            }
        },
        {
            "name": "get_section",
            "description": "Read a documentation file strictly inside the repository root (read-only).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "file_path": { "type": "string" },
                    "section": { "type": "string", "default": "" }
                },
                "required": ["file_path"]
            }
        }
    ])
}

fn tool_envelope(payload: Value, is_error: bool) -> Value {
    let text = serde_json::to_string_pretty(&payload).unwrap_or_else(|_| "{}".to_string());
    json!({
        "content": [{ "type": "text", "text": text }],
        "isError": is_error
    })
}

fn jsonrpc_error(id: Value, code: i64, message: &str) -> Value {
    json!({
        "jsonrpc": "2.0",
        "id": id,
        "error": { "code": code, "message": message }
    })
}

pub fn search_docs(
    db_path: &Path,
    query: &str,
    product: Option<&str>,
    version: Option<&str>,
    top_k: usize,
) -> Result<Value, String> {
    let q = query.trim();
    if q.is_empty() {
        return Err("query must not be empty".to_string());
    }
    let conn = Connection::open_with_flags(db_path, OpenFlags::SQLITE_OPEN_READ_ONLY)
        .map_err(|e| format!("failed to open graph database '{}': {e}", db_path.display()))?;

    let pattern = format!("%{}%", q.to_lowercase());
    let limit = (top_k.max(1)) as i64;
    let prod_filter = product.map(|s| s.trim().to_string()).unwrap_or_default();
    let ver_filter = version.map(|s| s.trim().to_string()).unwrap_or_default();

    let mut stmt = conn
        .prepare(
            "SELECT node_key, id, title, file_path, product, version, status
             FROM topics
             WHERE (LOWER(title) LIKE ?1 OR LOWER(file_path) LIKE ?1 OR LOWER(id) LIKE ?1)
               AND (?2 = '' OR LOWER(product) = LOWER(?2))
               AND (?3 = '' OR LOWER(version) = LOWER(?3))
             ORDER BY file_path ASC
             LIMIT ?4",
        )
        .map_err(|e| format!("query preparation failed: {e}"))?;

    let rows = stmt
        .query_map(params![pattern, prod_filter, ver_filter, limit], |row| {
            Ok(json!({
                "node_key": row.get::<_, String>(0)?,
                "topic_id": row.get::<_, String>(1).unwrap_or_default(),
                "title": row.get::<_, String>(2).unwrap_or_default(),
                "file_path": row.get::<_, String>(3)?,
                "product": row.get::<_, String>(4).unwrap_or_default(),
                "version": row.get::<_, String>(5).unwrap_or_default(),
                "status": row.get::<_, String>(6).unwrap_or_default(),
            }))
        })
        .map_err(|e| format!("query execution failed: {e}"))?;

    let mut results: Vec<Value> = Vec::new();
    for item in rows {
        if let Ok(val) = item {
            results.push(val);
        }
    }

    Ok(json!({
        "query": q,
        "total": results.len(),
        "results": results
    }))
}

pub fn get_section(repo_root: &Path, file_path: &str, section: &str) -> Result<Value, String> {
    let resolved = safe_resolve_under_root(repo_root, file_path)?;
    let raw = std::fs::read_to_string(&resolved)
        .map_err(|e| format!("failed to read '{file_path}': {e}"))?;

    let is_xml = resolved
        .extension()
        .and_then(|s| s.to_str())
        .map(|s| matches!(s.to_ascii_lowercase().as_str(), "dita" | "ditamap" | "xml"))
        .unwrap_or(false);

    if is_xml {
        let doc = parse_dita_str(&raw, file_path)?;
        let content = if section.trim().is_empty() {
            doc.prose
        } else {
            let needle = section.trim().to_lowercase();
            if doc.prose.to_lowercase().contains(&needle) {
                doc.prose
            } else {
                String::new()
            }
        };
        let found = !content.is_empty() || section.trim().is_empty();
        Ok(json!({
            "file_path": file_path.replace('\\', "/"),
            "section": section,
            "title": doc.title,
            "content": content,
            "found": found
        }))
    } else {
        let found = section.trim().is_empty()
            || raw.to_lowercase().contains(&section.trim().to_lowercase());
        Ok(json!({
            "file_path": file_path.replace('\\', "/"),
            "section": section,
            "title": "",
            "content": if found { raw } else { String::new() },
            "found": found
        }))
    }
}

pub fn handle_request(request: &Value, repo_root: &Path, db_path: &Path) -> Option<Value> {
    let id = request.get("id").cloned().unwrap_or(Value::Null);
    let has_id = request.get("id").is_some() && !id.is_null();
    let method = match request.get("method").and_then(Value::as_str) {
        Some(m) if !m.trim().is_empty() => m,
        _ => return Some(jsonrpc_error(id, -32600, "Invalid Request: missing method")),
    };

    if method.starts_with("notifications/") && !has_id {
        return None;
    }

    match method {
        "initialize" => Some(json!({
            "jsonrpc": "2.0",
            "id": id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": { "tools": { "listChanged": false } },
                "serverInfo": { "name": "docgraph-core-reader", "version": "0.4.0" }
            }
        })),
        "ping" => Some(json!({ "jsonrpc": "2.0", "id": id, "result": {} })),
        "tools/list" => Some(json!({
            "jsonrpc": "2.0",
            "id": id,
            "result": { "tools": reader_tool_definitions() }
        })),
        "tools/call" => {
            let params = match request.get("params").and_then(Value::as_object) {
                Some(p) => p,
                None => return Some(jsonrpc_error(id, -32602, "Invalid params")),
            };
            let name = match params.get("name").and_then(Value::as_str) {
                Some(n) if !n.trim().is_empty() => n,
                _ => return Some(jsonrpc_error(id, -32602, "Missing tool name")),
            };
            if !READER_TOOLS.contains(&name) {
                return Some(json!({
                    "jsonrpc": "2.0",
                    "id": id,
                    "result": tool_envelope(
                        json!({
                            "error": format!("Tool '{name}' is not allowed in reader mode"),
                            "error_type": "PermissionError"
                        }),
                        true
                    )
                }));
            }
            let args = params
                .get("arguments")
                .and_then(Value::as_object)
                .cloned()
                .unwrap_or_default();
            let result = match name {
                "search_docs" => {
                    let query = args.get("query").and_then(Value::as_str).unwrap_or("");
                    let product = args.get("product").and_then(Value::as_str);
                    let version = args.get("version").and_then(Value::as_str);
                    let top_k = args
                        .get("top_k")
                        .and_then(Value::as_u64)
                        .unwrap_or(5) as usize;
                    search_docs(db_path, query, product, version, top_k)
                }
                "get_section" => {
                    let file_path = args.get("file_path").and_then(Value::as_str).unwrap_or("");
                    let section = args.get("section").and_then(Value::as_str).unwrap_or("");
                    get_section(repo_root, file_path, section)
                }
                _ => Err(format!("Unknown tool: {name}")),
            };

            match result {
                Ok(payload) => Some(json!({
                    "jsonrpc": "2.0",
                    "id": id,
                    "result": tool_envelope(payload, false)
                })),
                Err(err) => Some(json!({
                    "jsonrpc": "2.0",
                    "id": id,
                    "result": tool_envelope(json!({ "error": err, "error_type": "ValueError" }), true)
                })),
            }
        }
        _ => {
            if !has_id {
                None
            } else {
                Some(jsonrpc_error(id, -32601, &format!("Method not found: {method}")))
            }
        }
    }
}

pub fn serve_stdio<R: BufRead, W: Write>(
    reader: &mut R,
    writer: &mut W,
    repo_root: &Path,
    db_path: &Path,
) -> std::io::Result<()> {
    let mut line = String::new();
    loop {
        line.clear();
        let bytes = reader.read_line(&mut line)?;
        if bytes == 0 {
            break;
        }
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let msg: Value = match serde_json::from_str(trimmed) {
            Ok(v) => v,
            Err(err) => {
                let resp = jsonrpc_error(Value::Null, -32700, &format!("Parse error: {err}"));
                writeln!(writer, "{}", resp)?;
                writer.flush()?;
                continue;
            }
        };
        if let Some(resp) = handle_request(&msg, repo_root, db_path) {
            writeln!(writer, "{}", resp)?;
            writer.flush()?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tools_list_exposes_only_reader_tools() {
        let req = json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/list" });
        let tmp = std::env::temp_dir();
        let resp = handle_request(&req, &tmp, &tmp.join("missing.db")).expect("response");
        let tools = resp["result"]["tools"].as_array().expect("tools array");
        let names: Vec<&str> = tools
            .iter()
            .filter_map(|t| t["name"].as_str())
            .collect();
        assert_eq!(names, vec!["search_docs", "get_section"]);
    }

    #[test]
    fn rejects_non_reader_tool_call() {
        let req = json!({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": { "name": "apply_change", "arguments": {} }
        });
        let tmp = std::env::temp_dir();
        let resp = handle_request(&req, &tmp, &tmp.join("missing.db")).expect("response");
        assert_eq!(resp["result"]["isError"], true);
    }

    #[test]
    fn get_section_blocks_traversal() {
        let tmp = std::env::temp_dir().join(format!(
            "docgraph_core_mcp_{}",
            std::process::id()
        ));
        let _ = std::fs::create_dir_all(&tmp);
        let res = get_section(&tmp, "../etc/passwd", "");
        assert!(res.is_err());
        let _ = std::fs::remove_dir_all(&tmp);
    }
}
