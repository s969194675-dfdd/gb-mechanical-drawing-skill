"""Scenario oracles independent of CAD installation, font licences and UI."""
import inspect
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import cad_environment as env
import delivery_policy as policy
import drawing_fonts as fonts
import font_inventory as inv

SHX, TTF = "gbt_shx", "ttf_fangsong"
KAI = dict(primary="simkai.ttf", family="KaiTi", width=.8)
ALT = dict(primary="isocp.shx", big="gbcbig.shx", width=.7)


def matrix(cls, method, rows):
    for name, *args in rows:
        def case(self, args=args):
            method(self, *args)
        setattr(cls, "test_"+name, case)


def host(ac="READY", cx="READY", missing=(), win=True):
    def application(state):
        return dict(state=state, reason=state, fonts=[], support=[], exe="cad.exe")
    packages = ("fitz", "PIL", "shapely", "numpy", "scipy", "OCP")
    return dict(platform="win32" if win else "linux",
                applications=dict(autocad=application(ac), caxa=application(cx)),
                dependencies={n: n not in missing for n in packages})


class Local(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.other = self.root/"extra"
        self.other.mkdir()

    def file(self, name, data=b"file"):
        f = self.root/name
        f.write_bytes(data)
        return f


class Discovery(Local):
    def scenario(self, kind, expected, change):
        binary = dict(autocad="acad.exe", solidworks="SLDWORKS.exe", caxa="CDRAFT_Plus.exe")[kind]
        path = self.file(binary)
        other = self.file("extra/"+binary)
        candidates = [(kind, path)]
        com = {"AutoCAD.Application": path} if kind == "autocad" else {}
        deps = dict(pythoncom=True, win32com=True, win32process=True)
        running, override = set(), None
        if change == "absent":
            candidates = []
        elif change == "busy":
            running.add(binary.lower())
        elif change == "other":
            running.add("cdraft_plus.exe")
        elif change == "unknown":
            running = None
        elif change == "unregistered":
            com = {}
        elif change == "multiple":
            candidates.append((kind, other))
        elif change == "manual":
            candidates = []
            override = str(path)
            com = {}
        elif change == "mismatch":
            override = str(other)
        elif change == "invalid":
            override = str(self.root/"missing.exe")
        elif change in deps:
            deps[change] = False
        with patch.object(env, "_version", return_value=None if change == "version" else "25.1"):
            app = env._program(kind, candidates, com, running, override, deps)
        self.assertEqual((app["state"], app["launch"], app["functional"]),
                         (expected, "UNVERIFIED", "UNVERIFIED"))
        if change == "multiple" and kind == "autocad":
            self.assertEqual(app["exe"], str(path))
            self.assertEqual(len(app["versions"]), 2)


matrix(Discovery, Discovery.scenario, [
    (kind+"_"+change, kind, expected, change)
    for kind, table in {
        "autocad": {"idle":"READY", "other":"READY", "multiple":"READY", "busy":"BUSY",
                    "unknown":"UNVERIFIED", "absent":"NOT_FOUND", "invalid":"FAILED",
                    "version":"UNVERIFIED", "unregistered":"UNVERIFIED", "manual":"UNVERIFIED",
                    "mismatch":"UNVERIFIED", "win32com":"UNVERIFIED", "pythoncom":"UNVERIFIED",
                    "win32process":"UNVERIFIED"},
        "solidworks": {"idle":"DETECTED", "busy":"BUSY", "absent":"NOT_FOUND",
                       "multiple":"DETECTED", "invalid":"FAILED"},
        "caxa": {"idle":"READY", "absent":"NOT_FOUND", "unknown":"UNVERIFIED",
                 "busy":"BUSY", "manual":"READY", "multiple":"DETECTED", "invalid":"FAILED"},
    }.items() for change, expected in table.items()
])


class Resources(Local):
    def header(self, role, kind, expected):
        raw = b"AutoCAD-86 "+kind+b" 1.0\r\n\x1a"+bytes(90)
        self.file("probe.shx", raw)
        a = inv.resource("probe.shx", [self.root], big=role)
        self.assertEqual(a["reason"], expected)
        self.assertEqual((a["L3"], a["L4"]), ("UNVERIFIED", "UNVERIFIED"))

    def face(self, ext, names, missing, result):
        f = self.file("sample."+ext)
        records = [dict(families=group, missing=missing) for group in names]
        with patch.object(inv, "faces", return_value=records):
            row = inv.resource(f.name, [self.root], family="FangSong")
        self.assertEqual(row["reason"], result)
        self.assertEqual(row["L4"], "UNVERIFIED")

    def binding(self, profile, attr, value):
        style = Mock(FontFile="gbenor.shx" if profile == SHX else "simfang.ttf",
                     BigFontFile="gbcbig.shx" if profile == SHX else "", Height=0,
                     Width=.7 if profile == SHX else .707)
        setattr(style, attr, value)
        with self.assertRaises(ValueError):
            fonts.verify_style(style, fonts.resolve(profile))

    def test_unbound_on_setfont(self):
        style = Mock(FontFile="substitute.ttf", BigFontFile="")
        with self.assertRaises(ValueError):
            fonts.configure(style, fonts.resolve(TTF))

    def test_short(self):
        f = self.file("a.shx", b"AutoCAD-86 unifont 1.0\r\n\x1a")
        self.assertEqual(inv.resource(f.name, [self.root])["reason"], "DAMAGED")

    def test_missing_reader(self):
        with patch.object(inv, "faces", side_effect=ImportError):
            self.assertEqual(inv.inspect_file(self.file("x.ttf"))[0], "NO_FONTTOOLS")

    def test_corrupt_face(self):
        with patch.object(inv, "faces", side_effect=ValueError):
            self.assertEqual(inv.inspect_file(self.file("x.ttc"))[0], "DAMAGED")

    def test_gdt_codes(self):
        with patch.object(inv, "faces", return_value=[]) as parser:
            inv.inspect_file(self.file("x.ttf"), "GDT", sample=inv.SYMBOLS)
        self.assertEqual(set(parser.call_args.args[1]), set("nvwx"))

    def test_catalog(self):
        self.assertTrue({"gbenor.shx", "gbcbig.shx", "isocp.shx", "simfang.ttf", "simkai.ttf",
                         "simhei.ttf", "simsun.ttc", "gdt_____.ttf"} <= inv.CATALOG.keys())

    def test_required_gdt(self):
        rows = inv.inventory(host(), TTF)["required"]
        self.assertEqual([x["file"] for x in rows], ["simfang.ttf", "gdt_____.ttf"])

    def test_required_pair(self):
        rows = inv.inventory(host(), SHX)["required"]
        self.assertEqual([x["file"] for x in rows], ["gbenor.shx", "gbcbig.shx"])


matrix(Resources, Resources.header, [
    ("unicode", False, b"unifont", "HEADER_ONLY"), ("shape", False, b"shapes", "HEADER_ONLY"),
    ("big", True, b"bigfont", "HEADER_ONLY"), ("reverse", False, b"bigfont", "SHX_ROLE_OR_HEADER"),
    ("normal_big", True, b"unifont", "SHX_ROLE_OR_HEADER"),
    ("shape_big", True, b"shapes", "SHX_ROLE_OR_HEADER"),
    ("unknown", False, b"dummy", "SHX_ROLE_OR_HEADER")])
matrix(Resources, Resources.face, [
    ("family", "ttf", [["FangSong"]], [], "CMAP_ONLY"),
    ("alias", "ttf", [["仿宋","fangsong"]], [], "CMAP_ONLY"),
    ("no_family", "ttf", [[]], [], "FAMILY_MISMATCH"),
    ("wrong_family", "ttf", [["KaiTi"]], [], "FAMILY_MISMATCH"),
    ("collection", "ttc", [["X"],["FangSong"]], [], "CMAP_ONLY"),
    ("wrong_collection", "ttc", [["SimSun"],["NSimSun"]], [], "FAMILY_MISMATCH"),
    ("conflict_faces", "ttc", [["FangSong"],["FANGSONG"]], [], "FACE_CONFLICT"),
    ("times", "ttf", [["FangSong"]], ["×"], "MISSING_GLYPHS"),
    ("han", "ttc", [["FangSong"]], ["机"], "MISSING_GLYPHS"),
    ("degree", "ttf", [["FangSong"]], ["°"], "MISSING_GLYPHS")])
matrix(Resources, Resources.binding, [
    ("lost_primary", SHX, "FontFile", ""), ("lost_big", SHX, "BigFontFile", ""),
    ("big_replaced", SHX, "BigFontFile", "another.shx"), ("width", SHX, "Width", 1),
    ("ttf_replaced", TTF, "FontFile", "simkai.ttf"), ("ttf_missing", TTF, "FontFile", ""),
    ("ttf_big", TTF, "BigFontFile", "gbcbig.shx"), ("height", TTF, "Height", 3.5)])


def route(target="autocad", *, task="author", ac="READY", cx="READY", missing=(),
          win=True, issue=None, **kwargs):
    data = dict(required=[dict(reason=issue, file="f")] if issue else [], invalid_directories=[])
    with patch.object(policy, "inventory", return_value=data):
        return policy.plan(task=task, target=target, environment=host(ac,cx,missing,win), **kwargs)


class Decision(unittest.TestCase):
    def scenario(self, params, field, truth):
        value = route(**params)
        for key in field.split("."):
            value = value[key]
        self.assertEqual(value, truth)

    def test_minimal(self):
        with patch.object(policy, "discover", return_value=host(cx="NOT_FOUND")) as mock:
            policy.plan(task="review", target="neutral")
        self.assertFalse(mock.call_args.kwargs["caxa"])

    def test_denied_unsupported(self):
        with self.assertRaises(ValueError):
            route("other")

    def test_unregistered_mode(self):
        with self.assertRaises(ValueError):
            route(task="export")

    def test_invalid_source(self):
        with self.assertRaises(ValueError):
            route(source="wrong")

    def test_unknown_output(self):
        with self.assertRaises(ValueError):
            route(output="step")


matrix(Decision, Decision.scenario, [
    ("native", {}, "backend", "cad_session"),
    ("single", dict(cx="NOT_FOUND"), "preflight", "READY"),
    ("native_absent", dict(ac="NOT_FOUND"), "preflight", "BLOCKED"),
    ("native_busy", dict(ac="BUSY"), "preflight", "BLOCKED"),
    ("native_unknown", dict(ac="UNVERIFIED"), "preflight", "BLOCKED"),
    ("linux", dict(win=False), "preflight", "BLOCKED"),
    ("offline", dict(task="review",target="neutral",ac="NOT_FOUND",win=False), "preflight", "READY"),
    ("sw", dict(task="review",target="neutral",source="solidworks"), "profile", "solidworks"),
    ("source_caxa", dict(task="review",source="caxa"), "profile", "caxa"),
    ("source_ac", dict(task="review",source="autocad"), "profile", "autocad_iso"),
    ("unknown_source", dict(task="review"), "profile", "auto"),
    ("author_sw", dict(source="solidworks"), "profile", "gb_skill"),
    ("external", dict(task="review",source="solidworks"), "font.selection", "inspect_source"),
    ("offline_pdf", dict(task="review",target="pdf",ac="NOT_FOUND"), "backend", "paper_review"),
    ("paper_gap", dict(task="review",target="pdf"), "preflight", "PARTIAL"),
    ("dwg_review", dict(task="review",output="dwg"), "preflight", "PARTIAL"),
    ("pdf_author", dict(target="pdf",ac="NOT_FOUND"), "preflight", "BLOCKED"),
    ("pdf_mode", dict(target="pdf"), "format", "pdf"),
    ("print_range", dict(target="pdf"), "checks.print_scale_clip_glyphs.required", True),
    ("no_dwg_pdf", dict(target="pdf",output="dwg"), "preflight", "BLOCKED"),
    ("dual_pdf", dict(target="dual",output="pdf"), "preflight", "BLOCKED"),
    ("neutral_author", dict(target="neutral"), "preflight", "BLOCKED"),
    ("no_standard", dict(target="custom"), "preflight", "BLOCKED"),
    ("standard", dict(target="custom",standard=TTF,project=SHX), "font.selection", "standard"),
    ("project", dict(project=KAI), "font.options.font_profile", KAI),
    ("explicit", dict(project=SHX,font="仿宋"), "font.options.font_profile", TTF),
    ("default", {}, "font.options.font_profile", SHX),
    ("school_conflict", dict(font=TTF,standard=SHX), "preflight", "BLOCKED"),
    ("missing_font", dict(issue="MISSING"), "preflight", "BLOCKED"),
    ("substitution", dict(issue="FAMILY_MISMATCH"), "preflight", "BLOCKED"),
    ("outside", dict(issue="OUTSIDE_SEARCH_PATH"), "preflight", "BLOCKED"),
    ("no_cmap", dict(issue="NO_FONTTOOLS"), "preflight", "BLOCKED"),
    ("custom_round", dict(template="round",font=KAI), "preflight", "BLOCKED"),
    ("round_ttf", dict(template="round",font=TTF), "preflight", "READY"),
    ("no_ocp", dict(missing=("OCP",)), "preflight", "READY"),
    ("need_ocp", dict(step=True,missing=("OCP",)), "preflight", "BLOCKED"),
    ("round_ocp", dict(template="round",missing=("OCP",)), "preflight", "BLOCKED"),
    ("no_pdf", dict(missing=("fitz",)), "preflight", "BLOCKED"),
    ("pending", {}, "acceptance", "UNVERIFIED"),
    ("gb", dict(task="review",target="neutral"), "checks.gb_strict.required", True),
    ("geometry", dict(target="pdf"), "checks.geometry_dimensions.required", True),
    ("symbols", dict(font=TTF), "checks.engineering_symbols.required", True),
    ("binding", {}, "checks.font_binding.required", True),
    ("readback", {}, "checks.native_readback.required", True),
    ("editability", dict(target="dual"), "checks.editability.required", True)])


class Exchange(unittest.TestCase):
    def scenario(self, params, field, truth):
        value = route(**params)
        for key in field.split("."):
            value = value[key]
        self.assertEqual(value, truth)

    def flag(self, params, expected):
        for cmd in route(**params)["commands"][:2]:
            self.assertEqual("--caxa-compat" in cmd, expected)

    def test_template_gate(self):
        from section_review import section_gate
        with patch("audit_gb_drawing.audit_pair", return_value={"issues":["gb fault"]}) as audit:
            for enabled in (True, False):
                kw = {} if enabled else {"template_shx":False}
                data = section_gate(Path("test.dxf"), ({},[]), caption=False, paper="A4", **kw)
                self.assertFalse(data["ok"])
                self.assertEqual(audit.call_args.kwargs["caxa_compat"], enabled)

    def test_bridge_opt_in(self):
        cmds = route(target="dual")["commands"]
        self.assertIn(["caxa_bridge.py","open","{exchange_copy.dwg}","--caxa-exe","cad.exe"],cmds)

    def test_no_launch(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            self.assertFalse(any("caxa_bridge.py" in c for c in route()["commands"]))

    def test_missing_no_launch(self):
        self.assertFalse(any("caxa_bridge.py" in c for c in route(target="dual",cx="NOT_FOUND")["commands"]))


matrix(Exchange, Exchange.flag, [
    ("default", {}, False), ("single_ttf", dict(font=TTF), False),
    ("source_only", dict(task="review",source="caxa",font=SHX,target="neutral"), False),
    ("pdf_only", dict(target="pdf"), False), ("dual_pair", dict(target="dual"), True),
    ("missing_pair", dict(target="caxa",cx="NOT_FOUND"), True),
    ("dual_ttf", dict(target="dual",font=TTF), False),
    ("missing_ttf", dict(target="caxa",font=TTF,cx="NOT_FOUND"), False),
    ("other_pair", dict(target="dual",font=ALT), False),
    ("legacy", dict(template="section_shx"), True),
    ("unknown", dict(task="review",target="caxa"), False)])
matrix(Exchange, Exchange.scenario, [
    ("installed", {}, "checks.caxa_open.status", "NOT_APPLICABLE"),
    ("absent", dict(cx="NOT_FOUND",target="caxa"), "preflight", "PARTIAL"),
    ("absent_open", dict(cx="NOT_FOUND",target="caxa"), "checks.caxa_open.route", "unavailable"),
    ("busy", dict(cx="BUSY",target="dual"), "checks.caxa_save.route", "unavailable"),
    ("editable", dict(target="dual"), "checks.caxa_save.required", True),
    ("pending", dict(target="dual"), "checks.bidirectional_dimensions.status", "UNVERIFIED"),
    ("single_edit", dict(target="caxa"), "checks.bidirectional_dimensions.required", False),
    ("print", dict(target="dual",printing=True), "checks.caxa_print.required", True),
    ("not_print", dict(target="dual"), "checks.caxa_print.required", False),
    ("ttf_fields", dict(target="caxa",font=TTF), "checks.exchange_styles.required", True),
    ("ttf_stays", dict(target="dual",font=TTF), "font.options.font_profile", TTF),
    ("template_block", dict(template="section_shx",font=TTF), "preflight", "BLOCKED"),
    ("dual_no_ac", dict(target="dual",ac="NOT_FOUND"), "preflight", "BLOCKED"),
    ("no_cad", dict(target="caxa",task="review",ac="NOT_FOUND",cx="NOT_FOUND"),
     "checks.gb_strict.status", "UNVERIFIED")])


class Errors(Local):
    def rejected(self, data):
        with self.assertRaises(ValueError):
            fonts.resolve(fonts.parse_profile(data))

    def test_conflict(self):
        self.file("file.shx")
        self.file("extra/file.shx", b"other")
        self.assertEqual(inv.resource("file.shx",[self.root,self.other])["reason"], "NAME_CONFLICT")

    def test_same_content(self):
        for name in ("a.shx","extra/a.shx"):
            self.file(name, b"AutoCAD-86 shapes 1.0\r\n\x1a"+bytes(80))
        self.assertEqual(inv.resource("a.shx",[self.root,self.other])["reason"], "HEADER_ONLY")

    def test_outside(self):
        f = self.file("a.shx")
        self.assertEqual(inv.resource(f.name,[],[self.root])["reason"], "OUTSIDE_SEARCH_PATH")

    def test_permissions(self):
        with patch.object(Path,"stat",side_effect=PermissionError):
            self.assertEqual(inv.resource("a.ttf",[self.root])["reason"],"UNREADABLE")

    def test_dir_file(self):
        self.assertEqual(inv.resource("extra",[self.root])["reason"],"INVALID_FILE")

    def test_absent(self):
        self.assertEqual(inv.resource("none.shx",[self.root])["L1"],"NOT_FOUND")

    def test_bad_dir(self):
        self.assertIn(0, inv.directories(host(), ["relative"])[3])

    def test_network(self):
        self.assertIsNone(env.local("//server/share"))

    def test_nul(self):
        self.assertIsNone(env.local("a\0b"))

    def test_failed_query(self):
        with patch.object(env, "_snapshot", side_effect=PermissionError):
            self.assertIsNone(env._running())

    def test_empty_query(self):
        with patch.object(env, "_snapshot", side_effect=OSError("incomplete")):
            self.assertIsNone(env._running())


matrix(Errors, Errors.rejected, [
    ("duplicate", '{"primary":"x.ttf","primary":"y.ttf","family":"X","width":0.7}'),
    ("traversal", dict(KAI,primary="../x.ttf")), ("reserved", dict(KAI,primary="NUL.ttf")),
    ("wrong_ext", dict(KAI,primary="x.ttc")), ("ambiguous",dict(KAI,big="a.shx")),
    ("self",dict(ALT,big="isocp.shx")), ("bool",dict(KAI,width=True)),
    ("bad_family",dict(KAI,family="a;b")), ("bad_json","{bad}")])


class Compatibility(unittest.TestCase):
    def defaults(self, func, key, value):
        import audit_gb_drawing
        import release_gate
        import review_sheet
        import section_review
        f = getattr(locals()[func.split(".")[0]], func.split(".")[1])
        self.assertEqual(inspect.signature(f).parameters[key].default, value)

    def test_shx(self):
        self.assertEqual(fonts.resolve().diameter, "%%c")

    def test_ttf(self):
        self.assertEqual(fonts.resolve(TTF).diameter, r"{\fgdt;n}")

    def test_role(self):
        self.assertEqual(fonts.roles(dict(notes=KAI))["notes"].family, "KaiTi")

    def test_custom(self):
        self.assertEqual(fonts.resolve(ALT).name, "custom")

    def test_override(self):
        self.assertEqual(fonts.dynamic_override("8×%%c<>",fonts.resolve()), "8×<>")

    def test_readback(self):
        doc = Mock()
        doc.TextStyles.Item.return_value = Mock(FontFile="wrong.shx",BigFontFile="gbcbig.shx",Width=.7,Height=0)
        doc.GetVariable.side_effect = ["GB_FS",3.5]
        with self.assertRaises(ValueError):
            fonts.verify_document(Mock(doc=doc,lettering=fonts.resolve(),font_roles={},dim_txt=3.5))


matrix(Compatibility, Compatibility.defaults, [
    ("audit","audit_gb_drawing.audit_pair","caxa_compat",False),
    ("batch","release_gate.release","caxa",False), ("sheet","release_gate.check_sheet","caxa",False),
    ("review","review_sheet.review","profile","auto"), ("review_shx","review_sheet.review","caxa_compat",False),
    ("template","section_review.section_gate","template_shx",True)])



class Integration(Local):
    def test_review_explicit(self):
        import review_sheet
        import audit_gb_drawing
        from _synthetic_fixtures import build_release_package
        part = next(build_release_package(self.root)["drawings"].glob("*P01*.dxf"))
        for active in (True, False):
            with patch.object(audit_gb_drawing, "audit_pair", wraps=audit_gb_drawing.audit_pair) as audit:
                result, _ = review_sheet.review(part, profile="gb_skill", caxa_compat=active,
                                                font_profile=TTF)
                self.assertEqual(audit.call_args.kwargs["caxa_compat"], active)
                self.assertEqual(result["checks"]["lettering"]["status"], "REVIEW")
                self.assertEqual(result["status"], "REVIEW")
                self.assertTrue({"FONT_STYLE", "FONT_LABEL_MISSING"} <=
                                {f["rule"] for f in result["findings"]})

    def test_config_disagrees(self):
        import review_sheet
        from _synthetic_fixtures import build_release_package
        part = next(build_release_package(self.root)["drawings"].glob("*P01*.dxf"))
        cfg = self.file("font.json", b'{"lettering":{"font_profile":"gbt_shx"}}')
        with self.assertRaisesRegex(ValueError, "conflicting font"):
            review_sheet.review(part, checks=cfg, font_profile=TTF)

    def test_blocked_bridge(self):
        self.assertFalse(any("caxa_bridge.py" in cmd for cmd in
                             route(target="dual", ac="BUSY")["commands"]))

    def test_stale_com(self):
        p = self.file("acad.exe")
        with patch.object(env, "_version", return_value="25.1"):
            bindings = {"AutoCAD.Application.25.1":None, "AutoCAD.Application":p}
            row = env._program("autocad", [("autocad",p)], bindings, set(), None, {})
        self.assertEqual(row["reason"], "COM_TARGET_MISMATCH")

    def test_caxa_only_fonts(self):
        exe = self.file("extra/cdraft.exe")
        (self.other/"CAXADraft"/"Font").mkdir(parents=True)
        self.assertEqual(env.caxa_fonts(exe), [self.other/"CAXADraft"/"Font"])

    def test_core(self):
        p = self.file("acad.exe")
        console = self.file("accoreconsole.exe")
        for ver, expected in [("25.1","DETECTED"), ("24.3","FAILED"), (None,"UNVERIFIED")]:
            with patch.object(env, "_version", side_effect=lambda f: ver if f == console else "25.1"):
                self.assertEqual(env.console_info(p,"25.1")["state"], expected)
        console.unlink()
        self.assertEqual(env.console_info(p,"25.1")["state"], "NOT_FOUND")

    def test_offline_no_font_inference(self):
        with patch.object(policy, "inventory", side_effect=AssertionError):
            p = policy.plan(task="review",target="neutral",environment=host(win=False))
        self.assertEqual(p["font"]["options"], {})

    def test_unknown_font(self):
        with self.assertRaises(ValueError):
            route(font="made-up")

    def test_caxa_shx_hash(self):
        data = host()
        data["applications"]["autocad"]["support"] = [str(self.root)]
        data["applications"]["caxa"]["fonts"] = [str(self.other)]
        raw = b"AutoCAD-86 unifont 1.0\r\n\x1a"+bytes(90)
        self.file("gbenor.shx",raw)
        self.file("extra/gbenor.shx",raw+b"x")
        with patch.dict("os.environ", {"AUTOCAD_FONT_DIR":""}):
            result = inv.inventory(data, SHX, exchange=True)
        self.assertFalse(result["exchange"][0]["same_bytes"])
        self.assertEqual(result["exchange"][1]["reason"],"MISSING")

    def test_dxf_print_requirements(self):
        self.assertTrue(route(task="review",target="neutral",printing=True)
                        ["checks"]["print_scale_clip_glyphs"]["required"])



class ReleasePaths(Local):
    def test_windows_alias(self):
        # Pure paths reproduce Windows equality even on case-sensitive CI hosts.
        from pathlib import PureWindowsPath
        p = PureWindowsPath("CAD/cdraft_plus.exe")
        with patch.object(env, "_executable", side_effect=lambda x: x), \
                patch.object(env, "_version", return_value="28.0"):
            row = env._program("caxa", [("caxa", p)], {}, set(), p.with_name("CDRAFT_Plus.exe"), {})
        self.assertEqual(row["state"], "READY")
        self.assertIn(row["exe"], row["versions"])

    def test_com_alias(self):
        p = self.file("acad.exe")
        alt = self.other / ".." / "acad.exe"
        with patch.object(env, "_version", return_value="25.1"):
            row = env._program("autocad", [("autocad", p), ("autocad", alt)],
                               {"AutoCAD.Application":alt}, set(), alt, dict.fromkeys(env.COM, True))
        self.assertEqual(row["state"], "READY")
        self.assertEqual(row["versions"], {str(p.resolve()): "25.1"})

    def test_blank_override(self):
        import sys
        args = ["plan.py","plan","--task","review","--target","neutral","--autocad-exe",""]
        with patch.object(sys, "argv", args), patch("builtins.print"), \
                patch.object(policy, "discover", return_value=host()) as probe:
            policy.main()
        self.assertEqual(probe.call_args.kwargs["overrides"], {"autocad":""})

    def test_bad_executable(self):
        with patch.object(Path, "resolve", side_effect=PermissionError):
            self.assertIsNone(env._executable(self.file("acad.exe")))

    def test_pdf_step(self):
        x = route(task="review", target="pdf", step=True)
        self.assertEqual(x["checks"]["step_geometry"]["route"], "unavailable")

    def test_pdf_template(self):
        x = route(task="review", target="pdf", template="section_shx")
        self.assertEqual(x["checks"]["template_shx"]["route"], "unavailable")
        self.assertEqual(x["checks"]["caxa_open"]["route"], "outside_scope")

    def test_pdf_readback(self):
        x = route(task="review", target="autocad", output="pdf")
        self.assertEqual(x["checks"]["native_readback"]["route"], "unavailable")

    def test_alias(self):
        self.assertEqual(route(font="FangSong")["font"]["options"]["font_profile"], TTF)
        self.assertEqual(route(font="SHX")["font"]["options"]["font_profile"], SHX)

    def test_local_fonts(self):
        import caxa_bridge
        from contextlib import chdir
        self.file("gbenor.shx")
        with chdir(self.root):
            status = caxa_bridge.check_caxa_env(self.file("CDRAFT_Plus.exe"), Path("."))
        self.assertTrue(status["fonts"]["gbenor.shx"]["in_autocad"])

    def test_no_copy_discovery(self):
        import caxa_bridge
        with patch("cad_environment.discover", side_effect=AssertionError):
            result = caxa_bridge.sync_fonts_to_caxa(self.root/"missing.exe", self.other)
        self.assertEqual(result["status"], "error")


if __name__ == "__main__":
    unittest.main()
