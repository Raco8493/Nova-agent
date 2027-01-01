"""Secure account integrations for the NEXORA desktop app.

OAuth tokens are stored in the operating-system credential store (keyring), never
in the repository or the app's JSON settings file.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import time
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote

import requests

try:
    import keyring
except ImportError:  # pragma: no cover - surfaced as a friendly setup error
    keyring = None

SERVICE = "NEXORA-Agent"
GITHUB_ACCESS_KEY = "github-access-token"
GITHUB_REFRESH_KEY = "github-refresh-token"
GMAIL_CREDENTIALS_KEY = "gmail-oauth-credentials"
GMAIL_SCOPES = [
    "openid",
    "email",
    "https://www.googleapis.com/auth/gmail.send",
]
GITHUB_API = "https://api.github.com"
GITHUB_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "NEXORA-Desktop",
}


class IntegrationError(RuntimeError):
    """A safe, user-readable integration error."""


class IntegrationManager:
    def __init__(self, settings_path=None):
        self.settings_path = Path(settings_path or (Path.home() / ".nexora" / "integrations.json"))
        self.settings = self._load_settings()

    def _load_settings(self):
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_settings(self):
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.settings_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        os.replace(temporary, self.settings_path)

    def get_setting(self, name, default=None):
        return self.settings.get(name, default)

    def set_setting(self, name, value):
        self.settings[name] = value
        self._save_settings()

    def _get_secret(self, name):
        if keyring is None:
            raise IntegrationError("Secure credential storage is unavailable. Reinstall NEXORA with keyring support.")
        try:
            return keyring.get_password(SERVICE, name)
        except Exception as exc:
            raise IntegrationError("Windows Credential Manager could not be accessed.") from exc

    def _set_secret(self, name, value):
        if keyring is None:
            raise IntegrationError("Secure credential storage is unavailable. Reinstall NEXORA with keyring support.")
        try:
            keyring.set_password(SERVICE, name, value)
            if keyring.get_password(SERVICE, name) != value:
                raise IntegrationError("The credential could not be verified after saving.")
        except IntegrationError:
            raise
        except Exception as exc:
            raise IntegrationError("Windows Credential Manager could not save the credential.") from exc

    def _delete_secret(self, name):
        if keyring is None:
            raise IntegrationError("Secure credential storage is unavailable.")
        try:
            keyring.delete_password(SERVICE, name)
        except Exception:
            pass

    # ------------------------------- GitHub ---------------------------------
    def begin_github_device_flow(self, client_id):
        client_id = str(client_id or "").strip()
        if not client_id:
            raise IntegrationError("Enter the GitHub OAuth App Client ID first.")
        self.set_setting("github_client_id", client_id)
        try:
            response = requests.post(
                "https://github.com/login/device/code",
                data={
                    "client_id": client_id,
                    "scope": "repo read:user offline_access",
                },
                headers={"Accept": "application/json"},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            raise IntegrationError("Could not start GitHub sign-in. Check your internet connection and Client ID.") from exc
        if not payload.get("device_code") or not payload.get("user_code"):
            description = payload.get("error_description") or payload.get("error") or "GitHub returned an incomplete response."
            raise IntegrationError(description)
        return payload

    def complete_github_device_flow(self, flow):
        client_id = self.get_setting("github_client_id", "")
        device_code = flow["device_code"]
        interval = max(5, int(flow.get("interval", 5)))
        deadline = time.monotonic() + int(flow.get("expires_in", 900))
        while time.monotonic() < deadline:
            time.sleep(interval)
            try:
                response = requests.post(
                    "https://github.com/login/oauth/access_token",
                    data={
                        "client_id": client_id,
                        "device_code": device_code,
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    },
                    headers={"Accept": "application/json"},
                    timeout=20,
                )
                response.raise_for_status()
                payload = response.json()
            except requests.RequestException as exc:
                raise IntegrationError("GitHub sign-in could not be completed. Please try again.") from exc

            if payload.get("access_token"):
                self._set_secret(GITHUB_ACCESS_KEY, payload["access_token"])
                if payload.get("refresh_token"):
                    self._set_secret(GITHUB_REFRESH_KEY, payload["refresh_token"])
                    self.set_setting("github_expires_at", time.time() + int(payload.get("expires_in", 28800)))
                else:
                    self.set_setting("github_expires_at", None)
                return self.github_user()

            error = payload.get("error", "")
            if error == "authorization_pending":
                continue
            if error == "slow_down":
                interval += 5
                continue
            if error == "access_denied":
                raise IntegrationError("GitHub authorization was declined.")
            if error == "expired_token":
                raise IntegrationError("The GitHub verification code expired. Start sign-in again.")
            raise IntegrationError(payload.get("error_description") or f"GitHub authorization failed: {error or 'unknown error'}")
        raise IntegrationError("The GitHub verification code expired. Start sign-in again.")

    def _github_access_token(self):
        token = self._get_secret(GITHUB_ACCESS_KEY)
        if not token:
            raise IntegrationError("Connect GitHub in Integrations before using GitHub actions.")
        expires_at = self.get_setting("github_expires_at")
        refresh_token = self._get_secret(GITHUB_REFRESH_KEY)
        if expires_at and refresh_token and time.time() >= float(expires_at) - 90:
            client_id = self.get_setting("github_client_id", "")
            try:
                response = requests.post(
                    "https://github.com/login/oauth/access_token",
                    data={
                        "client_id": client_id,
                        "grant_type": "refresh_token",
                        "refresh_token": refresh_token,
                    },
                    headers={"Accept": "application/json"},
                    timeout=20,
                )
                response.raise_for_status()
                payload = response.json()
            except requests.RequestException as exc:
                raise IntegrationError("GitHub session refresh failed. Reconnect GitHub in Integrations.") from exc
            if not payload.get("access_token"):
                raise IntegrationError("GitHub session expired. Reconnect GitHub in Integrations.")
            token = payload["access_token"]
            self._set_secret(GITHUB_ACCESS_KEY, token)
            if payload.get("refresh_token"):
                self._set_secret(GITHUB_REFRESH_KEY, payload["refresh_token"])
            self.set_setting("github_expires_at", time.time() + int(payload.get("expires_in", 28800)))
        return token

    def _github_request(self, method, path, **kwargs):
        headers = dict(GITHUB_HEADERS)
        headers["Authorization"] = "Bearer " + self._github_access_token()
        headers.update(kwargs.pop("headers", {}))
        try:
            response = requests.request(
                method, GITHUB_API + path, headers=headers, timeout=30, **kwargs
            )
            if response.status_code == 401:
                raise IntegrationError("GitHub rejected the saved session. Reconnect GitHub in Integrations.")
            if not response.ok:
                try:
                    details = response.json().get("message", "")
                except ValueError:
                    details = ""
                raise IntegrationError(f"GitHub returned HTTP {response.status_code}. {details}".strip())
            if response.status_code == 204:
                return {}
            return response.json()
        except requests.RequestException as exc:
            raise IntegrationError("GitHub request failed. Check your internet connection.") from exc

    def github_user(self):
        return self._github_request("GET", "/user")

    def github_repositories(self):
        return self._github_request(
            "GET", "/user/repos",
            params={"sort": "updated", "per_page": 100, "visibility": "all"},
        )

    @staticmethod
    def validate_github_path(path):
        normalized = str(path or "").replace("\\", "/").strip()
        parts = normalized.split("/")
        if (
            not normalized
            or normalized.startswith("/")
            or re.match(r"^[A-Za-z]:", normalized)
            or any(part in ("", ".", "..") for part in parts)
            or "\x00" in normalized
        ):
            raise IntegrationError("GitHub file path must be a safe repository-relative path.")
        return normalized

    def github_target_repo(self):
        repo = str(self.get_setting("github_target_repo", "")).strip()
        parts = repo.split("/")
        if (
            not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
            or any(part in (".", "..") for part in parts)
        ):
            raise IntegrationError("Set a valid target repository (owner/repository) in Integrations first.")
        return repo

    def push_github_file(self, path, content, message="Update from NEXORA"):
        repo = self.github_target_repo()
        path = self.validate_github_path(path)
        if not isinstance(content, str) or len(content.encode("utf-8")) > 100_000:
            raise IntegrationError("GitHub file content must be text and no larger than 100 KB.")
        encoded_repo = quote(repo, safe="/")
        metadata = self._github_request("GET", "/repos/" + encoded_repo)
        branch = metadata.get("default_branch") or "main"
        encoded_path = quote(path, safe="/")
        current = None
        try:
            current = self._github_request(
                "GET", f"/repos/{encoded_repo}/contents/{encoded_path}",
                params={"ref": branch},
            )
        except IntegrationError as exc:
            if "HTTP 404" not in str(exc):
                raise
        payload = {
            "message": str(message or "Update from NEXORA")[:120],
            "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
            "branch": branch,
        }
        if isinstance(current, dict) and current.get("sha"):
            payload["sha"] = current["sha"]
        result = self._github_request(
            "PUT", f"/repos/{encoded_repo}/contents/{encoded_path}", json=payload,
        )
        return {
            "repo": repo,
            "path": path,
            "branch": branch,
            "url": result.get("content", {}).get("html_url", ""),
            "commit": result.get("commit", {}).get("html_url", ""),
        }

    def disconnect_github(self):
        self._delete_secret(GITHUB_ACCESS_KEY)
        self._delete_secret(GITHUB_REFRESH_KEY)
        self.set_setting("github_expires_at", None)

    # -------------------------------- Gmail ---------------------------------
    def connect_gmail(self, credentials_path):
        path = Path(credentials_path).expanduser()
        if not path.is_file():
            raise IntegrationError("Choose the OAuth credentials JSON downloaded from Google Cloud.")
        try:
            from google_auth_oauthlib.flow import InstalledAppFlow
            flow = InstalledAppFlow.from_client_secrets_file(str(path), GMAIL_SCOPES)
            credentials = flow.run_local_server(
                host="127.0.0.1",
                port=0,
                open_browser=True,
                prompt="consent",
                authorization_prompt_message="Opening your browser for Google sign-in…",
                success_message="NEXORA is connected. You can close this browser tab.",
            )
            self._set_secret(GMAIL_CREDENTIALS_KEY, credentials.to_json())
            self.set_setting("gmail_credentials_path", str(path))
            return True
        except ImportError as exc:
            raise IntegrationError("Google OAuth libraries are missing. Run the NEXORA setup script again.") from exc
        except IntegrationError:
            raise
        except Exception as exc:
            raise IntegrationError(f"Google sign-in failed: {exc}") from exc

    def _gmail_credentials(self):
        serialized = self._get_secret(GMAIL_CREDENTIALS_KEY)
        if not serialized:
            raise IntegrationError("Connect Gmail in Integrations before using email actions.")
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            credentials = Credentials.from_authorized_user_info(
                json.loads(serialized), scopes=GMAIL_SCOPES
            )
            if credentials.expired and credentials.refresh_token:
                credentials.refresh(Request())
                self._set_secret(GMAIL_CREDENTIALS_KEY, credentials.to_json())
            if not credentials.valid:
                raise IntegrationError("Your Google session expired. Reconnect Gmail in Integrations.")
            return credentials
        except ImportError as exc:
            raise IntegrationError("Google OAuth libraries are missing. Run the NEXORA setup script again.") from exc
        except IntegrationError:
            raise
        except Exception as exc:
            raise IntegrationError("Could not refresh your Google session. Reconnect Gmail in Integrations.") from exc

    def send_email(self, recipient, subject, body):
        recipient = str(recipient or "").strip()
        subject = str(subject or "").strip()
        body = str(body or "")
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", recipient):
            raise IntegrationError("The email recipient address is invalid.")
        if not subject:
            raise IntegrationError("Email subject cannot be empty.")
        if len(body) > 100_000:
            raise IntegrationError("Email body is too long.")
        try:
            from googleapiclient.discovery import build
            message = EmailMessage()
            message["To"] = recipient
            message["Subject"] = subject
            message.set_content(body)
            raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
            service = build(
                "gmail", "v1", credentials=self._gmail_credentials(),
                cache_discovery=False,
            )
            sent = service.users().messages().send(
                userId="me", body={"raw": raw}
            ).execute()
            return {"id": sent.get("id"), "thread_id": sent.get("threadId")}
        except ImportError as exc:
            raise IntegrationError("Gmail API library is missing. Run the NEXORA setup script again.") from exc
        except IntegrationError:
            raise
        except Exception as exc:
            raise IntegrationError(f"Gmail could not send the message: {exc}") from exc

    def disconnect_gmail(self):
        self._delete_secret(GMAIL_CREDENTIALS_KEY)

    # ---------------------------- Desktop apps -----------------------------
    def _app_candidates(self, app_name):
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        program_files = Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
        program_files_x86 = Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
        if app_name == "blender":
            return (
                ([shutil.which("blender")] if shutil.which("blender") else [])
                + list((program_files / "Blender Foundation").glob("Blender */blender.exe"))
                + list((program_files_x86 / "Blender Foundation").glob("Blender */blender.exe"))
            )
        if app_name == "roblox_studio":
            return list((local / "Roblox" / "Versions").glob("version-*/RobloxStudioBeta.exe"))
        raise IntegrationError("Unsupported desktop application.")

    def app_path(self, app_name):
        configured = self.get_setting(app_name + "_path")
        candidates = [Path(configured)] if configured else []
        candidates.extend(self._app_candidates(app_name))
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return str(candidate.resolve())
            except OSError:
                continue
        return None

    def set_app_path(self, app_name, path):
        if app_name not in ("blender", "roblox_studio"):
            raise IntegrationError("Unsupported desktop application.")
        executable = Path(path).expanduser().resolve()
        if not executable.is_file() or executable.suffix.lower() != ".exe":
            raise IntegrationError("Choose the application's Windows .exe file.")
        self.set_setting(app_name + "_path", str(executable))

    def launch_app(self, app_name, project_path=None):
        executable = self.app_path(app_name)
        if not executable:
            raise IntegrationError(f"{app_name.replace('_', ' ').title()} was not found. Use Locate to choose its .exe file.")
        arguments = [executable]
        if project_path:
            project = Path(project_path).expanduser().resolve()
            if not project.is_file():
                raise IntegrationError("The selected project file does not exist.")
            allowed = {".blend"} if app_name == "blender" else {".rbxl", ".rbxlx"}
            if project.suffix.lower() not in allowed:
                raise IntegrationError("Choose a .blend file for Blender or a .rbxl/.rbxlx file for Roblox Studio.")
            arguments.append(str(project))
        try:
            subprocess.Popen(arguments, shell=False)
        except OSError as exc:
            raise IntegrationError(f"Could not start {app_name.replace('_', ' ').title()}: {exc}") from exc
        return executable
