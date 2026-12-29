import sys
import unittest
from unittest.mock import patch

import mcsm as m


class Tests(unittest.TestCase):
    def test_path(self):
        self.assertEqual(m.safe("dir/file"), "/dir/file")
        for s in ["../bad", "/dir/../bad", "", r"a\b"]:
            with self.assertRaises(m.Error):
                m.safe(s)

    def test_origin(self):
        self.assertEqual(
            m.origin("https://panel.example.com/"), "https://panel.example.com"
        )
        for u in [
            "http://example.com",
            "https://user@example.com",
            "https://example.com/path",
            "https://example.com?q=1",
        ]:
            with self.assertRaises(m.Error):
                m.origin(u)

    def test_node_pin(self):
        with patch.object(m, "config", {"nodes": {"one": "https://node.example.com"}}):
            self.assertEqual(
                m.endpoint({"daemonId": "one"}), "https://node.example.com"
            )
            with self.assertRaises(m.Error):
                m.endpoint({"daemonId": "two"})

    def test_duplicate_names(self):
        rows = [{"name": "demo", "uuid": i} for i in ["a", "b"]]
        with self.assertRaises(m.Error):
            m.select(rows, "demo")
        self.assertEqual(m.select(rows, "a"), rows[0])

    def test_write_gate(self):
        with (
            patch.object(sys, "argv", ["mcsm", "cmd", "demo", "list"]),
            self.assertRaisesRegex(m.Error, "--yes"),
        ):
            m.main()

    def test_replace(self):
        with (
            patch.object(m.time, "sleep"),
            patch.object(m, "api", side_effect=["old", "old", None, "new"]) as call,
        ):
            self.assertTrue(m.replace_one({}, "/test", "old", "new")["verified"])
            self.assertEqual(call.call_args_list[2].args[2]["text"], "new")

    def test_conflicts(self):
        for reads in [["old old"], ["old", "changed"], ["absent"]]:
            with (
                patch.object(m.time, "sleep"),
                patch.object(m, "api", side_effect=reads) as call,
            ):
                with self.assertRaises(m.Error):
                    m.replace_one({}, "/test", "old", "new")
                self.assertTrue(
                    all("text" not in c.args[2] for c in call.call_args_list)
                )

    def test_listing(self):
        with patch.object(m, "api", return_value={"items": [], "total": 0}) as call:
            self.assertEqual(m.listing({}, "/"), [])
            self.assertEqual(call.call_args.kwargs["file_name"], "")
            self.assertEqual(call.call_args.kwargs["page"], 0)
