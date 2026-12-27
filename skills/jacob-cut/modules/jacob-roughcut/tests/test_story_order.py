from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from fractions import Fraction
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import run as rough
import refine


class EditorialOrder(unittest.TestCase):
    def make(self):
        return dict(fps="30",source="fixture.mp4",audio_track=0,words=[[.1,.4,"原话"],[1.3,1.6,"内容"],[3,3.7,"示范"]],
                    required_words=[0,1,2],story_order=[1,0],
                    cuts=[{"in":0,"out":2,"reason":"讲背景","speed":1},{"in":3,"out":4,"reason":"看演示","speed":1}])

    def test_bijection(self):
        for order in [[0],[0,0],[1,2],[0,True]]:
            with self.assertRaises(ValueError):rough.arrange(self.make()|{"story_order":order})
        req=self.make()
        req["cuts"][1]["in"]=1.4
        with self.assertRaises(ValueError):rough.arrange(req)

    def test_recut_targets_original_take(self):
        req=self.make()
        heard={"in":1.6,"out":2.0,"kind":"filler","heard":"多余嗯声","reason":"已听清两侧发音","edges_heard":True,"operation_safe":True}
        with patch.object(refine,"guard_sound"):
            plan=refine.revised(req,[heard],"rough")
        self.assertEqual(plan["story_order"],[2,0,1])
        self.assertEqual([(c["in"],c["out"])for c in rough.arrange(plan)["cuts"]],[(3,4),(0,.6),(1.,2)])
        self.assertEqual(req["story_order"],[1,0])

    def test_source_time_to_new_body(self):
        req=rough.arrange(self.make())
        mapped=rough.remap_words(req,[{"body_frames":[0,30]},{"body_frames":[30,90]}],Fraction(30),90)
        self.assertEqual(mapped["source_word_indices"],[2,0,1])
        self.assertEqual([w[2] for w in mapped["words"]],["示范","原话","内容"])
        self.assertAlmostEqual(mapped["words"][1][0],1.1)
