"""Plan checks, never grant acceptance. Paths in the result are local evidence."""
import argparse
import json
import sys

from cad_environment import BASE, discover
from drawing_fonts import SHX, TTF, parse_profile, resolve
from font_inventory import inventory

MODES = {"autocad": "autocad_native", "dual": "dual_cad", "caxa": "caxa_exchange",
         "pdf": "pdf_delivery", "neutral": "neutral_review"}
SOURCES = {"skill": "gb_skill", "solidworks": "solidworks", "autocad": "autocad_iso",
           "caxa": "caxa", "unknown": "auto"}
FONT_NAMES = {"shx": SHX, "仿宋": TTF, "fangsong": TTF}
HELP = {
    "EXCHANGE_COPY": "为打开与另存提供隔离交换副本。",
    "DEPENDENCY": "确认使用正确的 Python 环境，按依赖清单核对缺失模块。",
    "FAMILY_MISMATCH": "文件与要求的字体族不符，核对映射，禁止自动替换。",
    "MISSING_GLYPHS": "查看缺失字符清单并核对字体版本。",
    "CAXA_FONT_REVIEW": "核对接收端字库指纹与实际显示，不自动复制。",
    "MISSING": "核对安装与字体文件，指定可信本地路径，不自动替换。",
    "SESSION_ACTIVE": "等待会话空闲，勿接管已打开的 CAD。",
    "SESSION_UNKNOWN": "先确认会话占用，勿自动启动。",
    "SELECT_VERSION": "指定唯一目标版本，核对 COM 实际指向。",
    "COM_TARGET_MISMATCH": "核对当前 COM 注册与目标版本，不自动更改注册。",
    "NAME_CONFLICT": "检查同名文件指纹及搜索顺序。",
    "OUTSIDE_SEARCH_PATH": "文件只在外部目录找到，需确认目标 CAD 实际能绑定。",
    "NO_FONTTOOLS": "缺少可选 fonttools，不能确认字体族与字符映射。",
    "CAXA_REQUIRED": "保留静态检查，在指定 CAXA 环境补做打开与编辑实测。",
    "NATIVE_UNAVAILABLE": "核实 Windows、AutoCAD COM、pywin32 和会话状态。",
    "CUSTOM_TEMPLATE": "该模板未验证自定义字体，需单独核准字形和排版。",
    "NEED_EXPORT": "提供同名 DXF/PDF 或先在受控原生环境导出。",
    "FONT_CONFLICT": "指定字体与强制规范不符，请确认优先要求。",
    "PROFILE_REQUIRED": "提供学校或企业规范字体。",
    "INVALID_DIRECTORY": "修正无效或不可访问的字体目录。",
    "UNSUPPORTED_TARGET": "请指定可执行的交付格式或改为离线审图。",
}


def select_font(font, standard, project):
    for source, value in (("user", font), ("standard", standard), ("project", project)):
        if value is not None and value != "auto":
            profile = FONT_NAMES.get(value.casefold(), value) if isinstance(value, str) else value
            resolve(profile)
            return source, profile
    return "default", SHX


def plan(*, task, target, source=None, font="auto", standard=None, project=None,
         template="general", output=None, printing=False, step=False, extra=(),
         catalog=False, overrides=None, text="", environment=None):
    if task not in ("author", "review") or template not in ("general", "round", "plate", "section_shx"):
        raise ValueError("invalid task or template")
    mode = MODES.get(target, target)
    if mode not in (*MODES.values(), "custom"):
        raise ValueError("unknown target")
    author = task == "author"
    source = source or ("skill" if author else "unknown")
    if source not in SOURCES:
        raise ValueError("unknown source")
    pdf = mode == "pdf_delivery"
    neutral = mode == "neutral_review"
    output = output or ("pdf" if pdf else "dxf" if neutral or not author else "dwg")
    if output not in ("dwg", "dxf", "pdf"):
        raise ValueError("invalid format")
    exchange = mode in ("dual_cad", "caxa_exchange")
    dual = mode == "dual_cad"
    native = author or mode in ("autocad_native", "dual_cad") or (mode == "custom" and output == "dwg")
    env = environment if environment is not None else discover(caxa=exchange, overrides=overrides)
    ac = env["applications"]["autocad"]
    cx = env["applications"].get("caxa")
    reason, chosen = select_font(font, standard, project)
    spec = resolve(chosen)
    known = author or source == "skill" or reason != "default" or template == "section_shx"
    shx = known and chosen == SHX
    disk = template == "round"
    needs_step = step or disk or template=="plate"
    resources = inventory(env, chosen, extra=extra, exchange=exchange and bool(cx),
                          catalog=catalog, text=text) if known or catalog else None
    blockers, gaps, checks = [], [], {}

    def problem(key, hard=False, detail=""):
        group = blockers if hard else gaps
        group.append(dict(code=key, detail=detail, action=HELP.get(key, "核对该项资源或实测证据后复核。")))

    if (neutral and (author or output == "dwg")) or (pdf and output != "pdf") or (exchange and output == "pdf"):
        problem("UNSUPPORTED_TARGET", True)
    if mode == "custom" and reason == "default":
        problem("PROFILE_REQUIRED", True)
    if reason == "user" and standard not in (None, "auto") and chosen != select_font(None, standard, None)[1]:
        problem("FONT_CONFLICT", True)
    if ((disk or template=="plate") and spec.name == "custom") or (template == "section_shx" and not shx):
        problem("CUSTOM_TEMPLATE", True)
    if sys.version_info < (3, 11):
        problem("PYTHON_311_REQUIRED", True)
    for package in (*BASE, *(("OCP",) if needs_step else ())):
        if not env["dependencies"].get(package):
            problem("DEPENDENCY", True, package)
    ac_ok = env["platform"] == "win32" and ac["state"] == "READY"
    cx_ok = bool(cx and env["platform"] == "win32" and cx["state"] == "READY")
    if native and not ac_ok:
        problem("NATIVE_UNAVAILABLE", author, ac["reason"])
        if ac["reason"] in HELP:
            problem(ac["reason"], author, "autocad")
    if env.get("warnings") and (native or exchange):
        problem("ENVIRONMENT_INCOMPLETE", author, ",".join(env["warnings"]))
    if exchange and not cx_ok:
        problem("CAXA_REQUIRED", False, cx["reason"] if cx else "MISSING")
    if known:
        if resources["invalid_directories"]:
            problem("INVALID_DIRECTORY", author)
        for row in resources["required"]:
            if row["reason"] not in ("HEADER_ONLY", "CMAP_ONLY"):
                problem(row["reason"], author, row["file"])
        for row in resources.get("exchange", []):
            if not row["same_bytes"] or row["reason"] != "HEADER_ONLY":
                problem("CAXA_FONT_REVIEW", False, row["file"])
    elif exchange:
        problem("IDENTIFY_SOURCE_FONT")
    if exchange and not author and output == "dxf":
        problem("EXCHANGE_COPY", False, "仅在提供独立 DWG 副本后调用桥接器")
    if not author and output == "dwg":
        problem("NEED_EXPORT")
    if not author and output == "pdf":
        problem("PDF_ONLY", False, "纸面复核无法证明实体、样式绑定或可编辑性")
    profile = "gb_skill" if author else SOURCES[source]
    legacy = (exchange and shx) or template == "section_shx"
    paper = printing or pdf or author or output == "pdf"
    def check(key, active=True, method="static", available=True):
        checks[key] = dict(status="UNVERIFIED" if active else "NOT_APPLICABLE",
                           method=method, required=active,
                           route=("pending" if available else "unavailable") if active else "outside_scope",
                           reason="" if active else f"{mode}/{template}/{spec.name if known else 'source'}")
    check("gb_strict")
    check("geometry_dimensions")
    check("font_binding", method="style_and_references")
    check("engineering_symbols")
    check("layout_envelope")
    check("native_readback", native, "AutoCAD", ac_ok)
    check("caxa_dual_shx", exchange and shx)
    check("template_shx", template == "section_shx")
    check("exchange_styles", exchange, "style_fields_and_display")
    check("caxa_open", exchange, "CAXA", cx_ok)
    check("caxa_save", exchange, "CAXA", cx_ok)
    check("bidirectional_dimensions", dual, "edit_save_reopen", ac_ok and cx_ok)
    check("print_scale_clip_glyphs", paper, "paper")
    check("caxa_print", exchange and printing, "CAXA", cx_ok)
    check("editability", native or exchange, "reopen")
    check("step_geometry", needs_step)
    flags = ["--profile", profile]
    if legacy:
        flags.append("--caxa-compat")
    review = ["review_sheet.py", "{dxf}", *flags]
    options = {"font_profile": chosen} if known else {}
    if known:
        review += ["--font-profile", json.dumps(chosen, ensure_ascii=False)
                   if isinstance(chosen, dict) else chosen]
    if needs_step:
        review += ["--step", "{step}"]
    if template=="plate":
        review += ["--checks", "{plate_checks}"]
    if disk:
        review += ["--checks", "{round_checks}", "--native-receipt", "{native_receipt}"]
    steps = [review, ["audit_gb_drawing.py", "{dxf}", "--strict", "--no-write", *flags]]
    if paper:
        steps.append(["render_inspection.py", "{pdf}", "--out-dir", "{new_directory}"])
    if not author and output == "pdf":
        steps = steps[-1:]
        for key in ("gb_strict", "geometry_dimensions", "font_binding", "template_shx",
                    "step_geometry", "native_readback", "editability", "exchange_styles",
                    "caxa_dual_shx", "caxa_open", "caxa_save", "caxa_print", "bidirectional_dimensions"):
            if checks[key]["required"]:
                checks[key]["route"] = "unavailable"
    if exchange and cx_ok and (author or output == "dwg") and not blockers:
        steps.append(["caxa_bridge.py", "open", "{exchange_copy.dwg}", "--caxa-exe", cx["exe"]])
    backend = "cad_session" if author else "paper_review" if output == "pdf" else "offline_review"
    return dict(schema=1, preflight="BLOCKED" if blockers else "PARTIAL" if gaps else "READY",
                acceptance="UNVERIFIED", task=task, target=mode, source=source, format=output,
                profile=profile, template=template, backend=backend, environment=env,
                font=dict(selection=reason if known else "inspect_source", options=options, resources=resources),
                checks=checks, commands=steps, blockers=blockers, gaps=gaps)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["plan"])
    for name in ("task", "target"):
        ap.add_argument("--"+name, required=True)
    for name in ("source", "standard", "project"):
        ap.add_argument("--"+name)
    ap.add_argument("--template", default="general")
    ap.add_argument("--format", dest="output")
    ap.add_argument("--font", default="auto")
    ap.add_argument("--text", default="")
    ap.add_argument("--font-dir", dest="extra", action="append", default=[])
    for name in ("printing", "step", "catalog", "json"):
        ap.add_argument("--"+name, action="store_true")
    for name in ("autocad", "solidworks", "caxa"):
        ap.add_argument("--"+name+"-exe")
    args = vars(ap.parse_args())
    args.pop("command")
    args.pop("json")
    args["overrides"] = {}
    for name in ("autocad", "solidworks", "caxa"):
        value = args.pop(name+"_exe")
        if value is not None:
            args["overrides"][name] = value
    try:
        for k in ("font", "standard", "project"):
            args[k] = parse_profile(args[k])
        result = plan(**args)
    except (ValueError, OSError, TypeError) as exc:
        result = dict(preflight="BLOCKED", acceptance="UNVERIFIED", error=str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))
    return {"READY": 0, "PARTIAL": 1, "BLOCKED": 2}[result["preflight"]]


if __name__ == "__main__":
    raise SystemExit(main())
