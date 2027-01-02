"""Rigid change of the viewing frame, never a change to the source STEP."""
import math


def verify_policy(plan):
    """Check the signed STEP basis independently of candidate enumeration."""
    from _common import require
    policy = plan["job"].get("view_policy","auto")
    if policy=="auto":
        return
    expected = {"fixed":0, "x_up":90, "y_down":180, "x_down":-90}[policy]
    require(plan.get("rotation_z",0)==expected and
            all(a.get("rotation_z",0)==expected for a in plan["attempts"]),
            "VIEW_POLICY_VIOLATION")


def rotate(body,degrees):
    from OCP.gp import gp_Ax1,gp_Pnt,gp_Dir,gp_Trsf
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    transform = gp_Trsf()
    transform.SetRotation(gp_Ax1(gp_Pnt(0,0,0),gp_Dir(0,0,1)),math.radians(degrees))
    return BRepBuilderAPI_Transform(body,transform,True).Shape()


def interference(model,inv):
    """An axis cannot share the ink of a hidden wall in the thickness view."""
    from round_layout import GAP
    axes = {model["center_mm"][0]}
    walls = []
    for bore in inv["bores"]:
        x = bore["offset_mm"][0]
        r = bore["stages"][0]["diameter_mm"]/2
        axes.add(x)
        walls.extend([x-r,x+r])
    return any(abs(x-wall)<GAP+.25 for x in axes for wall in walls)


def rotations(model,inv):
    x,y = model["center_mm"]
    angles = [math.degrees(math.atan2(v-y,u-x)) for b in inv["bores"]
              for u,v in [b["offset_mm"]] if math.hypot(u-x,v-y)>1e-5]
    if angles:
        turn = round(-math.remainder(min(angles,key=abs),360/len(angles)),5)
        # Align a member, or use secondary directions inside a pitch.
        for q in dict.fromkeys([turn,round(turn+135/len(angles),5),round(turn+120/len(angles),5),
                                 round(turn+180/len(angles),5)]):
            if 0<abs(q)<=180:
                yield q
