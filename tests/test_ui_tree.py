from __future__ import annotations

import unittest

from free_app.device.ui_tree import (
    Bounds,
    UiSnapshot,
    parse_bounds,
    text_matches,
    text_matches_exact,
    text_matches_fuzzy,
)

XML = (
    "<hierarchy>"
    '<node text="签到" resource-id="com.demo:id/sign" class="android.widget.Button" '
    'clickable="true" enabled="true" visible-to-user="true" bounds="[10,20][110,80]" />'
    '<node text="" content-desc="领取奖励" resource-id="com.demo:id/claim" '
    'class="android.widget.Image" clickable="false" enabled="false" '
    'visible-to-user="true" bounds="[0,0][200,40]" />'
    '<node text="隐藏" resource-id="com.demo:id/hidden" class="android.widget.TextView" '
    'clickable="false" enabled="true" visible-to-user="false" bounds="[0,0][10,10]" />'
    '<node text="第一行\n第二行" resource-id="com.demo:id/multi" class="android.widget.TextView" '
    'clickable="false" enabled="true" visible-to-user="true" bounds="[0,50][200,90]" />'
    "</hierarchy>"
)


class BoundsTests(unittest.TestCase):
    def test_bounds_are_parsed_and_centred(self) -> None:
        bounds = parse_bounds("[10,20][110,80]")
        self.assertEqual(bounds, Bounds(10, 20, 110, 80))
        self.assertEqual((bounds.width, bounds.height), (100, 60))
        self.assertEqual(bounds.center, (60, 50))

    def test_malformed_bounds_are_rejected(self) -> None:
        for value in ("", "0,0,10,10", "[0,0][10]", "[a,b][c,d]"):
            with self.subTest(value=value):
                self.assertIsNone(parse_bounds(value))

    def test_negative_extents_are_floored_to_zero(self) -> None:
        self.assertEqual(Bounds(10, 10, 5, 5).width, 0)


class TextMatchTests(unittest.TestCase):
    def test_exact_matching_accepts_whole_label_or_a_single_line(self) -> None:
        self.assertTrue(text_matches_exact("签到", "签到"))
        self.assertFalse(text_matches_exact("每日签到", "签到"))
        self.assertTrue(text_matches_exact("第一行\n第二行", "第二行"))
        self.assertFalse(text_matches_exact("签到", " "))
        self.assertFalse(text_matches_exact("", "签到"))

    def test_fuzzy_matching_supports_substring_and_wildcards(self) -> None:
        self.assertTrue(text_matches_fuzzy("每日签到", "签到"))
        self.assertTrue(text_matches_fuzzy("每日签到", "每日%"))
        self.assertTrue(text_matches_fuzzy("签到A", "签到_"))
        self.assertFalse(text_matches_fuzzy("签到AA", "签到_"))
        self.assertFalse(text_matches_fuzzy("", "%"))

    def test_unknown_match_mode_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "不支持的文本匹配方式"):
            text_matches("a", "a", "bogus")


class SnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.snapshot = UiSnapshot.from_xml(XML)

    def test_nodes_keep_attributes_and_visibility(self) -> None:
        self.assertEqual(len(self.snapshot.nodes), 5)
        self.assertFalse(self.snapshot.nodes[3].visible)
        self.assertEqual(self.snapshot.nodes[2].label, "领取奖励")

    def test_hidden_nodes_are_ignored_by_lookups(self) -> None:
        self.assertIsNone(self.snapshot.find_text("隐藏"))
        self.assertEqual(self.snapshot.count_text_matches(["隐藏"]), 0)

    def test_find_text_and_resource_id_use_visibility(self) -> None:
        self.assertIsNotNone(self.snapshot.find_text("签到"))
        self.assertIsNone(self.snapshot.find_text("  "))
        node = self.snapshot.find_resource_id("com.demo:id/claim")
        self.assertIsNotNone(node)
        self.assertEqual(node.bounds.center, (100, 20))
        self.assertIsNone(self.snapshot.find_resource_id("claim"))

    def test_counts_only_include_visible_matches(self) -> None:
        self.assertEqual(self.snapshot.count_resource_matches("com.demo:id/claim"), 1)
        self.assertEqual(self.snapshot.count_resource_matches("  "), 0)
        self.assertEqual(
            self.snapshot.count_text_matches(["签到", "领取奖励"]), 2
        )
        self.assertEqual(self.snapshot.count_text_matches([]), 0)

    def test_find_any_returns_the_first_requested_hit(self) -> None:
        self.assertEqual(self.snapshot.find_any(["nope", "签到"]).text, "签到")
        self.assertIsNone(self.snapshot.find_any(["nope"]))

    def test_malformed_xml_raises(self) -> None:
        from xml.etree.ElementTree import ParseError

        with self.assertRaises(ParseError):
            UiSnapshot.from_xml("<hierarchy><node")
