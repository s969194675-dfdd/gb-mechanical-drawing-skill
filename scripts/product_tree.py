"""Read STEP occurrences with XCAF and check placements against the root compound."""

from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool as ST
from OCP.TDF import TDF_Label, TDF_LabelSequence, TDF_Tool
from OCP.TDataStd import TDataStd_Name
from OCP.TCollection import TCollection_AsciiString
from OCP.TopLoc import TopLoc_Location
from pathlib import Path
import step_views as sv
from step_views import require


def attr(label):
    name = TDataStd_Name()
    return name.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(), name) else ""


def label_id(label):
    text = TCollection_AsciiString()
    TDF_Tool.Entry_s(label, text)
    return text.ToCString()


def scan(path):
    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    require(
        reader.ReadFile(str(path.resolve())) == sv.IFSelect_RetDone and reader.Transfer(doc),
        "XCAF import",
    )
    top = TDF_LabelSequence()
    tool.GetFreeShapes(top)
    require(top.Length() == 1, "multiple root products")
    rows = []
    shapes = []

    def walk(label, transform, chain):
        require(len(chain) < 40, "excessive nesting")
        target = TDF_Label()
        if ST.GetReferredShape_s(label, target):
            transform = transform.Multiplied(ST.GetLocation_s(label))
            label = target
        if ST.IsAssembly_s(label):
            children = TDF_LabelSequence()
            ST.GetComponents_s(label, children)
            require(children.Length() > 0, "empty assembly")
            for i in range(1, children.Length() + 1):
                walk(children.Value(i), transform, chain + [i])
        else:
            shape = ST.GetShape_s(label).Moved(transform)
            require(len(list(sv.walk(shape, sv.TopAbs_SOLID))) == 1, "multibody leaf")
            props = sv.GProp_GProps()
            sv.BRepGProp.VolumeProperties_s(shape, props)
            rows.append(
                dict(
                    path="/".join(map(str, chain)),
                    definition=label_id(label),
                    name=attr(label),
                    volume=round(props.Mass(), 6),
                )
            )
            shapes.append(shape)

    root = top.Value(1)
    walk(root, TopLoc_Location(), [1])
    require(len(rows) > 1, "assembly required")
    compound = ST.GetShape_s(root)
    require(
        sorted(sv.bounds(s) for s in sv.walk(compound, sv.TopAbs_SOLID))
        == sorted(sv.bounds(s) for s in shapes),
        "placement mismatch",
    )
    return rows, shapes, compound


if __name__ == "__main__":
    import argparse, json
    from instance_bom import bom

    cli = argparse.ArgumentParser(
        description="Read a STEP assembly and verify instance transforms against the root compound."
    )
    cli.add_argument("step", type=Path)
    cli.add_argument(
        "--contacts",
        action="store_true",
        help="Check small assembly pairs and report matching cylindrical envelopes",
    )
    args = cli.parse_args()
    leaves, solids, root = scan(args.step)
    result = dict(
        file=args.step.name,
        sha256=sv.sha(args.step),
        instances=len(leaves),
        table=bom(leaves),
        leaves=leaves,
    )
    if args.contacts:
        from interface_probe import interfaces

        result["pairs"] = interfaces(leaves, solids)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
