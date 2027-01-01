import unittest

from nova.computer_use import (
    ComputerUseError,
    validate_action,
    scale_to_screen,
    parse_plan,
)


class ComputerUseTests(unittest.TestCase):
    def test_click_must_be_inside_visible_screenshot(self):
        self.assertEqual(
            validate_action({"type": "click", "x": 20, "y": 30}, 100, 100),
            {"type": "click", "x": 20, "y": 30},
        )
        for action in (
            {"type": "click", "x": -1, "y": 5},
            {"type": "click", "x": 100, "y": 5},
            {"type": "click", "x": 1.2, "y": 5},
        ):
            with self.subTest(action=action):
                with self.assertRaises(ComputerUseError):
                    validate_action(action, 100, 100)

    def test_only_allowlisted_shortcuts_are_accepted(self):
        self.assertEqual(
            validate_action({"type": "press", "key": "ctrl+l"}, 100, 100)["key"],
            "ctrl+l",
        )
        for key in ("win+r", "ctrl+alt+delete", "f12", "alt+f4"):
            with self.subTest(key=key):
                with self.assertRaises(ComputerUseError):
                    validate_action({"type": "press", "key": key}, 100, 100)

    def test_click_supports_right_click_and_double_click(self):
        self.assertEqual(
            validate_action(
                {"type": "click", "x": 20, "y": 30, "button": "right"},
                100, 100,
            ),
            {"type": "click", "x": 20, "y": 30, "button": "right"},
        )
        self.assertEqual(
            validate_action(
                {"type": "click", "x": 20, "y": 30, "clicks": 2},
                100, 100,
            ),
            {"type": "click", "x": 20, "y": 30, "clicks": 2},
        )
        for action in (
            {"type": "click", "x": 20, "y": 30, "button": "middle"},
            {"type": "click", "x": 20, "y": 30, "clicks": 3},
            {"type": "click", "x": 20, "y": 30, "button": "right", "clicks": 2},
        ):
            with self.subTest(action=action):
                with self.assertRaises(ComputerUseError):
                    validate_action(action, 100, 100)

    def test_navigation_shortcuts_are_allowlisted_but_system_run_is_not(self):
        for key in ("ctrl+a", "ctrl+f", "ctrl+s", "win+e", "win+d", "f5", "alt+left"):
            with self.subTest(key=key):
                self.assertEqual(
                    validate_action({"type": "press", "key": key}, 100, 100)["key"],
                    key,
                )
        for key in ("win+r", "ctrl+alt+delete", "alt+f4", "powershell"):
            with self.subTest(key=key):
                with self.assertRaises(ComputerUseError):
                    validate_action({"type": "press", "key": key}, 100, 100)

    def test_text_and_scroll_are_bounded(self):
        self.assertEqual(
            validate_action({"type": "type", "text": "hello"}, 100, 100)["text"],
            "hello",
        )
        for action in (
            {"type": "type", "text": "x" * 601},
            {"type": "scroll", "amount": 6},
            {"type": "scroll", "amount": 1, "x": 100, "y": 1},
        ):
            with self.subTest(action=action):
                with self.assertRaises(ComputerUseError):
                    validate_action(action, 100, 100)

    def test_screenshot_coordinates_scale_to_desktop(self):
        screen = {
            "width": 640, "height": 360,
            "screen_width": 1920, "screen_height": 1080,
        }
        action = validate_action({"type": "click", "x": 320, "y": 180}, 640, 360)
        self.assertEqual(
            scale_to_screen(action, screen),
            {"type": "click", "x": 960, "y": 540},
        )

    def test_plan_must_be_json_with_actions(self):
        parsed = parse_plan('{"message":"ready","done":true,"actions":[]}')
        self.assertTrue(parsed["done"])
        with self.assertRaises(ComputerUseError):
            parse_plan("not json")


if __name__ == "__main__":
    unittest.main()
