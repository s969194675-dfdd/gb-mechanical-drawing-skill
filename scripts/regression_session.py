"""Exercise CAD failure paths offline. No COM registration, CAD process or installed UI required."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from types import SimpleNamespace

# Load the actual session code against an isolated COM harness.
class Busy(Exception):
    hresult = -1


def load_session():
    import importlib.util

    spec = importlib.util.spec_from_file_location("offline_cad", Path(__file__).with_name("cad_session.py"))
    session = importlib.util.module_from_spec(spec)
    client = MagicMock()
    modules = {
        "pythoncom": MagicMock(com_error=Busy),
        "win32com": SimpleNamespace(client=client),
        "win32com.client": client,
        "win32process": MagicMock(),
        "gb_cad_engine": SimpleNamespace(AUTOCAD_PROGIDS=("v1", "v2"), RP=lambda x:x, GBDrawing=MagicMock()),
    }
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(session)
    return session


class CadIsolation(unittest.TestCase):
    def setUp(self):
        self.cad = load_session()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "run1"
        self.app = MagicMock(Visible=False, HWND=901, Version="mock")
        self.app.Documents.Count = 0
        self.cad.com.DispatchEx.return_value = self.app
        self.cad.com.GetActiveObject.return_value = self.app
        self.cad.win32process.GetWindowThreadProcessId.return_value = (1, 99)
        self.enterContext(patch.object(self.cad, "time", MagicMock()))
        self.tasklist = self.enterContext(patch.object(self.cad.subprocess, "check_output", return_value=b""))

    def test_busy_before_dispatch(self):
        self.tasklist.return_value = b'"acad.exe","123"'
        with self.assertRaisesRegex(RuntimeError, "already active"), self.cad.session(self.out):
            self.fail()
        self.cad.com.DispatchEx.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_preexisting_run(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError), self.cad.session(self.out):
            self.fail()
        self.cad.com.DispatchEx.assert_not_called()
        self.assertTrue(self.out.exists())

    def test_timeout_only_starter(self):
        foreign = MagicMock(HWND=902)
        self.cad.com.GetActiveObject.return_value = foreign
        with self.assertRaisesRegex(RuntimeError, "no dedicated"), self.cad.session(self.out):
            self.fail()
        foreign.Quit.assert_not_called()
        self.app.Quit.assert_called_once_with()
        self.cad.pythoncom.CoUninitialize.assert_called_once_with()
        self.assertFalse(self.out.exists())

    def test_visible_never_closed(self):
        self.app.Visible = True
        with self.assertRaisesRegex(RuntimeError, "visible"), self.cad.session(self.out):
            self.fail()
        self.app.Quit.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_timeout_keeps_nonempty_document(self):
        self.cad.com.GetActiveObject.side_effect = Busy()
        self.app.Documents.Count = 1
        self.app.ActiveDocument.FullName = "owned_elsewhere.dwg"
        with self.assertRaisesRegex(RuntimeError, "no dedicated"):
            self.cad._start()
        self.app.ActiveDocument.Close.assert_not_called()
        self.app.Quit.assert_not_called()

    def test_timeout_with_unresponsive_starter(self):
        self.cad.com.GetActiveObject.side_effect = Busy()
        self.app.Quit.side_effect = Busy("unreachable")
        with self.assertRaisesRegex(RuntimeError, "no dedicated") as context:
            self.cad._start()
        self.assertIn("unreachable", context.exception.__notes__[0])

    def test_start_fails_and_same_path_retry(self):
        self.cad.com.DispatchEx.side_effect = [Busy("launch"), self.app]
        with self.assertRaises(Busy), self.cad.session(self.out):
            self.fail()
        self.assertFalse(self.out.exists())
        with patch.object(self.cad, "_pdf", return_value=1), self.cad.session(self.out):
            self.assertTrue(self.out.exists())
        self.assertTrue((self.out / "native_readback.json").is_file())

    def test_dirty_blank_rollback_and_no_receipt(self):
        app = self.app
        blank = app.ActiveDocument
        blank.FullName, blank.ModelSpace.Count = "", 0
        blank.GetVariable.return_value = 5
        blank.Close.side_effect = lambda save: setattr(app.Documents, "Count", 0)

        def fault(*args, **kwargs):
            app.Documents.Count = 1
            raise Busy("styles")

        self.cad.GBDrawing.side_effect = fault
        with patch.object(self.cad, "_pdf", return_value=1) as probe:
            with self.assertRaisesRegex(Busy, "styles"), self.cad.session(self.out):
                self.cad._drawing(app, "A3")
        blank.Close.assert_called_once_with(False)
        app.Quit.assert_called_once()
        self.assertEqual(probe.call_count, 2)
        self.assertFalse((self.out / "native_readback.json").exists())

    def test_never_rollback_foreign_or_nonempty(self):
        app = self.app
        def fault(*args, **kwargs):
            app.Documents.Count = 1
            raise Busy("styles")

        self.cad.GBDrawing.side_effect = fault
        for visible, name, entities in [(True, "", 0), (False, "other.dwg", 0), (False, "", 1)]:
            app.Visible, app.Documents.Count = visible, 0
            app.ActiveDocument.FullName, app.ActiveDocument.ModelSpace.Count = name, entities
            with self.assertRaisesRegex(Busy, "styles"):
                self.cad._drawing(app, "A3")
        app.ActiveDocument.Close.assert_not_called()

    def test_no_partial_batch_receipt(self):
        with patch.object(self.cad, "_pdf", return_value=1):
            with self.assertRaisesRegex(ValueError, "second"), self.cad.session(self.out) as (_, report):
                report["sheets"].append({"code": "N01"})
                raise ValueError("second")
        self.assertFalse((self.out / "native_readback.json").exists())

    def test_cold_probe(self):
        probe = self.app.Documents.Add.return_value
        probe.GetVariable.side_effect = [AttributeError(), AttributeError(), 1]
        self.assertEqual(self.cad._pdf(self.app), 1)
        self.app.Documents.Add.assert_called_once()
        probe.Close.assert_called_once_with(False)

    def test_busy_restore(self):
        probe = self.app.Documents.Add.return_value
        busy = Busy()
        busy.hresult = -2147418111
        probe.SetVariable.side_effect = [busy, None]
        probe.GetVariable.side_effect = [0, 0, 1]
        self.assertEqual(self.cad._pdf(self.app, 1), 1)
        probe.Close.assert_called_once_with(False)

    def test_probe_retry_limit(self):
        probe = self.app.Documents.Add.return_value
        probe.GetVariable.side_effect = AttributeError()
        with self.assertRaises(AttributeError):
            self.cad._pdf(self.app)
        self.assertEqual(probe.GetVariable.call_count, 20)
        probe.Close.assert_called_once_with(False)

    def test_probe_failure(self):
        self.app.Documents.Add.side_effect = Busy("probe")
        with self.assertRaises(Busy), self.cad.session(self.out):
            self.fail()
        self.app.Quit.assert_called_once()
        self.assertFalse(self.out.exists())

    def test_body_failure_survives_restore_quit_and_uninitialize_errors(self):
        self.app.Quit.side_effect = Busy("quit")
        self.cad.pythoncom.CoUninitialize.side_effect = Busy("COM")
        error = ValueError("emit failed")
        with patch.object(self.cad, "_pdf", side_effect=[1,Busy("restore")]):
            with self.assertRaises(ValueError) as context, self.cad.session(self.out):
                (self.out / "evidence").touch()
                raise error
        self.assertIs(context.exception, error)
        self.assertEqual(len(error.__notes__), 3)
        self.assertTrue((self.out / "evidence").exists())

    def test_restore_failure_alone_blocks_success(self):
        with patch.object(self.cad, "_pdf", side_effect=[1,0]):
            with self.assertRaisesRegex(RuntimeError, "PDFSHX"), self.cad.session(self.out):
                pass
        self.app.Quit.assert_called_once()

    def test_readback_resolves_relative_path(self):
        path = Path("sample.dwg")
        active = self.app.ActiveDocument
        active.ReadOnly, active.FullName, active.ModelSpace.Count = True, str(path.resolve()), 0
        self.assertEqual(self.cad._readback(self.app, path)["count"], 0)
        self.app.Documents.Open.assert_called_once_with(str(path.resolve()), True)
        active.Close.assert_called_once_with(False)

    def test_wrong_readback_close_cannot_hide_identity(self):
        self.app.ActiveDocument.ReadOnly = False
        self.app.Documents.Open.return_value.Close.side_effect = Busy("close")
        with self.assertRaisesRegex(RuntimeError, "identity") as context:
            self.cad._readback(self.app, Path("test.dwg"))
        self.assertIn("close", context.exception.__notes__[0])

    def test_timeout_rollback_retries_com_busy(self):
        import importlib.util

        class TransientBusy(Exception):
            def __init__(self, hresult=-2147418111, msg="RPC_E_CALL_REJECTED"):
                super().__init__(msg)
                self.hresult = hresult

        g_spec = importlib.util.spec_from_file_location("offline_eng_rp", Path(__file__).with_name("gb_cad_engine.py"))
        g_mod = importlib.util.module_from_spec(g_spec)
        fake_pycom = MagicMock(com_error=TransientBusy)
        client = MagicMock()
        mods = {
            "pythoncom": fake_pycom,
            "win32com": SimpleNamespace(client=client),
            "win32com.client": client,
            "win32process": MagicMock(),
        }
        with patch.dict(sys.modules, mods):
            g_spec.loader.exec_module(g_mod)
        g_mod.time = MagicMock()

        c_spec = importlib.util.spec_from_file_location("offline_cad_rp", Path(__file__).with_name("cad_session.py"))
        c_mod = importlib.util.module_from_spec(c_spec)
        mods2 = {**mods, "gb_cad_engine": SimpleNamespace(AUTOCAD_PROGIDS=("v1",), RP=g_mod.RP, GBDrawing=MagicMock())}
        with patch.dict(sys.modules, mods2):
            c_spec.loader.exec_module(c_mod)
        c_mod.time = MagicMock()

        class FlakyStarter:
            def __init__(self):
                self._vis_calls = 0
                self.quit_calls = 0
                self.HWND = 901
                self.Documents = SimpleNamespace(Count=0)

            @property
            def Visible(self):
                self._vis_calls += 1
                if self._vis_calls == 1:
                    raise TransientBusy()
                return False

            def Quit(self):
                self.quit_calls += 1

        starter = FlakyStarter()
        c_mod.subprocess.check_output = MagicMock(return_value=b"")
        c_mod.com.DispatchEx.return_value = starter
        c_mod.com.GetActiveObject.side_effect = TransientBusy(-2147221021, "MK_E_UNAVAILABLE")
        with self.assertRaisesRegex(RuntimeError, "no dedicated") as ctx:
            c_mod._start()
        self.assertEqual(starter.quit_calls, 1)
        self.assertFalse(getattr(ctx.exception, "__notes__", []))


class DocumentStartupTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import PropertyMock
        import gb_cad_engine as engine
        self.engine = engine
        self.doc = type("Document", (), {})()
        self.doc.Close = MagicMock()
        self.app = MagicMock()
        self.app.Documents.Add.return_value = self.doc
        self.lookup = PropertyMock()
        type(self.doc).ModelSpace = self.lookup
        self.init = self.enterContext(patch.object(engine.GBDrawing, "_init_standards"))
        self.sleep = self.enterContext(patch.object(engine.time, "sleep"))

    def test_delayed_modelspace(self):
        space = object()
        self.lookup.side_effect = [AttributeError("Add.ModelSpace"), space]
        drawing = self.engine.GBDrawing(self.app)
        self.assertIs(drawing.ms, space)
        self.assertIs(drawing.doc, self.doc)
        self.app.Documents.Add.assert_called_once_with("acadiso.dwt")
        self.init.assert_called_once()
        self.doc.Close.assert_not_called()

    def test_missing_modelspace(self):
        self.lookup.side_effect = AttributeError("Add.ModelSpace")
        with self.assertRaises(AttributeError):
            self.engine.GBDrawing(self.app)
        self.assertTrue(1 < self.lookup.call_count <= 20)
        self.app.Documents.Add.assert_called_once_with("acadiso.dwt")
        self.init.assert_not_called()
        self.doc.Close.assert_called_once_with(False)
        self.app.ActiveDocument.Close.assert_not_called()

    def test_fatal_modelspace(self):
        self.lookup.side_effect = RuntimeError("disconnected")
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            self.engine.GBDrawing(self.app)
        self.sleep.assert_not_called()
        self.doc.Close.assert_called_once_with(False)


if __name__ == "__main__":
    unittest.main()
