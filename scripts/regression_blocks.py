"""Offline regression tests for DXF BLOCKS section recognition and parsing."""

from pathlib import Path
import unittest
from unittest.mock import patch

import drawing_io

DUMMY_PATH = Path("synthetic.dxf")


class TestBlocksParsing(unittest.TestCase):
    def _run_both(self, pairs):
        with patch("drawing_io.iter_pairs", side_effect=lambda _p: iter(pairs)):
            only_blocks = drawing_io.blocks(DUMMY_PATH)
            parsed, combined_blocks = drawing_io.with_blocks(DUMMY_PATH)
        self.assertEqual(only_blocks, combined_blocks)
        return parsed, combined_blocks

    def test_comment_inside_section(self):
        _, blocks = self._run_both([
            (0, "SECTION"), (2, "BLOCKS"), (999, "comment"),
            (0, "BLOCK"), (2, "B1"), (0, "ENDBLK"), (0, "ENDSEC"),
        ])
        self.assertEqual(blocks, {"B1": []})

    def test_false_headers_ignored(self):
        pairs = [
            (0, "SECTION"), (2, "HEADER"),
            (9, "$CUSTOM"), (2, "BLOCKS"),
            (0, "ENDSEC"),
            (0, "SECTION"), (9, "$GAP"), (2, "BLOCKS"),
            (0, "BLOCK"), (2, "BOGUS"), (0, "ENDBLK"),
            (0, "ENDSEC"),
            (0, "SECTION"), (2, "TABLES"),
            (0, "TABLE"), (2, "BLOCKS"),
            (0, "BLOCK_RECORD"), (2, "BLOCKS"),
            (0, "ENDTAB"),
            (0, "TABLE"), (2, "LAYER"),
            (0, "LAYER"), (2, "BLOCKS"), (62, "7"),
            (0, "ENDTAB"),
            (0, "ENDSEC"),
            (0, "SECTION"), (2, "ENTITIES"),
            (0, "INSERT"), (8, "0"), (2, "BLOCKS"), (10, "1.0"),
            (0, "ENDSEC"),
            (0, "EOF"),
        ]
        (tables, entities), blks = self._run_both(pairs)
        self.assertEqual(blks, {})
        self.assertEqual(len(tables["LAYER"]), 1)
        self.assertEqual(drawing_io.get_tag(tables["LAYER"][0]["tags"], 2), "BLOCKS")
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0]["kind"], "INSERT")

    def test_mixed_tables_and_true_block_definitions(self):
        pairs = [
            (0, "SECTION"), (2, "TABLES"),
            (0, "TABLE"), (2, "LAYER"),
            (0, "LAYER"), (2, "BLOCKS"), (62, "1"),
            (0, "ENDTAB"),
            (0, "TABLE"), (2, "BLOCK_RECORD"),
            (0, "BLOCK_RECORD"), (2, "BOLT"),
            (0, "ENDTAB"),
            (0, "ENDSEC"),
            (0, "SECTION"), (2, "BLOCKS"),
            (0, "BLOCK"), (8, "0"), (2, "*Model_Space"), (10, "0"),
            (0, "ENDBLK"), (5, "21"), (8, "0"),
            (0, "BLOCK"), (8, "0"), (2, "BLOCKS"),
            (0, "LINE"), (8, "0"), (10, "0"), (20, "0"),
            (0, "INSERT"), (2, "BOLT"), (10, "5"),
            (0, "ENDBLK"), (8, "0"),
            (0, "BLOCK"), (8, "0"), (2, "BOLT"),
            (0, "CIRCLE"), (10, "0"), (20, "0"), (40, "3"),
            (0, "ENDBLK"),
            (0, "ENDSEC"),
            (0, "SECTION"), (2, "ENTITIES"),
            (0, "INSERT"), (2, "BLOCKS"), (10, "10"),
            (0, "ENDSEC"),
            (0, "EOF"),
        ]
        (tables, entities), blks = self._run_both(pairs)
        self.assertEqual(
            blks,
            {
                "*Model_Space": [],
                "BLOCKS": [
                    {"kind": "LINE", "tags": [(8, "0"), (10, "0"), (20, "0")]},
                    {"kind": "INSERT", "tags": [(2, "BOLT"), (10, "5")]},
                ],
                "BOLT": [
                    {"kind": "CIRCLE", "tags": [(10, "0"), (20, "0"), (40, "3")]},
                ],
            },
        )
        self.assertEqual(len(tables["LAYER"]), 1)
        self.assertEqual(drawing_io.get_tag(tables["LAYER"][0]["tags"], 2), "BLOCKS")
        self.assertEqual(len(entities), 1)
        self.assertEqual(drawing_io.get_tag(entities[0]["tags"], 2), "BLOCKS")

    def test_duplicate_block_names_rejected(self):
        pairs = [
            (0, "SECTION"), (2, "BLOCKS"),
            (0, "BLOCK"), (2, "DUP"), (0, "LINE"), (10, "0"), (0, "ENDBLK"),
            (0, "BLOCK"), (2, "DUP"), (0, "CIRCLE"), (40, "1"), (0, "ENDBLK"),
            (0, "ENDSEC"),
        ]
        with patch("drawing_io.iter_pairs", side_effect=lambda _p: iter(pairs)):
            with self.assertRaises(ValueError):
                drawing_io.blocks(DUMMY_PATH)
            with self.assertRaises(ValueError):
                drawing_io.with_blocks(DUMMY_PATH)

    def test_repeated_blocks_section_rejected(self):
        cases = {
            "non_empty_twice": [
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "BLOCK"), (2, "A"), (0, "ENDBLK"),
                (0, "ENDSEC"),
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "BLOCK"), (2, "B"), (0, "ENDBLK"),
                (0, "ENDSEC"),
            ],
            "empty_twice": [
                (0, "SECTION"), (2, "BLOCKS"), (0, "ENDSEC"),
                (0, "SECTION"), (2, "BLOCKS"), (0, "ENDSEC"),
            ],
        }
        for label, pairs in cases.items():
            with self.subTest(case=label):
                with patch("drawing_io.iter_pairs", side_effect=lambda _p, p=pairs: iter(p)):
                    with self.assertRaises(ValueError):
                        drawing_io.blocks(DUMMY_PATH)
                    with self.assertRaises(ValueError):
                        drawing_io.with_blocks(DUMMY_PATH)

    def test_missing_endsec_and_malformed_blocks_rejected(self):
        cases = {
            "missing_endsec_empty": [
                (0, "SECTION"), (2, "BLOCKS"),
            ],
            "missing_endsec_after_block": [
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "BLOCK"), (2, "A"), (0, "LINE"), (10, "0"), (0, "ENDBLK"),
            ],
            "missing_endsec_before_eof": [
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "BLOCK"), (2, "A"), (0, "ENDBLK"),
                (0, "EOF"),
            ],
            "missing_endsec_before_next_section": [
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "BLOCK"), (2, "A"), (0, "ENDBLK"),
                (0, "SECTION"), (2, "ENTITIES"), (0, "ENDSEC"),
            ],
            "missing_endblk_before_endsec": [
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "BLOCK"), (2, "A"), (0, "LINE"), (10, "0"),
                (0, "ENDSEC"),
            ],
            "nested_block": [
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "BLOCK"), (2, "A"),
                (0, "BLOCK"), (2, "B"), (0, "ENDBLK"),
                (0, "ENDSEC"),
            ],
            "stray_endblk": [
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "ENDBLK"),
                (0, "ENDSEC"),
            ],
            "entity_outside_block": [
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "LINE"), (10, "0"),
                (0, "ENDSEC"),
            ],
            "unnamed_block": [
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "BLOCK"), (8, "0"), (0, "ENDBLK"),
                (0, "ENDSEC"),
            ],
        }
        for label, pairs in cases.items():
            with self.subTest(case=label):
                with patch("drawing_io.iter_pairs", side_effect=lambda _p, p=pairs: iter(p)):
                    with self.assertRaises(ValueError):
                        drawing_io.blocks(DUMMY_PATH)
                    with self.assertRaises(ValueError):
                        drawing_io.with_blocks(DUMMY_PATH)

    def test_no_blocks_and_empty_blocks_section(self):
        cases = {
            "empty_stream": [],
            "no_blocks_section": [
                (0, "SECTION"), (2, "ENTITIES"),
                (0, "LINE"), (10, "0"),
                (0, "ENDSEC"),
                (0, "EOF"),
            ],
            "empty_blocks_section": [
                (0, "SECTION"), (2, "BLOCKS"),
                (0, "ENDSEC"),
                (0, "EOF"),
            ],
        }
        for label, pairs in cases.items():
            with self.subTest(case=label):
                _, blks = self._run_both(pairs)
                self.assertEqual(blks, {})

    def test_with_blocks_single_pass_traversal(self):
        pairs = [
            (0, "SECTION"), (2, "TABLES"),
            (0, "TABLE"), (2, "LAYER"),
            (0, "LAYER"), (2, "L1"),
            (0, "ENDTAB"),
            (0, "ENDSEC"),
            (0, "SECTION"), (2, "BLOCKS"),
            (0, "BLOCK"), (2, "B1"),
            (0, "LINE"), (10, "1"),
            (0, "ENDBLK"),
            (0, "ENDSEC"),
            (0, "SECTION"), (2, "ENTITIES"),
            (0, "INSERT"), (2, "B1"),
            (0, "ENDSEC"),
            (0, "EOF"),
        ]
        yielded = 0

        def one_shot(_path):
            nonlocal yielded
            for item in pairs:
                yielded += 1
                yield item

        with patch("drawing_io.iter_pairs", side_effect=one_shot) as mock_iter:
            (tables, entities), blks = drawing_io.with_blocks(DUMMY_PATH)

        mock_iter.assert_called_once_with(DUMMY_PATH)
        self.assertEqual(yielded, len(pairs))
        self.assertEqual(len(tables["LAYER"]), 1)
        self.assertEqual(len(entities), 1)
        self.assertEqual(blks, {"B1": [{"kind": "LINE", "tags": [(10, "1")]}]})

    def test_install_skill_lifecycle(self):
        import tempfile
        import install_skill

        repo_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            dest = base / "gb-mechanical-drawing"
            dry = install_skill.install_skill(dest, dry_run=True, repo_root=repo_root)
            self.assertEqual(dry["status"], "DRY_RUN")
            self.assertFalse(dest.exists())

            full = install_skill.install_skill(dest, repo_root=repo_root)
            self.assertEqual(full["status"], "INSTALLED")
            self.assertTrue((dest / "SKILL.md").is_file())
            self.assertTrue((dest / install_skill.MANIFEST_NAME).is_file())
            self.assertTrue((dest / "scripts" / "regression_blocks.py").is_file())
            self.assertFalse((dest / ".git").exists())

            with self.assertRaisesRegex(ValueError, "--force"):
                install_skill.install_skill(dest, repo_root=repo_root)

            # Minimal upgrade omits regressions & fixtures while preserving user custom file
            custom = dest / "my_notes.txt"
            custom.write_text("keep me", encoding="utf-8")
            upg = install_skill.install_skill(dest, minimal=True, force=True, repo_root=repo_root)
            self.assertEqual(upg["status"], "INSTALLED")
            self.assertFalse((dest / "scripts" / "regression_blocks.py").exists())
            self.assertFalse((dest / "scripts" / "_synthetic_fixtures.py").exists())
            self.assertTrue(custom.is_file())
            import validate_repo
            self.assertTrue((dest / "references" / "fixtures").is_dir())
            self.assertTrue(validate_repo.validate(dest)["passed"])

            un = install_skill.uninstall_skill(dest, repo_root=repo_root)
            self.assertEqual(un["status"], "REMOVED")
            self.assertFalse((dest / "SKILL.md").exists())
            self.assertTrue(custom.is_file())

    def test_validate_repo_passes(self):
        import validate_repo

        repo_root = Path(__file__).resolve().parents[1]
        res = validate_repo.validate(repo_root)
        self.assertTrue(res["passed"], res["failures"])


if __name__ == "__main__":
    unittest.main()
