use crate::xml_scan::ScannedDocument;

/// Generate a compact `llms.txt` index from scanned DITA documents.
pub fn generate_llms_txt(docs: &[ScannedDocument], title: &str, description: &str) -> String {
    let mut lines: Vec<String> = Vec::new();
    lines.push(format!("# {}", title.trim()));
    if !description.trim().is_empty() {
        lines.push(String::new());
        lines.push(format!("> {}", description.trim()));
    }

    let topics: Vec<&ScannedDocument> = docs
        .iter()
        .filter(|d| d.doc_kind == "topic" && !d.status.eq_ignore_ascii_case("deprecated"))
        .collect();

    if !topics.is_empty() {
        lines.push(String::new());
        lines.push("## Documentation".to_string());
        for doc in topics {
            let label = if doc.title.trim().is_empty() {
                doc.file_path.as_str()
            } else {
                doc.title.trim()
            };
            if doc.shortdesc.trim().is_empty() {
                lines.push(format!("- [{}]({})", label, doc.file_path));
            } else {
                lines.push(format!(
                    "- [{}]({}): {}",
                    label,
                    doc.file_path,
                    doc.shortdesc.trim()
                ));
            }
        }
    }

    let mut out = lines.join("\n");
    out.push('\n');
    out
}

/// Generate `llms-full.txt` including extracted prose for each non-deprecated topic.
pub fn generate_llms_full(docs: &[ScannedDocument], title: &str, description: &str) -> String {
    let mut out = generate_llms_txt(docs, title, description);
    for doc in docs
        .iter()
        .filter(|d| d.doc_kind == "topic" && !d.status.eq_ignore_ascii_case("deprecated"))
    {
        let label = if doc.title.trim().is_empty() {
            doc.file_path.as_str()
        } else {
            doc.title.trim()
        };
        out.push_str(&format!("\n---\n\n## {label}\n\n"));
        out.push_str(&format!("Path: `{}`\n\n", doc.file_path));
        if !doc.prose.trim().is_empty() {
            out.push_str(doc.prose.trim());
            out.push('\n');
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_doc(file_path: &str, title: &str, status: &str, shortdesc: &str) -> ScannedDocument {
        ScannedDocument {
            file_path: file_path.to_string(),
            doc_kind: "topic".to_string(),
            root_tag: "topic".to_string(),
            id: "t1".to_string(),
            title: title.to_string(),
            product: "NimbusX".to_string(),
            version: "3.0".to_string(),
            status: status.to_string(),
            shortdesc: shortdesc.to_string(),
            prose: format!("{title} body content."),
            xrefs: Vec::new(),
            conrefs: Vec::new(),
            keyrefs: Vec::new(),
            topicrefs: Vec::new(),
            keys: Vec::new(),
        }
    }

    #[test]
    fn generates_llms_txt_excluding_deprecated() {
        let docs = vec![
            sample_doc("install.dita", "Install", "published", "How to install."),
            sample_doc("old.dita", "Old Install", "deprecated", "Legacy steps."),
        ];
        let txt = generate_llms_txt(&docs, "NimbusX Docs", "Operator guide.");
        assert!(txt.contains("# NimbusX Docs"));
        assert!(txt.contains("- [Install](install.dita): How to install."));
        assert!(!txt.contains("old.dita"));
    }

    #[test]
    fn generates_llms_full_with_prose() {
        let docs = vec![sample_doc("intro.dita", "Intro", "published", "Overview.")];
        let full = generate_llms_full(&docs, "Docs", "Desc");
        assert!(full.contains("Intro body content."));
        assert!(full.contains("Path: `intro.dita`"));
    }
}
