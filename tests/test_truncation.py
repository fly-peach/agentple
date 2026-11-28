"""Output clipping and image placeholders."""

from __future__ import annotations

import unittest

from agentcore.truncation import clip_middle, clip_tail, image_placeholder


class ClipTest(unittest.TestCase):
    def test_short_text_is_untouched(self):
        self.assertEqual(clip_middle("abc", 10), "abc")

    def test_middle_clip_keeps_both_ends(self):
        text = "HEAD" + "x" * 1000 + "TAIL"
        clipped = clip_middle(text, 100)
        self.assertTrue(clipped.startswith("HEAD"))
        self.assertTrue(clipped.endswith("TAIL"))
        self.assertIn("chars cut", clipped)
        self.assertLess(len(clipped), len(text))

    def test_tail_clip_keeps_the_end(self):
        text = "x" * 100 + "LAST"
        clipped = clip_tail(text, 20)
        self.assertTrue(clipped.endswith("LAST"))
        self.assertIn("chars cut", clipped)

    def test_image_placeholder_names_the_type_and_size(self):
        self.assertIn("image/png", image_placeholder("image/png", 1234))
        self.assertIn("1234", image_placeholder("image/png", 1234))
        self.assertIn("unknown", image_placeholder(None, None))


if __name__ == "__main__":
    unittest.main()
