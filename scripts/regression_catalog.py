"""Independent geometry and binding controls (no kernel required)."""
import math
import unittest

import feature_catalog as fc
from round_intent import groups
from round_dimensions import _assign, _pitch_circle
from plate_binding import CENTER
from review_sheet import validate_checks


def ring(n=4, x=3., y=7., phase=0.):
    rows = []
    for i in range(n):
        angle = phase+math.tau*i/n
        rows.append(dict(id=str(i),offset_mm=[x+30*math.cos(angle),y+30*math.sin(angle)],
                         stages=[dict(start_mm=[0,0,-2],end_mm=[0,0,10],diameter_mm=8)]))
    return rows


class Catalog(unittest.TestCase):
    sig = "a"*64

    def setUp(self):
        self.left = dict(axis="X",offset=[0,5],kind="through",open=["low","high"],stages=[[-20,-10,4]])
        self.members = ring()
        self.layer = {CENTER:dict(ltype="CENTER2",lw=25,printable=True)}
        self.circle = dict(kind="CIRCLE",tags=[(8,CENTER),(10,0),(20,0),(40,30)])
        self.targets = {"outer":[dict(center=[10,10],diameter=60)],
                        "member":[dict(center=[10,40],diameter=8)]}

    def test_revision(self):
        self.assertNotEqual(fc._legacy(self.sig,self.left)["id"],fc._legacy("b"*64,self.left)["id"])

    def test_coaxial(self):
        other = dict(self.left,stages=[[10,20,4]])
        self.assertNotEqual(fc._legacy(self.sig,self.left)["id"],fc._legacy(self.sig,other)["id"])

    def test_plate(self):
        model = dict(axis="Y",bounds=[10,-2,40,80,8,120],sha256=self.sig,holes=[(20,30,4)])
        expected = fc._legacy(self.sig,dict(self.left,axis="Y",offset=[30,70],stages=[[-2,8,4]]))
        self.assertEqual(fc.plate_ids(model,[dict(id="local",center=[99,30])]),{"local":expected["id"]})

    def test_internal_enlargement(self):
        row = dict(self.left,kind="stepped_through",stages=[[0,5,4],[5,7,6],[7,15,4]])
        self.assertEqual(fc._legacy(self.sig,row)["profile"],"INTERNAL_ENLARGEMENT")

    def test_not_enlargement(self):
        row = dict(self.left,kind="stepped_through",stages=[[0,5,6],[5,7,4],[7,15,6]])
        self.assertNotIn("profile",fc._legacy(self.sig,row))

    def test_pattern(self):
        one,extra = groups(self.sig,[3,7],ring(6,phase=.31))
        self.assertEqual((len(one),extra,one[0]["count"],one[0]["pitch_deg"],one[0]["pitch_diameter_mm"]),
                         (1,[],6,60,60))

    def test_order(self):
        self.assertEqual(groups(self.sig,[3,7],self.members),groups(self.sig,[3,7],self.members[::-1]))

    def test_angle(self):
        self.members[0]["offset_mm"] = [3+30*math.cos(.001),7+30*math.sin(.001)]
        self.assertFalse(groups(self.sig,[3,7],self.members)[0])

    def test_radius(self):
        self.members[0]["offset_mm"][0] += .002
        self.assertFalse(groups(self.sig,[3,7],self.members)[0])

    def test_size(self):
        self.members[1]["stages"][0]["diameter_mm"] = 9
        self.assertFalse(groups(self.sig,[3,7],self.members)[0])

    def test_stage(self):
        self.members[0]["stages"][0]["end_mm"][2] = 8
        self.assertFalse(groups(self.sig,[3,7],self.members)[0])

    def test_pair(self):
        self.assertFalse(groups(self.sig,[3,7],ring(2))[0])

    def test_pin(self):
        pin = dict(ring(8,phase=.11)[0],id="pin")
        pin["stages"][0]["diameter_mm"]=5
        rings,other = groups(self.sig,[3,7],self.members+[pin])
        self.assertEqual((len(rings),other),(1,["pin"]))

    def test_pitch_circle(self):
        self.assertTrue(_pitch_circle([self.circle],self.layer,[0,0],30))

    def test_pitch_wrong_layer(self):
        self.circle["tags"][0]=(8,"OUTLINE")
        self.assertIsNone(_pitch_circle([self.circle],self.layer,[0,0],30))

    def test_pitch_hidden(self):
        self.circle["tags"].append((60,1))
        self.assertIsNone(_pitch_circle([self.circle],self.layer,[0,0],30))

    def test_pitch_style(self):
        self.circle["tags"].append((6,"CONTINUOUS"))
        self.assertIsNone(_pitch_circle([self.circle],self.layer,[0,0],30))

    def test_pitch_duplicate(self):
        self.assertIsNone(_pitch_circle([self.circle]*2,self.layer,[0,0],30))

    def test_endpoint(self):
        e = dict(tags=[(70,35),(10,8),(20,40),(15,12),(25,40)])
        assigned,extra = _assign({"a":e},self.targets,.5)
        self.assertEqual((len(assigned["member"]),extra),(1,[]))

    def test_wrong_center(self):
        e = dict(tags=[(70,35),(10,8.01),(20,40),(15,12.01),(25,40)])
        self.assertEqual(_assign({"a":e},self.targets,.5)[1],["a"])

    def test_scale(self):
        e = dict(tags=[(70,35),(10,8),(20,40),(15,12),(25,40)])
        self.assertEqual(_assign({"a":e},self.targets,1)[1],["a"])

    def test_config(self):
        self.assertEqual(validate_checks({"round_dimensions":True}),{"round_dimensions":True})
        for value in [False,1,{},None,"true"]:
            with self.assertRaises(ValueError):
                validate_checks({"round_dimensions":value})


if __name__=="__main__":
    unittest.main()
