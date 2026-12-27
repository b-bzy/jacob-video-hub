import json
import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import four_panel as grid


class FourPanel(unittest.TestCase):
    def test_fixed_and_semantic(self):
        with tempfile.TemporaryDirectory() as temp:
            for mode in ("fixed","semantic"):
                out=Path(temp)/mode
                grid.render(out,mode)
                receipt=json.loads((out/"布局.json").read_text())
                self.assertFalse(receipt["approval"])
                self.assertTrue(receipt["synthetic"])
                rows=receipt["views"]
                self.assertEqual([r["canvas"] for r in rows],[[1080,1920]]*2+[[1080,1440]]*2)
                self.assertEqual([bool(r["presenter"]) for r in rows],[False,True]*2)
                self.assertEqual([bool(r["nav"]) for r in rows],
                                 [True]*4 if mode=="fixed" else [False,True]*2)
                for r in rows:
                    with Image.open(out/r['file']) as im:
                        self.assertEqual(list(im.size),r["canvas"])
                        im.verify()
                    if r["presenter"]:
                        b=r["presenter"]
                        for a in r["content"]:
                            self.assertTrue(a["x"]+a["w"]<=b["x"] or a["y"]>=b["y"]+b["h"] or
                                            a["x"]>=b["x"]+b["w"] or a["y"]+a["h"]<=b["y"])
                with Image.open(out/"四格对照.png") as im:
                    self.assertEqual(im.size,(1240,2190))
                with self.assertRaises(ValueError):
                    grid.render(out,mode)

    def test_reject_package_and_invalid_mode(self):
        with self.assertRaises(ValueError):
            grid.render(grid.ROOT/"bad-output","fixed")
        with self.assertRaises(ValueError):
            list(grid.panels("other"))
