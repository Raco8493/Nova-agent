# NOVA Agent

A lightweight, local-first Windows AI coding assistant powered by Ollama.

## Current MVP
- Local chat through Ollama (no cloud API required).
- Selectable local model, default: `qwen2.5-coder:1.5b`.
- Project workspace with file listing and safe file read/write tools.
- Explicit confirmation before writing files or running terminal commands.
- Tkinter desktop interface (ships with Python; no large UI framework).

## Requirements
- Windows 10/11
- Python 3.10+
- Ollama for Windows

## Setup
1. Install Python 3.10+ and Ollama.
2. In PowerShell, run:
   ```powershell
   ollama pull qwen2.5-coder:1.5b
   ```
3. Clone this repository and open its folder.
4. Run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
   ```
5. Start NOVA:
   ```powershell
   python .\app.py
   ```

## Safety
NOVA is intentionally restricted to the selected workspace for file operations. It never silently executes terminal commands. Review proposed changes before applying them. Do not grant administrator privileges to NOVA.

## Roadmap
1. Local Ollama chat and workspace tools.
2. Multi-step task planning and verification.
3. Browser automation.
4. Optional Windows UI automation with explicit user approval.
5. Packaging as a Windows executable.

This is an early MVP, not a full autonomous replacement for Codex.
