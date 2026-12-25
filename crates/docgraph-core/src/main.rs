pub mod llms;
pub mod mcp;
pub mod xml_scan;

use clap::{Parser, Subcommand};
use std::path::PathBuf;
use std::process::ExitCode;

#[derive(Parser, Debug)]
#[command(
    name = "docgraph-core",
    version,
    about = "Fast DITA XML scanner, llms.txt generator, and read-only MCP reader."
)]
struct Cli {
    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand, Debug)]
enum Commands {
    /// Scan a DITA repository and emit structured JSON metadata and links.
    Scan {
        /// Path to the DITA repository directory.
        #[arg(default_value = ".")]
        repo: PathBuf,
    },
    /// Generate llms.txt (or llms-full.txt) from scanned DITA topics.
    Llms {
        /// Path to the DITA repository directory.
        #[arg(default_value = ".")]
        repo: PathBuf,
        /// Optional title header for llms.txt.
        #[arg(long, default_value = "Documentation")]
        title: String,
        /// Optional description line for llms.txt.
        #[arg(long, default_value = "DITA knowledge graph documentation index.")]
        description: String,
        /// Emit llms-full.txt including extracted topic prose.
        #[arg(long, default_value_t = false)]
        full: bool,
    },
    /// Run the read-only JSON-RPC 2.0 MCP reader server over stdio.
    Mcp {
        /// Path to the DITA repository directory.
        #[arg(long, default_value = ".")]
        repo: PathBuf,
        /// Optional path to the SQLite graph database.
        #[arg(long)]
        db: Option<PathBuf>,
    },
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    match cli.command {
        Commands::Scan { repo } => match xml_scan::scan_repo(&repo) {
            Ok(docs) => match serde_json::to_string_pretty(&docs) {
                Ok(out) => {
                    println!("{out}");
                    ExitCode::SUCCESS
                }
                Err(err) => {
                    eprintln!("serialization error: {err}");
                    ExitCode::FAILURE
                }
            },
            Err(err) => {
                eprintln!("scan error: {err}");
                ExitCode::FAILURE
            }
        },
        Commands::Llms {
            repo,
            title,
            description,
            full,
        } => match xml_scan::scan_repo(&repo) {
            Ok(docs) => {
                let output = if full {
                    llms::generate_llms_full(&docs, &title, &description)
                } else {
                    llms::generate_llms_txt(&docs, &title, &description)
                };
                print!("{output}");
                ExitCode::SUCCESS
            }
            Err(err) => {
                eprintln!("llms error: {err}");
                ExitCode::FAILURE
            }
        },
        Commands::Mcp { repo, db } => {
            let db_path = db.unwrap_or_else(|| repo.join(".docgraph").join("docgraph.db"));
            let stdin = std::io::stdin();
            let stdout = std::io::stdout();
            let mut reader = stdin.lock();
            let mut writer = stdout.lock();
            if let Err(err) = mcp::serve_stdio(&mut reader, &mut writer, &repo, &db_path) {
                eprintln!("mcp error: {err}");
                return ExitCode::FAILURE;
            }
            ExitCode::SUCCESS
        }
    }
}
