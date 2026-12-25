use quick_xml::events::{BytesStart, Event};
use quick_xml::Reader;
use serde::{Deserialize, Serialize};
use std::path::{Component, Path, PathBuf};
use walkdir::{DirEntry, WalkDir};

const TOPIC_TAGS: &[&str] = &[
    "topic",
    "task",
    "concept",
    "reference",
    "troubleshooting",
    "glossentry",
];
const MAP_TAGS: &[&str] = &["map", "bookmap"];
const SKIP_DIRS: &[&str] = &[".git", ".docgraph", "node_modules", ".venv", "target"];

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ScannedDocument {
    pub file_path: String,
    pub doc_kind: String,
    pub root_tag: String,
    pub id: String,
    pub title: String,
    pub product: String,
    pub version: String,
    pub status: String,
    pub shortdesc: String,
    pub prose: String,
    pub xrefs: Vec<String>,
    pub conrefs: Vec<String>,
    pub keyrefs: Vec<String>,
    pub topicrefs: Vec<String>,
    pub keys: Vec<String>,
}

fn local_name(raw: &[u8]) -> String {
    let slice = match raw.iter().rposition(|b| *b == b':') {
        Some(idx) => &raw[idx + 1..],
        None => raw,
    };
    String::from_utf8_lossy(slice).into_owned()
}

fn get_attr(e: &BytesStart<'_>, target: &[u8]) -> Option<String> {
    for attr_res in e.attributes() {
        if let Ok(attr) = attr_res {
            if attr.key.as_ref() == target {
                let val = String::from_utf8_lossy(attr.value.as_ref()).into_owned();
                let trimmed = val.trim().to_string();
                if !trimmed.is_empty() {
                    return Some(trimmed);
                }
            }
        }
    }
    None
}

fn is_hidden_or_skipped(entry: &DirEntry) -> bool {
    if entry.depth() == 0 {
        return false;
    }
    let name = entry.file_name().to_string_lossy();
    entry.file_type().is_dir() && SKIP_DIRS.contains(&name.as_ref())
}

pub fn normalize_rel_path(path: &Path) -> String {
    path.to_string_lossy().replace('\\', "/")
}

/// Safely resolve `rel_path` strictly under `root`, rejecting traversal or absolute escapes.
pub fn safe_resolve_under_root(root: &Path, rel_path: &str) -> Result<PathBuf, String> {
    let trimmed = rel_path.trim();
    if trimmed.is_empty() {
        return Err("file_path must not be empty".to_string());
    }
    if trimmed.contains('\0') {
        return Err("file_path contains null byte".to_string());
    }

    let normalized = trimmed.replace('\\', "/");
    let candidate_rel = Path::new(&normalized);
    if candidate_rel.is_absolute() {
        return Err(format!("absolute paths are not permitted: {rel_path}"));
    }
    // Reject Windows drive prefixes (e.g. C:/...) on all platforms.
    let bytes = normalized.as_bytes();
    if bytes.len() >= 2 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':' {
        return Err(format!("drive-prefixed paths are not permitted: {rel_path}"));
    }

    let mut clean = PathBuf::new();
    for comp in candidate_rel.components() {
        match comp {
            Component::Normal(part) => clean.push(part),
            Component::CurDir => {}
            Component::ParentDir | Component::RootDir | Component::Prefix(_) => {
                return Err(format!("path traversal blocked for: {rel_path}"));
            }
        }
    }

    let root_canon = root
        .canonicalize()
        .map_err(|e| format!("failed to resolve repository root: {e}"))?;
    let joined = root_canon.join(&clean);
    let target_canon = joined
        .canonicalize()
        .map_err(|e| format!("document not found or inaccessible '{rel_path}': {e}"))?;

    if !target_canon.starts_with(&root_canon) {
        return Err(format!("path escapes repository root: {rel_path}"));
    }
    Ok(target_canon)
}

/// Parse a DITA topic or map XML string without external entity resolution.
pub fn parse_dita_str(xml: &str, file_path: &str) -> Result<ScannedDocument, String> {
    let mut reader = Reader::from_str(xml);

    let mut root_tag = String::new();
    let mut id = String::new();
    let mut title = String::new();
    let mut product = String::new();
    let mut version = String::new();
    let mut status = String::new();
    let mut shortdesc = String::new();
    let mut prose_parts: Vec<String> = Vec::new();
    let mut xrefs: Vec<String> = Vec::new();
    let mut conrefs: Vec<String> = Vec::new();
    let mut keyrefs: Vec<String> = Vec::new();
    let mut topicrefs: Vec<String> = Vec::new();
    let mut keys: Vec<String> = Vec::new();

    let mut depth: usize = 0;
    let mut in_title = false;
    let mut in_shortdesc = false;
    let mut in_prodname = false;
    let mut in_prolog = false;

    loop {
        match reader.read_event() {
            Ok(Event::Start(ref e)) => {
                let tag = local_name(e.name().as_ref());
                depth += 1;
                if depth == 1 {
                    root_tag = tag.clone();
                    id = get_attr(e, b"id").unwrap_or_default();
                    if let Some(p) = get_attr(e, b"product") {
                        product = p;
                    }
                    if let Some(v) = get_attr(e, b"version") {
                        version = v;
                    }
                    if let Some(s) = get_attr(e, b"status") {
                        status = s;
                    }
                }
                handle_element_attrs(
                    &tag,
                    e,
                    &mut version,
                    &mut status,
                    &mut xrefs,
                    &mut conrefs,
                    &mut keyrefs,
                    &mut topicrefs,
                    &mut keys,
                );
                match tag.as_str() {
                    "title" if title.is_empty() && depth == 2 => in_title = true,
                    "shortdesc" if shortdesc.is_empty() => in_shortdesc = true,
                    "prodname" if product.is_empty() => in_prodname = true,
                    "prolog" | "titlealts" => in_prolog = true,
                    _ => {}
                }
            }
            Ok(Event::Empty(ref e)) => {
                let tag = local_name(e.name().as_ref());
                if depth == 0 {
                    root_tag = tag.clone();
                    id = get_attr(e, b"id").unwrap_or_default();
                }
                handle_element_attrs(
                    &tag,
                    e,
                    &mut version,
                    &mut status,
                    &mut xrefs,
                    &mut conrefs,
                    &mut keyrefs,
                    &mut topicrefs,
                    &mut keys,
                );
            }
            Ok(Event::End(ref e)) => {
                let tag = local_name(e.name().as_ref());
                match tag.as_str() {
                    "title" => in_title = false,
                    "shortdesc" => in_shortdesc = false,
                    "prodname" => in_prodname = false,
                    "prolog" | "titlealts" => in_prolog = false,
                    _ => {}
                }
                depth = depth.saturating_sub(1);
            }
            Ok(Event::Text(ref e)) => {
                let text = e
                    .unescape()
                    .map(|c| c.into_owned())
                    .unwrap_or_else(|_| String::from_utf8_lossy(e.as_ref()).into_owned());
                let trimmed = text.trim();
                if !trimmed.is_empty() {
                    if in_title {
                        if !title.is_empty() {
                            title.push(' ');
                        }
                        title.push_str(trimmed);
                    }
                    if in_shortdesc {
                        if !shortdesc.is_empty() {
                            shortdesc.push(' ');
                        }
                        shortdesc.push_str(trimmed);
                    }
                    if in_prodname {
                        if !product.is_empty() {
                            product.push(' ');
                        }
                        product.push_str(trimmed);
                    }
                    if !in_prolog {
                        prose_parts.push(trimmed.to_string());
                    }
                }
            }
            Ok(Event::Eof) => break,
            Err(err) => return Err(format!("XML parse error in '{file_path}': {err}")),
            _ => {}
        }
    }

    if root_tag.is_empty() {
        return Err(format!("empty XML document: '{file_path}'"));
    }

    let doc_kind = if TOPIC_TAGS.contains(&root_tag.as_str()) {
        "topic"
    } else if MAP_TAGS.contains(&root_tag.as_str()) {
        "map"
    } else {
        "other"
    };

    Ok(ScannedDocument {
        file_path: file_path.replace('\\', "/"),
        doc_kind: doc_kind.to_string(),
        root_tag,
        id,
        title,
        product,
        version,
        status,
        shortdesc,
        prose: prose_parts.join(" "),
        xrefs,
        conrefs,
        keyrefs,
        topicrefs,
        keys,
    })
}

#[allow(clippy::too_many_arguments)]
fn handle_element_attrs(
    tag: &str,
    e: &BytesStart<'_>,
    version: &mut String,
    status: &mut String,
    xrefs: &mut Vec<String>,
    conrefs: &mut Vec<String>,
    keyrefs: &mut Vec<String>,
    topicrefs: &mut Vec<String>,
    keys: &mut Vec<String>,
) {
    if let Some(conref) = get_attr(e, b"conref") {
        conrefs.push(conref);
    }
    if let Some(keyref) = get_attr(e, b"keyref") {
        keyrefs.push(keyref);
    }
    match tag {
        "xref" => {
            if let Some(href) = get_attr(e, b"href") {
                xrefs.push(href);
            }
        }
        "topicref" | "chapter" | "appendix" | "mapref" => {
            if let Some(href) = get_attr(e, b"href") {
                topicrefs.push(href);
            }
        }
        "keydef" => {
            if let Some(k) = get_attr(e, b"keys") {
                keys.push(k);
            }
        }
        "vrm" if version.is_empty() => {
            if let Some(v) = get_attr(e, b"version") {
                *version = v;
            }
        }
        "othermeta" if status.is_empty() => {
            if get_attr(e, b"name").as_deref() == Some("status") {
                if let Some(content) = get_attr(e, b"content") {
                    *status = content;
                }
            }
        }
        _ => {}
    }
}

/// Scan all `.dita` and `.ditamap` files in `repo_root`.
pub fn scan_repo(repo_root: &Path) -> Result<Vec<ScannedDocument>, String> {
    let root = repo_root
        .canonicalize()
        .map_err(|e| format!("invalid repository path '{}': {e}", repo_root.display()))?;
    if !root.is_dir() {
        return Err(format!("repository path is not a directory: {}", root.display()));
    }

    let mut docs: Vec<ScannedDocument> = Vec::new();
    for entry in WalkDir::new(&root)
        .into_iter()
        .filter_entry(|e| !is_hidden_or_skipped(e))
        .filter_map(Result::ok)
    {
        if !entry.file_type().is_file() {
            continue;
        }
        let path = entry.path();
        let ext = path
            .extension()
            .and_then(|s| s.to_str())
            .map(|s| s.to_ascii_lowercase())
            .unwrap_or_default();
        if ext != "dita" && ext != "ditamap" {
            continue;
        }
        let rel = match path.strip_prefix(&root) {
            Ok(p) => normalize_rel_path(p),
            Err(_) => continue,
        };
        if let Ok(content) = std::fs::read_to_string(path) {
            if let Ok(doc) = parse_dita_str(&content, &rel) {
                docs.push(doc);
            }
        }
    }

    docs.sort_by(|a, b| a.file_path.cmp(&b.file_path));
    Ok(docs)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_topic_metadata_and_links() {
        let xml = r#"<?xml version="1.0" encoding="UTF-8"?>
<topic id="install_v3">
  <title>Installing NimbusX 3.0</title>
  <shortdesc>Quick installation guide.</shortdesc>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>NimbusX</prodname>
        <vrmlist><vrm version="3.0"/></vrmlist>
      </prodinfo>
      <othermeta name="status" content="published"/>
    </metadata>
  </prolog>
  <body>
    <p>See <xref href="quickstart.dita">Quickstart</xref> and <ph keyref="cli_name"/>.</p>
    <p conref="shared.dita#shared/note_1"/>
  </body>
</topic>"#;

        let doc = parse_dita_str(xml, "guides/install-v3.dita").expect("valid xml");
        assert_eq!(doc.doc_kind, "topic");
        assert_eq!(doc.id, "install_v3");
        assert_eq!(doc.title, "Installing NimbusX 3.0");
        assert_eq!(doc.product, "NimbusX");
        assert_eq!(doc.version, "3.0");
        assert_eq!(doc.status, "published");
        assert_eq!(doc.xrefs, vec!["quickstart.dita"]);
        assert_eq!(doc.keyrefs, vec!["cli_name"]);
        assert_eq!(doc.conrefs, vec!["shared.dita#shared/note_1"]);
    }

    #[test]
    fn parses_map_topicrefs_and_keydefs() {
        let xml = r#"<map id="m1"><title>Guide</title>
          <keydef keys="prod_name"><topicmeta><keywords><keyword>NimbusX</keyword></keywords></topicmeta></keydef>
          <topicref href="intro.dita"/>
        </map>"#;
        let doc = parse_dita_str(xml, "guide.ditamap").expect("valid map");
        assert_eq!(doc.doc_kind, "map");
        assert_eq!(doc.topicrefs, vec!["intro.dita"]);
        assert_eq!(doc.keys, vec!["prod_name"]);
    }

    #[test]
    fn rejects_path_traversal() {
        let dir = std::env::temp_dir().join(format!(
            "docgraph_core_trav_{}",
            std::process::id()
        ));
        let _ = std::fs::create_dir_all(&dir);
        let res = safe_resolve_under_root(&dir, "../secret.txt");
        assert!(res.is_err());
        let res_drive = safe_resolve_under_root(&dir, "C:/Windows/win.ini");
        assert!(res_drive.is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
