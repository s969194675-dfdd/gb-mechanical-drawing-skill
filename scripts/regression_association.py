"""Independent controls for native links, graphics, and paper diagnostics."""
import unittest
from unittest.mock import patch

from native_association import handle, commands, unchanged, reactor, verify_links
from exchange_blocks import signature, check_headers
from exchange_print import media_hypothesis, MM


class Association(unittest.TestCase):
    def setUp(self):
        self.plan = {str(i):dict(circle=str(i+3), center=(10.,12.), diameter=d)
                     for i,d in enumerate((100,40,20),1)}

    def test_commands(self):
        script = commands(self.plan)
        self.assertEqual(script[:2], ["_.DIMASSOC","2"])
        self.assertEqual(script.count("_.DIMREASSOCIATE"),3)
        self.assertNotIn("_.SCALE",script)
        self.assertEqual([s for s in commands(self.plan,True) if s.startswith("1.")],
                         ["1.02","1.05","1.1"])

    def test_handle(self):
        self.assertEqual(handle("A2"),"A2")
        for h in ('1")','A\n',' 1','0','1 2'):
            with self.assertRaises(ValueError):
                handle(h)

    def test_reactor(self):
        tags = [(5,"1"),(102,"{ACAD_XDICTIONARY"),(360,"4"),(102,"}"),
                (102,"{ACAD_REACTORS"),(330,"2"),(102,"}"),(330,"3"),(8,"A")]
        self.assertEqual(reactor(tags,"2","3","4"),[(5,"1"),(330,"3"),(8,"A")])
        for t in [tags+[(330,"3")],tags+[(102,"}")],tags[:5]+[(330,"F")]+tags[6:]]:
            with self.assertRaises(ValueError):
                reactor(t,"2","3","4")

    def test_layout(self):
        row = dict(handle="A", value=10, override="8×<>", label="8×%%c10")
        def page(x,override="8×<>"):
            return ({}, {(3,(0,0),(10,0),(0,0),(x,12),0):dict(row, override=override)},())
        unchanged(page(2),page(2))
        with self.assertRaises(ValueError):
            unchanged(page(2),page(2.001))
        with self.assertRaises(ValueError):
            unchanged(page(2),page(2,"8x<>"))

    def probe(self, change):
        pairs,entities = [],[]
        for k,expected in zip(("1","2","3"),(102,42,22)):
            circle = self.plan[k]["circle"]
            pairs += [(0,"DIMASSOC"),(100,"AcDbDimAssoc"),(330,k),(331,circle)]
            entities += [dict(kind="DIMENSION",tags=[(5,k),(70,163),(42,expected),
                         (10,10-expected/2),(20,12),(15,10+expected/2),(25,12)]),
                         dict(kind="CIRCLE",tags=[(5,circle),(40,expected/2),(10,10),(20,12)])]
        change(pairs,entities)
        with patch("native_association.graph"), patch("native_association.iter_pairs",return_value=pairs), \
                patch("native_association.with_blocks",return_value=(({},entities),{})):
            return verify_links(None,self.plan,True)

    def test_witness(self):
        self.assertEqual(self.probe(lambda p,e:None),{"1":102,"2":42,"3":22})

    def test_false_link(self):
        with self.assertRaises(ValueError):
            self.probe(lambda p,e:p.__setitem__(3,(331,"5")))

    def test_stale(self):
        with self.assertRaises(ValueError):
            self.probe(lambda p,e:e[0]["tags"].__setitem__(2,(42,100)))

    def test_static(self):
        with self.assertRaises(ValueError):
            self.probe(lambda p,e:e[1]["tags"].__setitem__(1,(40,50)))

    def test_chord(self):
        def shorten(p,e):
            e[0]["tags"][3] = (10,-40)
            e[0]["tags"][5] = (15,60)
        with self.assertRaises(ValueError):
            self.probe(shorten)


class Blocks(unittest.TestCase):
    def setUp(self):
        self.parts = [dict(kind=kind,tags=[(5,str(n)),(330,"A"),(8,"07_尺寸标注"),
                                           (10,n),(20,0),(60,0)])
                      for n,kind in enumerate(["LINE"]*3+["SOLID"]*2+["MTEXT"],1)]
        self.headers = [("BLOCK",[(2,"*X2"),(3,"*X2"),(70,1),(330,"A"),(10,0),(20,0),(30,0)]),
                        ("ENDBLK",[(330,"A")]),("DIMENSION",[(2,"*X2")])]

    def check(self):
        with patch("exchange_blocks.objects_in",return_value=self.headers):
            check_headers(None,{"*X2":"A"},{"*X2"})

    def test_shared(self):
        self.check()
        self.headers.append(("INSERT",[(2,"*x2")]))
        with self.assertRaises(ValueError):
            self.check()

    def test_end(self):
        self.headers[1] = ("ENDBLK",[(330,"B")])
        with self.assertRaises(ValueError):
            self.check()

    def test_base(self):
        self.headers[0][1][4] = (10,1)
        with self.assertRaises(ValueError):
            self.check()

    def test_owner(self):
        with self.assertRaises(ValueError):
            signature(self.parts,"B")

    def test_hidden(self):
        self.parts[0]["tags"][-1] = (60,1)
        with self.assertRaises(ValueError):
            signature(self.parts,"A")

    def test_duplicate(self):
        self.parts[0]["tags"].append((10,12))
        with self.assertRaises(ValueError):
            signature(self.parts,"A")

    def test_missing(self):
        self.parts.pop(3)
        with self.assertRaises(ValueError):
            signature(self.parts,"A")

    def test_reverse(self):
        first = signature(self.parts,"A")
        self.parts[3]["tags"].append((12,-2))
        self.assertNotEqual(first["SOLID"],signature(self.parts,"A")["SOLID"])


class Media(unittest.TestCase):
    def setUp(self):
        self.report = dict(page_mm=[1190*MM,841*MM],issues=["POSITION","SCALE"],
                           spans=[dict(expected=[25,5,415,292],actual=[25.0983,4.9947,414.6861,291.6914]),
                                  dict(expected=[95,57,225,187],actual=[95.0248,56.9399,224.8869,186.8023])])

    def test_fit(self):
        self.assertEqual(media_hypothesis(self.report)["status"],"REVIEW")

    def test_clipped(self):
        self.report["issues"].append("CLIPPED")
        self.assertIsNone(media_hypothesis(self.report))

    def test_offset(self):
        self.report["spans"][1]["actual"][0] += .02
        self.assertIsNone(media_hypothesis(self.report))


if __name__ == "__main__":
    unittest.main()
