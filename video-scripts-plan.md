# DocGraph Admin Guide — Video Scripts Plan

All scripts map 1-to-1 to the approved [Admin Guide TOC](admin-guide-toc.md) and written sections under `docs-site/docs/`.

---

## Batch 1

### 00-marketing-overview.mp4 - 75s

| Time | Narration (read exactly) | On-Screen Action |
| :--- | :--- | :--- |
| 0:00-0:02 | [silence] | Title card: DocGraph — DITA Workbench (Graph-Native Documentation Governance) |
| 0:02-0:15 | Documentation breaks silently when one topic edit invalidates dozens of guides, conditional builds, and localized files. DocGraph solves this by parsing your DITA XML with a hardened lxml parser into an embedded SQLite knowledge graph. | Open `GraphExplorer` showing full dependency graph topology (`topics`, `maps`, `INCLUDES`, `XREFS`, `CONREFS`, `KEYREFS`). |
| 0:15-0:32 | Open Graph Explorer in the left sidebar to inspect your repository topology interactively. Click any topic node to open the Topic Inspector drawer and trace incoming and outgoing dependencies across one or two hops before making any edit. | Click `GraphExplorer`, highlight a topic node, open `Topic Inspector`, toggle `2-hop` and `1-hop`. |
| 0:32-0:52 | Next, switch to Changes and DITAVAL in the sidebar. Preview transitive blast radius, catch broken links that occur only inside specific product editions, and validate attributes against your subjectScheme taxonomy—all before mutating a single file on disk. | Navigate to `Changes`, select preset, preview impact; navigate to `DITAVAL` showing profile health check and taxonomy validation. |
| 0:52-1:11 | Explore V3 Governance modules including confidence-gated Auto-Fix, Atomic Transactions, Visual Diff, Smart Review, and offline GraphRAG. With DocGraph, automation proposes changes, the graph validates every link, and humans approve every release. | Pan smoothly across `Auto-Fix`, `Visual Diff`, `Smart Review`, and `GraphRAG` views highlighting Human-in-the-Loop Safe badge. |
| 1:11-1:15 | [silence] | Outro card: DocGraph — DITA Workbench · Human-in-the-Loop Safe |

Full voiceover text (copy-paste for Kokoro): Documentation breaks silently when one topic edit invalidates dozens of guides, conditional builds, and localized files. DocGraph solves this by parsing your DITA XML with a hardened lxml parser into an embedded SQLite knowledge graph. Open Graph Explorer in the left sidebar to inspect your repository topology interactively. Click any topic node to open the Topic Inspector drawer and trace incoming and outgoing dependencies across one or two hops before making any edit. Next, switch to Changes and DITAVAL in the sidebar. Preview transitive blast radius, catch broken links that occur only inside specific product editions, and validate attributes against your subjectScheme taxonomy—all before mutating a single file on disk. Explore V3 Governance modules including confidence-gated Auto-Fix, Atomic Transactions, Visual Diff, Smart Review, and offline GraphRAG. With DocGraph, automation proposes changes, the graph validates every link, and humans approve every release.

---

### 20-admin-install-setup.mp4 - 3 min

| Time | Narration (read exactly) | On-Screen Action |
| :--- | :--- | :--- |
| 0:00-0:02 | [silence] | Title card: Install DocGraph Locally |
| 0:02-0:26 | Welcome to the DocGraph local installation guide. Before starting, verify that your workstation has Python 3.11 or newer, Node.js 18 or newer, Git, and the uv package manager installed. You can also install Ollama and DITA-OT later for local model proposals and HTML5 builds. | Open MkDocs guide section `2. Install DocGraph` and highlight prerequisites checklist. |
| 0:26-0:55 | Step one: clone the DocGraph repository from GitHub under whatisbilalupto slash docgraph and change into the project folder. Notice that DocGraph stores repository metadata locally inside a dot docgraph SQLite database with no external database server required. | Display exact clone command (`git clone https://github.com/whatisbilalupto/docgraph.git`) and repository tree in guide/local workspace. |
| 0:55-1:30 | Step two: create a clean Python virtual environment using uv venv, and install DocGraph with development dependencies using editable mode. Then change into the dashboard directory, install JavaScript dependencies with npm install, and run npm run build to confirm the React Tailwind bundle compiles cleanly. | Scroll through Python `.venv` and `dashboard` build steps cleanly with highlighted commands. |
| 1:30-2:12 | Step three: start the FastAPI backend on port 8000 using uvicorn docgraph.api.main:app. In a second terminal, launch the Vite development server inside dashboard on port 5173. Keep both terminals open while working in the workbench. | Highlight backend (`127.0.0.1:8000`) and frontend (`localhost:5173`) startup commands; transition to live running dashboard. |
| 2:12-2:54 | Finally, verify your installation. Run pytest dash q to confirm all 317 automated backend and UI tests pass with zero failures. Then open localhost port 5173 in your browser, confirm Graph Explorer renders your DITA topology cleanly, and check Settings to confirm workspace paths. | Interact with live `http://localhost:5173/` **Graph Explorer** and **Settings** page showing live loaded API state and zero errors. |
| 2:54-3:00 | [silence] | Outro card: DocGraph — DITA Workbench · Ready for Onboarding |

Full voiceover text (copy-paste for Kokoro): Welcome to the DocGraph local installation guide. Before starting, verify that your workstation has Python 3.11 or newer, Node.js 18 or newer, Git, and the uv package manager installed. You can also install Ollama and DITA-OT later for local model proposals and HTML5 builds. Step one: clone the DocGraph repository from GitHub under whatisbilalupto slash docgraph and change into the project folder. Notice that DocGraph stores repository metadata locally inside a dot docgraph SQLite database with no external database server required. Step two: create a clean Python virtual environment using uv venv, and install DocGraph with development dependencies using editable mode. Then change into the dashboard directory, install JavaScript dependencies with npm install, and run npm run build to confirm the React Tailwind bundle compiles cleanly. Step three: start the FastAPI backend on port 8000 using uvicorn docgraph.api.main:app. In a second terminal, launch the Vite development server inside dashboard on port 5173. Keep both terminals open while working in the workbench. Finally, verify your installation. Run pytest dash q to confirm all 317 automated backend and UI tests pass with zero failures. Then open localhost port 5173 in your browser, confirm Graph Explorer renders your DITA topology cleanly, and check Settings to confirm workspace paths.

---

### 18-feature-onboarding.mp4 - 2 min

| Time | Narration (read exactly) | On-Screen Action |
| :--- | :--- | :--- |
| 0:00-0:02 | [silence] | Title card: Onboard in 5 Minutes |
| 0:02-0:24 | In this walkthrough, you will connect a DITA repository, build your first SQLite knowledge graph, and verify repository health in under five minutes. Start at localhost 5173 and select Connect Repo under Workspace in the left navigation sidebar. | Click `Connect Repo` (`OnboardingPage`) in the left sidebar. |
| 0:24-0:52 | Under step 0A, Welcome to DocGraph, choose Use Local Folder, Connect GitHub, or Connect GitLab. Next, under 0B Select Repository, pick your workspace directory, confirm the main branch and docs root path, and choose optional integrations like PR Bot, DITA-OT Builds, Federation, and Embeddings. Click Run Initial Index. | Highlight `Use Local Folder`, select workspace card, review branch/docs inputs and capability toggles, then click `Run Initial Index`. |
| 0:52-1:24 | Watch the indexing summary update with exact topic and map counts stored inside your local database. Now click Open Graph Explorer or select Graph Explorer in the sidebar. Click any topic node on the React Flow canvas to inspect its incoming and outgoing edges inside the Topic Inspector drawer. | Show updated topic/map index summary, switch to `Graph Explorer`, click a topic node, inspect `Topic Inspector` drawer. |
| 1:24-1:54 | Next, select Health under Workbench to run your initial repository check. Review the four KPI summary cards—Orphan Topics, Broken Links, Unused Keys, and Duplicates—alongside recent DITA-OT build warnings and the Orphans List table. Your repository is now indexed and ready for governed authoring. | Click `Health` in the sidebar, highlight the 4 KPI cards (`Orphan Topics`, `Broken Links`, `Unused Keys`, `Duplicates`), scroll smoothly through `Orphans List`. |
| 1:54-2:00 | [silence] | Outro card: DocGraph — DITA Workbench · Onboarded in 5 Minutes |

Full voiceover text (copy-paste for Kokoro): In this walkthrough, you will connect a DITA repository, build your first SQLite knowledge graph, and verify repository health in under five minutes. Start at localhost 5173 and select Connect Repo under Workspace in the left navigation sidebar. Under step 0A, Welcome to DocGraph, choose Use Local Folder, Connect GitHub, or Connect GitLab. Next, under 0B Select Repository, pick your workspace directory, confirm the main branch and docs root path, and choose optional integrations like PR Bot, DITA-OT Builds, Federation, and Embeddings. Click Run Initial Index. Watch the indexing summary update with exact topic and map counts stored inside your local database. Now click Open Graph Explorer or select Graph Explorer in the sidebar. Click any topic node on the React Flow canvas to inspect its incoming and outgoing edges inside the Topic Inspector drawer. Next, select Health under Workbench to run your initial repository check. Review the four KPI summary cards—Orphan Topics, Broken Links, Unused Keys, and Duplicates—alongside recent DITA-OT build warnings and the Orphans List table. Your repository is now indexed and ready for governed authoring.
