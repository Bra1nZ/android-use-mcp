from __future__ import annotations

import unittest

from android_use.adb import AndroidDevice

POWER_AWAKE = """Display Power: state=ON
mWakefulness=Awake
mWakefulnessChanging=false
"""

WINDOW_BOUNCER = """
  mCurrentFocus=Window{340741c u0 Bouncer}
  mFocusedApp=ActivityRecord{f324bf9 u0 com.android.settings/.Settings} t10}
  mShowingDream=false mDreamingLockscreen=true
  isKeyguardShowing=true
"""

WINDOW_APP = """
  mCurrentFocus=Window{9c1f2a3 u0 com.android.settings/com.android.settings.Settings}
  mFocusedApp=ActivityRecord{4d2e1f0 u0 com.android.settings/.Settings} t10}
"""


class FakeDevice(AndroidDevice):
    """An AndroidDevice whose dumpsys output is fixed per test."""

    def __init__(self, power: str, window: str) -> None:
        self.power = power
        self.window = window

    def shell(self, *args, **kwargs) -> str:  # type: ignore[override]
        if args[:2] == ("dumpsys", "power"):
            return self.power
        if args[:2] == ("dumpsys", "window"):
            return self.window
        raise AssertionError(f"unexpected shell call: {args}")


class FocusTests(unittest.TestCase):
    def test_current_window_wins_over_focused_app(self) -> None:
        focus = FakeDevice(POWER_AWAKE, WINDOW_APP).current_focus()
        self.assertEqual(focus["package"], "com.android.settings")
        self.assertEqual(focus["activity"], "com.android.settings.Settings")

    def test_bouncer_keeps_window_name_and_app_behind_it(self) -> None:
        focus = FakeDevice(POWER_AWAKE, WINDOW_BOUNCER).current_focus()
        self.assertEqual(focus["window"], "Bouncer")
        # The app behind the keyguard is still useful context after unlock.
        self.assertEqual(focus["package"], "com.android.settings")

    def test_no_window_information(self) -> None:
        focus = FakeDevice(POWER_AWAKE, "").current_focus()
        self.assertIsNone(focus["package"])
        self.assertIsNone(focus["activity"])


class ScreenStateTests(unittest.TestCase):
    def test_keyguard_is_detected_from_window_manager(self) -> None:
        state = FakeDevice(POWER_AWAKE, WINDOW_BOUNCER).screen_state()
        self.assertTrue(state["awake"])
        self.assertTrue(state["lockscreen"])

    def test_unlocked_app_is_not_a_lock_screen(self) -> None:
        state = FakeDevice(POWER_AWAKE, WINDOW_APP).screen_state()
        self.assertTrue(state["awake"])
        self.assertFalse(state["lockscreen"])

    def test_dozing_screen_is_not_awake(self) -> None:
        power = "mWakefulness=Dozing\n"
        state = FakeDevice(power, "").screen_state()
        self.assertFalse(state["awake"])
        self.assertFalse(state["lockscreen"])

    def test_power_only_keyguard_flag_still_works(self) -> None:
        power = "mWakefulness=Awake\nmDreamingLockscreen=true\n"
        state = FakeDevice(power, "").screen_state()
        self.assertTrue(state["lockscreen"])


if __name__ == "__main__":
    unittest.main()
