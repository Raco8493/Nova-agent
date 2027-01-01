# NOVA Agent

A lightweight, local-first Windows coding assistant powered by Ollama.

## Current MVP
- Local model chat through Ollama; no cloud API key required.
- Optional OpenAI-compatible cloud providers configured in the desktop UI.
- API keys stored in the operating-system credential store through Python keyring; keys are not written to the repository.
- Default model: `qwen2.5-coder:1.5b` (small CPU-friendly starting point).
- Bounded agent loop (up to five tool rounds per task).
- Workspace file listing and reading.
- Proposed file writes require explicit approval in the desktop app.
- Workspace path checks prevent parent-directory traversal.
- Tkinter desktop interface; no large UI framework.

## Requirements
- Windows 10/11
- Python 3.10+
- Ollama for Windows

## Setup
1. Install Python 3.10+ and Ollama.
2. In PowerShell, run `ollama pull qwen2.5-coder:1.5b`.
3. Clone this repository and open its folder.
4. Run `powershell -ExecutionPolicy Bypass -File .\\scripts\\setup.ps1`.
5. Start NOVA with `python .\\app.py`.
6. Open **AI Provider / API Keys** in the sidebar to configure a cloud provider. Enter an HTTPS OpenAI-compatible base URL, model ID and API key. The cloud model appears in the model selector after refreshing.

## How to use
1. Open NOVA and select the folder of the project you want to work on.
2. Describe a task, such as asking NOVA to inspect the project or implement a small feature.
3. NOVA can list and read files, then propose a complete file replacement.
4. Review the preview and approve or decline each write.

## Cloud provider compatibility
NOVA currently supports providers exposing the OpenAI Chat Completions API at `<base_url>/chat/completions`. Use the provider's documented HTTPS base URL and exact model ID. API usage may incur charges or be rate-limited by the provider. Local Ollama models remain available independently.

## Safety and current limitations
NOVA only exposes list/read/write tools scoped to the selected workspace. It does not execute terminal commands, browse the web, control Windows applications, or run as administrator. Do not put passwords, API keys, or private credentials in the workspace. The small model may misunderstand tasks; review changes and test your project yourself.

## Roadmap
- Diff-based edits and rollback.
- Approved terminal commands and test execution, restricted to the workspace.
- Automated tests and task verification.
- Optional browser and Windows UI automation with explicit approval.
- GitHub, Gmail and Google OAuth integrations are not included in this provider-settings update; they require separate OAuth setup and scoped permissions.
- Windows executable packaging.

This is an early MVP, not a full autonomous replacement for Codex.
