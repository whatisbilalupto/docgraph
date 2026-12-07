# Install DocGraph locally

Install Python, Node.js, and optional local tools, clone the repository, and verify that both the FastAPI backend and React dashboard start cleanly.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/02-install-setup.png">
    <source src="../../assets/videos/20-admin-install-setup.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Install prerequisites

1. Install **Python 3.11 or newer** (`python --version`).
2. Install **Node.js 18+ and npm** (`node --version`).
3. Install **Git** and **uv** (recommended fast Python package manager).
4. Optional: install **Ollama** (`ollama pull llama3.1:8b` and `ollama pull nomic-embed-text`) and **DITA-OT 4.x** if you plan to run local LLM proposals or full HTML5/PDF builds.

## Clone and run DocGraph locally

1. Clone the repository and open the workspace directory:

   ```bash
   git clone https://github.com/whatisbilalupto/docgraph.git
   cd docgraph
   ```

2. Create a Python virtual environment and install DocGraph in editable mode:

   ```bash
   uv venv .venv
   uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
   ```

3. Install frontend dependencies and verify the dashboard bundle:

   ```bash
   cd dashboard
   npm install
   npm run build
   cd ..
   ```

4. Start the FastAPI backend on port `8000`:

   ```bash
   .venv/Scripts/python.exe -m uvicorn docgraph.api.main:app --host 127.0.0.1 --port 8000
   ```

5. In a second terminal, start the Vite dashboard on port `5173`:

   ```bash
   cd dashboard
   npm run dev -- --port 5173
   ```

## Verify installation

1. Run the full automated test suite and confirm zero failures:

   ```bash
   .venv/Scripts/pytest.exe -q
   ```

2. Open `http://localhost:5173/` in your browser and verify the **Graph Explorer** canvas loads without console errors.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/02-install-setup.png" alt="DocGraph terminal verification and running local dashboard (4K UHD screenshot)">
  <figcaption>Verified local DocGraph server and dashboard (<code>./media/screenshots/02-install-setup.png</code>).</figcaption>
</figure>
