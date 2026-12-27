"""Run targeted rule mutations on disposable copies. Requires the full OCP environment."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
# M19 follows the endpoint check moved out of release_gate in 8.1.1.
CASES = [
    ('M01', 'audit_gb_drawing.py', '        if not touch[2]:\n            issues.append(f"Datum triangle apex does not connect to stem line: {ds[\'pts\']}")', '        if False and not touch[2]:\n            issues.append(f"Datum triangle apex does not connect to stem line: {ds[\'pts\']}")'),
    ('M02', 'audit_gb_drawing.py', '    if bad_heights:\n        issues.append(f"Non-GB text heights found: {dict(bad_heights)}")', '    if False and bad_heights:\n        issues.append(f"Non-GB text heights found: {dict(bad_heights)}")'),
    ('M03', 'audit_gb_drawing.py', '    if cn_under_min:\n        issues.append(\n            f"Chinese text below minimum GB height', '    if False and cn_under_min:\n        issues.append(\n            f"Chinese text below minimum GB height'),
    ('M04', 'audit_gb_drawing.py', '    if weld_hits:\n        issues.append(f"Welded-assembly text/symbol found in monolithic part drawing: {weld_hits}")', '    if False and weld_hits:\n        issues.append(f"Welded-assembly text/symbol found in monolithic part drawing: {weld_hits}")'),
    ('M05', 'audit_gb_drawing.py', '    if border_overflows:\n        issues.append(\n            f"Inner-frame border overflow', '    if False and border_overflows:\n        issues.append(\n            f"Inner-frame border overflow'),
    ('M06', 'audit_gb_drawing.py', '    if tb_bom_invasions:\n        issues.append(\n            f"Title-Block/BOM zone invasion', '    if False and tb_bom_invasions:\n        issues.append(\n            f"Title-Block/BOM zone invasion'),
    ('M07', 'audit_gb_drawing.py', '            if min_d > 0.25:\n                issues.append(\n                    f"Contour overshoot/dangling stub on {contour_label}:', '            if False and min_d > 0.25:\n                issues.append(\n                    f"Contour overshoot/dangling stub on {contour_label}:'),
    ('M08', 'audit_gb_drawing.py', '            if math.hypot(ax - cx, ay - cy) < 0.72 * rc:\n                issues.append(\n                    f"Arrowhead at ({ax:.2f}, {ay:.2f}) pierces inside circle', '            if False and math.hypot(ax - cx, ay - cy) < 0.72 * rc:\n                issues.append(\n                    f"Arrowhead at ({ax:.2f}, {ay:.2f}) pierces inside circle'),
    ('M09', 'audit_gb_drawing.py', '            if txh != gb_fs_handle:\n                issues.append(\n                    f"Dimension font mismatch:', '            if False and txh != gb_fs_handle:\n                issues.append(\n                    f"Dimension font mismatch:'),
    ('M10', 'audit_gb_drawing.py', '    for idx, (bx0, by0, bx1, by1) in enumerate(gdt_boxes):', '    return\n    for idx, (bx0, by0, bx1, by1) in enumerate(gdt_boxes):'),
    ('M11', 'audit_gb_drawing.py', '                if _segs_strictly_cross(\n                    balloon_leaders[i][0],', '                if False and _segs_strictly_cross(\n                    balloon_leaders[i][0],'),
    ('M12', 'audit_gb_drawing.py', '                issues.append(\n                    f"Text overlap: \'{t1}\' overlaps \'{t2}\'', '                if False: issues.append(\n                    f"Text overlap: \'{t1}\' overlaps \'{t2}\''),
    ('M13', 'audit_gb_drawing.py', '    if explicit_lw_count > 0 and profile.strict_2to1_lineweight:', '    if False and explicit_lw_count > 0 and profile.strict_2to1_lineweight:'),
    ('M14', 'audit_gb_drawing.py', '    if layer0_kinds:\n        total_l0 = sum(layer0_kinds.values())', '    if False and layer0_kinds:\n        total_l0 = sum(layer0_kinds.values())'),
    ('M15', 'sheet_scan.py', "        if not outer.covers(geom):\n            issues.append(dict(rule='FRAME',a=obj['id'],b=''))", "        if False and not outer.covers(geom):\n            issues.append(dict(rule='FRAME',a=obj['id'],b=''))"),
    ('M16', 'sheet_scan.py', "        for zid,z in inner:\n            if geom.intersects(z):\n                issues.append(dict(rule='ZONE',a=obj['id'],b=zid))", "        for zid,z in inner:\n            if False and geom.intersects(z):\n                issues.append(dict(rule='ZONE',a=obj['id'],b=zid))"),
    ('M17', 'collision_index.py', '            if inter.length > ins:\n                add("OVERLAP", lines[i][0], lines[j][0])', '            if inter.length > 1000.0:\n                add("OVERLAP", lines[i][0], lines[j][0])'),
    ('M18', 'release_gate.py', '        findings = [f"UNDECLARED_FILE: {name}" for name in sorted(inventory.keys() - expected)]', '        findings = []'),
    ('M19', 'dimension_values.py', '    if derived is not None and (not math.isfinite(derived) or\n                                not math.isclose(measured, derived, abs_tol=1e-5, rel_tol=0)):\n        return "DXF_MEASUREMENT_ENDPOINT_MISMATCH"', '    if False and derived is not None:\n        return "DXF_MEASUREMENT_ENDPOINT_MISMATCH"'),
    ('M20', 'direct_diameter.py', "        if not spans(lines,a,b,PLOT):errors.append('PDF_SPAN')", "        if False and not spans(lines,a,b,PLOT):errors.append('PDF_SPAN')"),
    ('M21', 'direct_diameter.py', "        if ph!=[1,1]:errors.append('PDF_ARROWS')", "        if False and ph!=[1,1]:errors.append('PDF_ARROWS')"),
    ('M22', 'visible_edges.py', '    return dict(ok=dxf["ok"] and pdf["ok"] and not ink["missed"],', '    return dict(ok=dxf["ok"] and pdf["ok"] and True,'),
    ('M23', 'hole_projection.py', '            if any(v[0]-u[1] > MAX_GAP for u, v in zip(merged, merged[1:])):\n                return "missing dash"', '            if False and any(v[0]-u[1] > MAX_GAP for u, v in zip(merged, merged[1:])):\n                return "missing dash"'),
    ('M24', 'dimension_network.py', '        if _exceeds_tol(value, exp_diff, tol_val, exp_scale):\n            wrong.append(row_id)\n            continue\n\n        if is_ref:\n            references.append(row_id)\n            continue', '        if is_ref:\n            references.append(row_id)\n            continue\n\n        if _exceeds_tol(value, exp_diff, tol_val, exp_scale):\n            wrong.append(row_id)\n            continue'),
]


def run():
    report = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for src in HERE.glob("*.py"):
            shutil.copyfile(src, root/src.name)
        def execute(names):
            return subprocess.run([sys.executable, "-B", "-m", "unittest", *names],
                                  cwd=root, capture_output=True, encoding="utf8", timeout=120,
                                  env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"))

        def case_name(code):
            cls = ("regression_step.IntegrityGeometryTests" if code in ("M22", "M24")
                   else "regression_rules.Rules")
            return cls + ".test_" + code.lower()

        controls = execute([case_name(k) for k, *_ in CASES])
        if controls.returncode or "Ran 24 tests" not in controls.stderr or not controls.stderr.rstrip().endswith("OK"):
            raise RuntimeError("unmodified controls failed: " + controls.stderr[-1200:])
        for code, module, before, after in CASES:
            path = root/module
            text = path.read_text(encoding="utf8")
            record = dict(id=code, module=module, status="INVALID_TARGET", matches=text.count(before))
            report.append(record)
            if record["matches"] != 1 or before == after:
                continue
            mutant = text.replace(before, after)
            try:
                compile(mutant, module, "exec")
            except SyntaxError:
                record["status"] = "INVALID_SYNTAX"
                continue
            path.write_text(mutant, encoding="utf8", newline="\n")
            try:
                record["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
                proc = execute([case_name(code)])
                if (proc.returncode == 1 and "Ran 1 test " in proc.stderr and
                        "FAILED (failures=1)" in proc.stderr and "AssertionError" in proc.stderr
                        and "FAIL: test_" + code.lower() in proc.stderr):
                    record.update(status="KILLED", failure=next(
                        s[:180] for s in proc.stderr.splitlines() if "AssertionError" in s))
                elif proc.returncode == 0 and proc.stderr.rstrip().endswith("OK"):
                    record["status"] = "SURVIVED"
                else:
                    record["status"] = "EXECUTION_ERROR"
                    record["error"] = proc.stderr[-300:]
            finally:
                shutil.copyfile(HERE/module, path)
    return report


if __name__ == "__main__":
    rows = run()
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    raise SystemExit(int(any(r["status"] != "KILLED" for r in rows)))
