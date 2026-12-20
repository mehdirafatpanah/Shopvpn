import os
import tempfile
import unittest
from io import BytesIO
from unittest import mock

import referral_image as ri


class ReferralImageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        p = mock.patch.object(ri, "REFERRAL_IMAGE_PATH", os.path.join(self.tmp, "r.jpg"))
        p.start()
        self.addCleanup(p.stop)

    def _png(self, size=(400, 300)):
        from PIL import Image
        buf = BytesIO()
        Image.new("RGBA", size, (255, 0, 0, 128)).save(buf, format="PNG")
        return buf.getvalue()

    def test_save_read_remove(self):
        self.assertFalse(ri.has_image())
        ri.save_image_bytes(self._png())
        self.assertTrue(ri.has_image())
        self.assertTrue(ri.read_image().startswith(b"\xff\xd8"))  # JPEG
        self.assertTrue(ri.remove_image())
        self.assertFalse(ri.has_image())

    def test_invalid(self):
        with self.assertRaises(ValueError):
            ri.save_image_bytes(b"not an image")
        with self.assertRaises(ValueError):
            ri.save_image_bytes(b"")
        self.assertFalse(ri.has_image())

    def test_big_image_is_shrunk(self):
        from PIL import Image
        ri.save_image_bytes(self._png((3000, 1000)))
        with Image.open(BytesIO(ri.read_image())) as im:
            self.assertLessEqual(max(im.size), ri.MAX_SIDE)

    def test_caption_has_link(self):
        self.assertIn("https://t.me/x?start=ref1", ri.build_caption("https://t.me/x?start=ref1"))


if __name__ == "__main__":
    unittest.main()
