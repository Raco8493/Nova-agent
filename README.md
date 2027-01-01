# NEXORA Desktop Agent

A local-first Windows AI desktop assistant powered by Ollama, with optional cloud models and connected developer tools.

## Features
- Chat-style desktop UI with a workspace browser and model selector.
- Local model chat through Ollama; optional Groq cloud models.
- Secure API credential storage through the operating-system credential store.
- Bounded coding-agent loop for listing, reading and proposing workspace file changes.
- File writes require explicit approval and workspace paths are checked.
- GitHub device sign-in and approved file uploads to a configured repository.
- Gmail desktop OAuth and email sending with a confirmation prompt.
- Detect, locate and launch Blender and Roblox Studio, including opening supported project files.
- Visible Computer Use mode with screenshot understanding and per-action approval.
- Windows executable builds through GitHub Actions.

## Requirements
- Windows 10/11
- Python 3.10+
- Ollama for local models (optional if using a configured cloud provider)

## Setup
1. Install Python 3.10+.
2. Install Ollama if you want local models, then run `ollama pull qwen2.5-coder:1.5b`.
3. Clone this repository.
4. Run `powershell -ExecutionPolicy Bypass -File .\\scripts\\setup.ps1`.
5. Start the app with `python .\\app.py`.

## Computer Use
Open **Computer Use** in the sidebar and describe a desktop task. If you have connected a Groq key, choose `groq:qwen/qwen3.8-27b` for image understanding; it supports image inputs. Otherwise install the local vision model with `ollama pull qwen2.5vl:3b` and choose `qwen2.5vl:3b`. NEXORA captures the visible screen for that task and asks for approval before each click, double-click, right-click, keystroke, scroll, or text entry. It supports common navigation shortcuts and up to 20 approved steps per task. You can stop at any time; closing the Computer Use window also stops the task, and moving the mouse to the top-left corner triggers PyAutoGUI's emergency stop.

Computer Use is deliberately limited: no terminal or shell, no arbitrary commands, no administrator prompts, no hidden/background control, and no automated password, payment, banking, recovery-code, security-setting, or account-deletion workflows. Do not use it on pages containing passwords or financial details. Screen images are sent to the selected model for analysis.

## Connect GitHub
1. In NEXORA → Integrations → GitHub, choose **Create / manage OAuth App** to open GitHub's Developer settings.
2. Create an OAuth App for NEXORA and enable **Device Flow**.
3. Copy the app's Client ID into NEXORA. This is a one-time setup; ChatGPT's connected GitHub session is separate and its access token cannot be reused by another app.
4. Choose **Connect GitHub**. NEXORA opens GitHub's official authorization page and displays a one-time code.
5. Approve NEXORA on GitHub, then choose your target repository from the list NEXORA loads.
6. Select a workspace file and choose **Push selected file**. NEXORA asks for confirmation before creating a commit.

The OAuth flow requests `repo` for private-repository support and `offline_access` for refreshable, expiring sessions. The `repo` permission is broad: selecting one default repository does not limit the token to that repository. Only authorize an app you trust. A GitHub App with per-repository installation permissions would provide narrower access.

## Connect Gmail
1. Open Google Cloud Console and create or select a project.
2. Enable the Gmail API.
3. Configure the OAuth consent screen and add your Google account as a test user if the app is in testing.
4. Create an OAuth client ID of type **Desktop app**.
5. Download its JSON file and choose it in NEXORA → Integrations → Gmail.
6. Sign in in the browser window and approve the Gmail send permission.
7. Use **Compose email**. NEXORA shows the recipient and subject and asks for confirmation before sending.

The Gmail integration requests the send scope only, in addition to basic identity scopes. Google may require app verification before broad public distribution.

## Blender and Roblox Studio
Open **Integrations**:
- If an app is detected automatically, choose **Launch**.
- If it is installed elsewhere, use **Locate** and select its Windows executable.
- Use **Open project** to select a `.blend`, `.rbxl` or `.rbxlx` project file.

NEXORA does not automate actions inside those applications; it opens the app or project.

## Windows SmartScreen and signing
GitHub Actions builds `NEXORA.exe`. If a legitimate publisher PFX certificate is configured in repository Actions secrets as `WINDOWS_CERTIFICATE_BASE64` and `WINDOWS_CERTIFICATE_PASSWORD`, the workflow signs the executable with Authenticode and a timestamp. Without those secrets, the artifact is unsigned.

Signing does not guarantee that SmartScreen warnings disappear immediately. SmartScreen reputation is determined by Microsoft. Do not disable Defender or bypass its checks. For wider distribution, use a trusted code-signing certificate and consider Microsoft Store distribution.

## Tests
Run:
```powershell
python -m compileall -q app.py nova tests
python -m unittest discover -s tests -v
```

## Security notes
- OAuth tokens are stored using the operating-system credential store, not in the repository.
- Never commit OAuth credential JSON files, certificates, passwords or API keys.
- GitHub uploads and Gmail sends require explicit user confirmation.
- NEXORA's local coding tools remain scoped to the selected workspace and do not expose an unrestricted shell or administrator access.
