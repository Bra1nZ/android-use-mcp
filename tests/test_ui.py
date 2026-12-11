from __future__ import annotations

import unittest

from android_use.ui import build_snapshot, find_by_ref, find_by_text

FIXTURE = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout"
        package="com.example" content-desc="" checkable="false" checked="false"
        clickable="false" enabled="true" focusable="false" focused="false"
        scrollable="false" long-clickable="false" password="false" selected="false"
        bounds="[0,0][1080,2400]">
    <node index="0" text="" resource-id="" class="android.widget.LinearLayout"
          package="com.example" content-desc="" checkable="false" checked="false"
          clickable="true" enabled="true" focusable="false" focused="false"
          scrollable="false" long-clickable="false" password="false" selected="false"
          bounds="[0,100][1080,300]">
      <node index="0" text="Sign in" resource-id="com.example:id/sign_in"
            class="android.widget.TextView" package="com.example" content-desc=""
            checkable="false" checked="false" clickable="false" enabled="true"
            focusable="false" focused="false" scrollable="false" long-clickable="false"
            password="false" selected="false" bounds="[40,150][300,250]" />
    </node>
    <node index="1" text="" resource-id="com.example:id/email"
          class="android.widget.EditText" package="com.example" content-desc=""
          checkable="false" checked="false" clickable="true" enabled="true"
          focusable="true" focused="false" scrollable="false" long-clickable="false"
          password="false" selected="false" bounds="[0,300][1080,420]" />
    <node index="2" text="Hidden" resource-id="" class="android.widget.TextView"
          package="com.example" content-desc="" checkable="false" checked="false"
          clickable="false" enabled="false" focusable="false" focused="false"
          scrollable="false" long-clickable="false" password="false" selected="false"
          bounds="[0,400][100,500]" />
    <node index="3" text="" resource-id="" class="androidx.recyclerview.widget.RecyclerView"
          package="com.example" content-desc="" checkable="false" checked="false"
          clickable="false" enabled="true" focusable="false" focused="false"
          scrollable="true" long-clickable="false" password="false" selected="false"
          bounds="[0,500][1080,2000]" />
    <node index="4" text="Email" resource-id="" class="android.widget.EditText"
          package="com.example" content-desc="" checkable="false" checked="false"
          clickable="true" enabled="true" focusable="true" focused="false"
          scrollable="false" long-clickable="false" password="false" selected="false"
          bounds="[0,600][1080,700]" />
  </node>
</hierarchy>
"""


class SnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.snapshot = build_snapshot(FIXTURE)

    def test_screen_and_rotation(self) -> None:
        self.assertEqual(self.snapshot["screen"], [1080, 2400])
        self.assertEqual(self.snapshot["rotation"], 0)
        self.assertEqual(self.snapshot["package"], "com.example")

    def test_element_count_and_refs(self) -> None:
        self.assertEqual(self.snapshot["element_count"], 6)
        self.assertEqual(self.snapshot["elements"][0]["ref"], "e1")
        self.assertEqual(find_by_ref(self.snapshot, "e2")["text"], "Sign in")

    def test_child_uses_clickable_parent_tap_point(self) -> None:
        row = find_by_ref(self.snapshot, "e2")
        self.assertFalse(row["clickable"])
        self.assertEqual(row["tap"], [540, 200])
        self.assertEqual(row["tap_from"], "parent")

    def test_editable_and_disabled_flags(self) -> None:
        email = find_by_ref(self.snapshot, "e3")
        self.assertTrue(email["editable"])
        hidden = find_by_ref(self.snapshot, "e4")
        self.assertFalse(hidden["enabled"])

    def test_scrollable(self) -> None:
        row = find_by_ref(self.snapshot, "e5")
        self.assertTrue(row["scrollable"])

    def test_text_lookup(self) -> None:
        self.assertEqual(find_by_text(self.snapshot, "Sign in")[0]["ref"], "e2")
        self.assertEqual(find_by_text(self.snapshot, "sign")[0]["ref"], "e2")
        self.assertEqual(find_by_text(self.snapshot, "ign")[0]["ref"], "e2")

    def test_truncation(self) -> None:
        snapshot = build_snapshot(FIXTURE, max_elements=2)
        self.assertEqual(snapshot["returned_count"], 2)
        self.assertTrue(snapshot["truncated"])


if __name__ == "__main__":
    unittest.main()
