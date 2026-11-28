"""`apply_patch` parsing and application, without a container."""

from __future__ import annotations

import unittest

from agentcore.tools.handlers import patch


class ParseTest(unittest.TestCase):
    def test_add_update_delete(self):
        text = """*** Begin Patch
*** Add File: /filesystem/new.py
+one
+two
*** Update File: /filesystem/old.py
@@
 print(1)
-print(2)
+print(3)
*** Delete File: /filesystem/gone.txt
*** End Patch
"""
        ops = patch.parse(text)
        self.assertEqual([op.kind for op in ops], ["add", "update", "delete"])
        self.assertEqual(ops[0].content, ["one", "two"])
        self.assertEqual(ops[1].hunks[0].old, ["print(1)", "print(2)"])
        self.assertEqual(ops[1].hunks[0].new, ["print(1)", "print(3)"])

    def test_requires_envelope(self):
        with self.assertRaises(patch.PatchError):
            patch.parse("print(1)\n")

    def test_requires_end(self):
        with self.assertRaises(patch.PatchError):
            patch.parse("*** Begin Patch\n*** Add File: /a\n+x\n")

    def test_bad_hunk_line(self):
        with self.assertRaises(patch.PatchError):
            patch.parse("*** Begin Patch\n*** Update File: /a\n@@\nprint(1)\n*** End Patch")

    def test_move_is_refused(self):
        with self.assertRaises(patch.PatchError):
            patch.parse(
                "*** Begin Patch\n*** Update File: /a\n*** Move to: /b\n*** End Patch"
            )


class ApplyTest(unittest.TestCase):
    def test_multi_hunk_update(self):
        ops = patch.parse(
            """*** Begin Patch
*** Update File: /filesystem/a.py
@@
 a = 1
-b = 2
+b = 20
@@
-c = 3
+c = 30
*** End Patch
"""
        )
        updated, summary = patch.apply_ops(
            {"/filesystem/a.py": "a = 1\nb = 2\nc = 3\n"}, ops
        )
        self.assertEqual(updated["/filesystem/a.py"], "a = 1\nb = 20\nc = 30\n")
        self.assertIn("2 hunk", summary[0])

    def test_context_mismatch_reports_the_hunk(self):
        ops = patch.parse(
            "*** Begin Patch\n*** Update File: /filesystem/a.py\n@@\n-missing = 1\n+found = 1\n*** End Patch"
        )
        with self.assertRaises(patch.PatchError) as caught:
            patch.apply_ops({"/filesystem/a.py": "present = 1\n"}, ops)
        self.assertIn("missing = 1", str(caught.exception))

    def test_preserves_missing_trailing_newline(self):
        ops = patch.parse(
            "*** Begin Patch\n*** Update File: /filesystem/a.txt\n@@\n-old\n+new\n*** End Patch"
        )
        updated, _ = patch.apply_ops({"/filesystem/a.txt": "old"}, ops)
        self.assertEqual(updated["/filesystem/a.txt"], "new")

    def test_whitespace_drift_is_tolerated(self):
        # The context matches despite drifted indentation and keeps the file's own
        # indentation; an added line is literal, exactly as the patch wrote it.
        ops = patch.parse(
            "*** Begin Patch\n*** Update File: /filesystem/a.py\n@@\n x = 1\n-x = 2\n+x = 3\n*** End Patch"
        )
        updated, _ = patch.apply_ops({"/filesystem/a.py": "  x = 1\n  x = 2\n"}, ops)
        self.assertEqual(updated["/filesystem/a.py"], "  x = 1\nx = 3\n")

    def test_add_existing_file_is_refused(self):
        ops = patch.parse("*** Begin Patch\n*** Add File: /a\n+x\n*** End Patch")
        with self.assertRaises(patch.PatchError):
            patch.apply_ops({"/a": "already\n"}, ops)

    def test_delete_missing_file_is_refused(self):
        ops = patch.parse("*** Begin Patch\n*** Delete File: /a\n*** End Patch")
        with self.assertRaises(patch.PatchError):
            patch.apply_ops({"/a": None}, ops)

    def test_crlf_is_kept_out_of_matching(self):
        ops = patch.parse(
            "*** Begin Patch\n*** Update File: /filesystem/a.txt\n@@\n-a\n+b\n*** End Patch"
        )
        updated, _ = patch.apply_ops({"/filesystem/a.txt": "a\r\n"}, ops)
        self.assertEqual(updated["/filesystem/a.txt"], "b\r\n")


if __name__ == "__main__":
    unittest.main()
