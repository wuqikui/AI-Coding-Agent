# AI Coding Agent

[简体中文](README.md) · English

### Context, memory and attachments

Open **项目与记忆** to resume an owned workspace, set account preferences or edit project notes. The eight sections cover architecture, database design, coding conventions, confirmed requirements, delivered features, open issues, past decisions and repair experience. A manual note takes priority over automatic summaries in its category. Restoring a project loads its files and memory, not a chat transcript.

Generation stores up to 80 recent summaries per user and project in `PROJECT_MEMORY_PATH`. Local embeddings rank relevant history when available. Otherwise the application uses terms and synonyms. Persistent memory defaults to off for cloud connections. When enabled, recalled details can enter prompts and audit records.

Set `MODEL_CONTEXT_WINDOWS` and `MODEL_TOKENIZERS` to JSON maps keyed by model name. The fallback uses `MAX_MODEL_LEN` and estimated token counts. Oversized current requests are rejected without silent truncation. See the [configuration and examples](README.md).

Project generation keeps the latest request first. Earlier user requests share a 6,000-character budget, including the initial project brief and recent changes. Long historical turns retain their beginning and end. Restate any critical details omitted from the middle. Read-only chat keeps both sides of the conversation.

Knowledge ingestion recognizes OpenAPI and Swagger contracts before generic YAML configuration. Repair history groups repeated signatures into batches of up to 500 per SQLite query. Neither change requires a database migration.

Import PDF text or DOCX paragraphs and tables into an editable draft. Screenshots and six sampled video frames require a vision model. Microphone recordings and audio files require a compatible transcription endpoint. Playback uses a local browser voice. See the [Chinese setup and limits](README.md).

AI Coding Agent is a web workspace for generating projects from natural-language requests, inspecting the generated files, and following build and repair results. Demo, cloud, and private-network connections use the same pipeline.

| Mode | When to use it | What it needs |
| --- | --- | --- |
| Demo | Try the workflow on a personal machine | The built-in template backend runs without a model, an API key, or a GPU. |
| Cloud | Generate code with a hosted model | Enable `ALLOW_CLOUD_INFERENCE=true` on the backend. The admin UI offers DeepSeek, Alibaba Cloud Model Studio, and Volcengine Ark presets. Custom OpenAI-compatible HTTPS endpoints require an allowed hostname in `CLOUD_MODEL_ALLOWED_HOSTS`. |
| Private network | Use a self-hosted model | Keep cloud inference disabled and configure a reachable OpenAI-compatible endpoint. Existing vLLM and llama.cpp proxy configurations are also supported. |

## Quick start

From the repository root, copy `.env.example` to `.env` using `cp` on Linux or macOS, or `Copy-Item` in PowerShell. For a personal deployment, set `HOST_BIND_ADDRESS=127.0.0.1` and a unique `JWT_SECRET`. Keep `INFERENCE_BACKEND=mock` to start in demo mode.

```bash
docker compose up -d --build frontend backend
docker compose exec backend python -m app.init_wizard --step create_admin
docker compose exec backend cat /app/data/admin.initial-creds.txt
```

Open `http://localhost:3000`, sign in with the initial administrator credentials, and submit a project request in Chat. To switch providers, open **Model Connection** as an administrator, enter the base URL, model name or endpoint ID, and key if required, then test and save. The connection test makes a real model request. The saved connection takes precedence over environment defaults for new jobs. Running jobs keep their selected connection.

The Compose inference service declares a GPU requirement. You can use the frontend and backend alone for demo mode or when a separate model server already exists. See the [Chinese deployment guide](README.md#五快速开始三种部署路径) for local development and offline image transfer.

## What the workspace does

- Plans, retrieves context, explores relevant symbols and files, designs, generates, writes, builds, and summarizes. The web UI streams progress via SSE.
- Runs build checks for supported C/C++, Python, and npm projects when the required tools are available. Python checks include syntax, import smoke tests, and pytest when applicable. Failed builds may trigger rule-based fixes and one model-assisted repair pass.
- Provides four knowledge collections for business, code, build and operations, and data interfaces. It can reuse coding conventions from indexed examples.
- Provides JWT login with admin, developer, and read-only roles, and a SHA-256 audit chain with a standalone verification command.

## Current limits

The demo backend produces templates. Model-assisted repair merges returned file contents. The Git diff tool shows changes. Automated application of unified diff patches is outside the current workflow. Projects with multiple components can report partial verification.

Cloud requests can contain prompts and project context. Keep saved model credentials and backups private. Enforce air-gap restrictions in the deployment network. Standalone process execution is intended for trusted development. Container execution requires the backend to access Docker and mount the project path. Production isolation needs deployment-specific verification.

## Verification

The latest local run passed 134 backend tests, TypeScript checking and the Vite production build. The demo pipeline exercised streamed and non-streamed memory writes. Tests simulated model-specific tokenization, embedding results and cloud connections. Validate real model quality and container deployment in the target environment.

```bash
# Backend, from the repository root
cd backend
python -m pytest tests/ -q
```

For API documentation, visit `http://localhost:8000/docs` while the backend is running. See the [administrator guides](README.md#十三管理员文档) for operations and audit procedures.
