"""Visible, approval-gated desktop interaction for NEXORA.

This module intentionally exposes only basic UI actions. It has no shell,
PowerShell, arbitrary process, filesystem, admin, or background-control API.
"""
import base64
import io
import json
import re
import threading
import time

from PIL import Image

pyautogui = None


class ComputerUseError(RuntimeError):
    pass


MAX_ACTIONS = 6
MAX_TEXT_LENGTH = 600
ALLOWED_KEYS = {
    "enter", "esc", "tab", "space", "backspace", "delete",
    "up", "down", "left", "right", "home", "end",
    "pageup", "pagedown", "f5", "f6",
    "ctrl+l", "ctrl+t", "ctrl+w", "ctrl+a", "ctrl+f",
    "ctrl+s", "ctrl+o", "ctrl+z", "ctrl+y",
    "ctrl+tab", "ctrl+shift+tab", "alt+tab", "alt+left",
    "alt+right", "win+e", "win+d",
}


def _desktop():
    global pyautogui
    if pyautogui is None:
        try:
            import pyautogui as desktop_gui
            pyautogui = desktop_gui
        except Exception as exc:
            raise ComputerUseError(
                "Computer Use needs a supported interactive desktop session and pyautogui. "
                "Reinstall NEXORA using the latest setup."
            ) from exc
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.25
    return pyautogui


def capture_screen(max_width=1280):
    gui = _desktop()
    try:
        shot = gui.screenshot()
        original_size = shot.size
        if shot.width > max_width:
            height = max(1, round(shot.height * max_width / shot.width))
            shot = shot.resize((max_width, height), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        shot.save(buffer, format="JPEG", quality=78, optimize=True)
        return {
            "mime": "image/jpeg",
            "data": base64.b64encode(buffer.getvalue()).decode("ascii"),
            "width": shot.width,
            "height": shot.height,
            "screen_width": original_size[0],
            "screen_height": original_size[1],
        }
    except Exception as exc:
        raise ComputerUseError(f"Could not capture the screen: {exc}") from exc


def parse_plan(raw):
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[:-3].strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ComputerUseError("The vision model did not return valid JSON.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("actions", []), list):
        raise ComputerUseError("The computer-use plan is invalid.")
    return {
        "message": str(data.get("message", ""))[:1000],
        "actions": data.get("actions", [])[:MAX_ACTIONS],
        "done": bool(data.get("done", False)),
    }


def validate_action(action, screen_width, screen_height):
    if not isinstance(action, dict):
        raise ComputerUseError("Invalid desktop action.")
    kind = action.get("type")
    if kind == "click":
        x, y = action.get("x"), action.get("y")
        if type(x) is not int or type(y) is not int:
            raise ComputerUseError("Click coordinates must be whole numbers.")
        if not (0 <= x < screen_width and 0 <= y < screen_height):
            raise ComputerUseError("Click is outside the visible screen.")
        button = action.get("button", "left")
        clicks = action.get("clicks", 1)
        if button not in ("left", "right"):
            raise ComputerUseError("Only left-click and right-click are available.")
        if type(clicks) is not int or clicks not in (1, 2):
            raise ComputerUseError("Click count must be one or two.")
        if button == "right" and clicks != 1:
            raise ComputerUseError("Right-click can only be performed once.")
        result = {"type": "click", "x": x, "y": y}
        if button != "left":
            result["button"] = button
        if clicks != 1:
            result["clicks"] = clicks
        return result
    if kind == "type":
        value = action.get("text")
        if not isinstance(value, str) or not value or len(value) > MAX_TEXT_LENGTH:
            raise ComputerUseError("Text entry must contain 1–600 characters.")
        if any(ord(char) < 32 and char not in "\n\t" for char in value):
            raise ComputerUseError("Text contains unsupported control characters.")
        return {"type": "type", "text": value}
    if kind == "press":
        key = str(action.get("key", "")).lower().replace(" ", "")
        if key not in ALLOWED_KEYS:
            raise ComputerUseError("That keyboard shortcut is not on the safe allowlist.")
        return {"type": "press", "key": key}
    if kind == "scroll":
        amount = action.get("amount")
        if not isinstance(amount, int) or not -5 <= amount <= 5 or amount == 0:
            raise ComputerUseError("Scroll amount must be between -5 and 5.")
        x, y = action.get("x"), action.get("y")
        if x is None:
            x = screen_width // 2
        if y is None:
            y = screen_height // 2
        if not isinstance(x, int) or not isinstance(y, int) or not (0 <= x < screen_width and 0 <= y < screen_height):
            raise ComputerUseError("Scroll position is outside the visible screen.")
        return {"type": "scroll", "amount": amount, "x": x, "y": y}
    if kind == "wait":
        seconds = action.get("seconds", 1)
        if not isinstance(seconds, (int, float)) or not 0 <= seconds <= 3:
            raise ComputerUseError("Wait must be between 0 and 3 seconds.")
        return {"type": "wait", "seconds": float(seconds)}
    if kind == "finish":
        return {"type": "finish"}
    raise ComputerUseError("Unsupported computer action.")


def scale_to_screen(action, screen):
    """Convert screenshot-image coordinates to original desktop coordinates."""
    result = dict(action)
    scale_x = screen["screen_width"] / screen["width"]
    scale_y = screen["screen_height"] / screen["height"]
    if result["type"] in ("click", "scroll"):
        result["x"] = min(screen["screen_width"] - 1, round(result["x"] * scale_x))
        result["y"] = min(screen["screen_height"] - 1, round(result["y"] * scale_y))
    return result


def action_description(action):
    kind = action["type"]
    if kind == "click":
        button = action.get("button", "left")
        clicks = action.get("clicks", 1)
        if button == "right":
            verb = "Right-click"
        elif clicks == 2:
            verb = "Double-click"
        else:
            verb = "Click"
        return f"{verb} at screen position ({action['x']}, {action['y']})"
    if kind == "type":
        preview = action["text"].replace("\n", " ")[:100]
        return f"Type text: {preview!r}"
    if kind == "press":
        return f"Press {action['key']}"
    if kind == "scroll":
        return f"Scroll {action['amount']} units"
    if kind == "wait":
        return f"Wait {action['seconds']:g} seconds"
    return "Finish the task"


def perform_action(action, stop_event=None):
    if stop_event is not None and stop_event.is_set():
        raise ComputerUseError("Computer Use was stopped.")
    gui = _desktop()
    try:
        if action["type"] == "click":
            gui.click(
                action["x"], action["y"],
                clicks=action.get("clicks", 1),
                button=action.get("button", "left"),
            )
        elif action["type"] == "type":
            gui.write(action["text"], interval=0.015)
        elif action["type"] == "press":
            if "+" in action["key"]:
                gui.hotkey(*action["key"].split("+"))
            else:
                gui.press(action["key"])
        elif action["type"] == "scroll":
            gui.moveTo(action["x"], action["y"], duration=0.1)
            gui.scroll(action["amount"])
        elif action["type"] == "wait":
            if stop_event is not None and stop_event.wait(action["seconds"]):
                raise ComputerUseError("Computer Use was stopped.")
            if stop_event is None:
                time.sleep(action["seconds"])
        elif action["type"] != "finish":
            raise ComputerUseError("Unsupported desktop action.")
    except ComputerUseError:
        raise
    except Exception as exc:
        raise ComputerUseError(
            "Desktop action failed. Move the mouse to the top-left corner to trigger the emergency stop."
        ) from exc


def build_messages(task, screen):
    return [
        {
            "role": "system",
            "content": (
                "You are NEXORA Computer Use, a visible desktop assistant. "
                "You receive a screenshot and a user's task. Return ONLY one JSON object "
                "with keys message, done, actions. Example: "
                '{"message":"I can see the browser","done":false,"actions":[{"type":"click","x":500,"y":300}]} . '
                "Allowed actions: click with integer x,y and optional button=left/right and clicks=1/2; "
                "type with text up to 600 chars; press with one of enter, esc, tab, space, backspace, "
                "delete, up, down, left, right, home, end, pageup, pagedown, f5, f6, ctrl+l, ctrl+t, "
                "ctrl+w, ctrl+a, ctrl+f, ctrl+s, ctrl+o, ctrl+z, ctrl+y, ctrl+tab, ctrl+shift+tab, "
                "alt+tab, alt+left, alt+right, win+e, win+d; "
                "scroll with amount -5..5 and optional x,y; wait with seconds 0..3; finish. "
                "Use the screenshot dimensions stated in the user message. Coordinates refer to the "
                "original screen pixels. Do not invent screen content. Never request or type passwords, "
                "payment details, recovery codes, or secrets. Do not operate security settings, "
                "security prompts, financial transactions, account deletion, or admin/elevation prompts. "
                "Do not open terminals, shells, developer consoles, command runners, or system settings. "
                "If a task requires any prohibited action, explain that and finish. "
                "Take at most one or two simple UI actions per round. "
                "The user must approve each action before it is executed."
            ),
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": (
                        f"Task: {task}\nScreen dimensions: {screen['width']} x {screen['height']} pixels. "
                        "Inspect the screenshot, then propose the next safe action. "
                        "If complete, return done=true and no actions."
                    ),
                },
                {
                    "type": "image_url",
                    "image_url": {"url": "data:" + screen["mime"] + ";base64," + screen["data"]},
                },
            ],
        },
    ]
