"""Pack skin.ply, brain.ply and tumor.ply for the page.

    pip install trimesh usd-core
    python pack_models.py out/ ../models/

Writes head.glb (raw; `npm run models` squeezes it) for the browser and
head.usdz for the iPhone's own AR viewer. In the viewer you tap the skin and it
fades, tap the brain and it fades, tap the tumor and everything comes back.
"""
import os
import sys
import tempfile
from pathlib import Path

import fast_simplification
import numpy as np
import trimesh
from pxr import Gf, Kind, Sdf, Usd, UsdGeom, UsdShade, UsdUtils, Vt

# base colour (linear), roughness, triangles in the iPhone file
LOOK = {"skin": ((.46, .28, .20), .62, 50000),
        "brain": ((.56, .30, .27), .5, 110000),
        "tumor": ((.85, .22, .02), .4, 8000)}


def groove_shade(m):
    """1 on the ridges, darker down in the folds: how far each point sits below
    the average of its surroundings, at a few sizes."""
    e = m.edges_unique
    count = np.bincount(e.ravel(), minlength=len(m.vertices))[:, None]
    blur, sunk = m.vertices.copy(), np.zeros(len(m.vertices))
    for i in range(1, 41):
        total = np.zeros_like(blur)
        np.add.at(total, e[:, 0], blur[e[:, 1]])
        np.add.at(total, e[:, 1], blur[e[:, 0]])
        blur = total / count
        if i in (5, 15, 40):
            sunk += np.einsum("ij,ij->i", blur - m.vertices, m.vertex_normals)
    return 1 - .8 * np.clip(sunk / np.percentile(sunk, 97), 0, 1) ** .8


def glb(meshes, path):
    scene = trimesh.Scene()
    for name, m in meshes.items():
        colour, rough, _ = LOOK[name]
        m = m.copy()
        shade = groove_shade(m) if name == "brain" else None
        m.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
            name=name, baseColorFactor=[*colour, 1.0], metallicFactor=0.0, roughnessFactor=rough))
        if shade is not None:
            m.visual.vertex_attributes["color"] = np.c_[np.repeat(np.uint8(shade * 255)[:, None], 3, 1),
                                                        np.full(len(shade), 255, np.uint8)]
        scene.add_geometry(m, node_name=name, geom_name=name)
    path.write_bytes(scene.export(file_type="glb", include_normals=True))


def action(stage, path, kind, targets):
    prim = stage.DefinePrim(path, "Preliminary_Action")
    prim.CreateRelationship("affectedObjects").SetTargets(targets)
    token = lambda n, v: prim.CreateAttribute(n, Sdf.ValueTypeNames.Token, False, Sdf.VariabilityUniform).Set(v)
    token("info:id", "Visibility")
    token("type", kind)
    token("motionType", "none")
    token("easeType", "inout")
    token("style", "basic")
    prim.CreateAttribute("duration", Sdf.ValueTypeNames.Double, False).Set(.8)
    prim.CreateAttribute("moveDistance", Sdf.ValueTypeNames.Double, False).Set(0.0)
    return prim


def behavior(stage, scope, name, tapped, kind, targets):
    base = scope.AppendChild(name)
    prim = stage.DefinePrim(base, "Preliminary_Behavior")
    prim.CreateAttribute("exclusive", Sdf.ValueTypeNames.Bool, False, Sdf.VariabilityUniform).Set(False)
    tap = stage.DefinePrim(base.AppendChild("Tap"), "Preliminary_Trigger")
    tap.CreateAttribute("info:id", Sdf.ValueTypeNames.Token, False, Sdf.VariabilityUniform).Set("TapGesture")
    tap.CreateRelationship("affectedObjects").SetTargets([tapped])
    act = action(stage, base.AppendChild("Act"), kind, targets)
    prim.CreateRelationship("triggers").SetTargets([tap.GetPath()])
    prim.CreateRelationship("actions").SetTargets([act.GetPath()])


def usdz(meshes, path):
    with tempfile.TemporaryDirectory() as tmp:
        layer = os.path.join(tmp, "head.usdc")
        stage = Usd.Stage.CreateNew(layer)
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        root = UsdGeom.Xform.Define(stage, "/Root")
        stage.SetDefaultPrim(root.GetPrim())
        Usd.ModelAPI(root).SetKind(Kind.Tokens.assembly)
        scenes = stage.DefinePrim("/Root/Scenes", "Scope")
        Usd.ModelAPI(scenes).SetKind("sceneLibrary")
        scene = UsdGeom.Xform.Define(stage, "/Root/Scenes/Scene").GetPrim()
        scene.SetCustomData({"preliminary_collidesWithEnvironment": False, "sceneName": "Body Atlas"})
        scene.SetMetadata("apiSchemas", Sdf.TokenListOp.CreateExplicit(["Preliminary_AnchoringAPI"]))
        for n, v in (("preliminary:anchoring:type", "plane"), ("preliminary:planeAnchoring:alignment", "horizontal")):
            scene.CreateAttribute(n, Sdf.ValueTypeNames.Token, False, Sdf.VariabilityUniform).Set(v)
        paths = {}
        for name, m in meshes.items():
            colour, rough, faces = LOOK[name]
            v, f = np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.int32)
            if len(f) > faces:
                v, f = fast_simplification.simplify(v, f, target_count=faces, agg=4)
            n = np.asarray(trimesh.Trimesh(v, f, process=False).vertex_normals, np.float32)
            part = scene.GetPath().AppendChild(name.capitalize())
            UsdGeom.Xform.Define(stage, part)
            geo = UsdGeom.Mesh.Define(stage, part.AppendChild("Mesh"))
            geo.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(np.asarray(v, np.float32)))
            geo.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.full(len(f), 3, np.int32)))
            geo.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(np.asarray(f, np.int32).ravel()))
            geo.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(n))
            geo.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
            geo.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
            geo.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(*map(float, v.min(0))), Gf.Vec3f(*map(float, v.max(0)))]))
            mat = UsdShade.Material.Define(stage, f"/Root/Materials/{name.capitalize()}")
            shader = UsdShade.Shader.Define(stage, mat.GetPath().AppendChild("Surface"))
            shader.CreateIdAttr("UsdPreviewSurface")
            shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*colour))
            shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(rough)
            shader.CreateInput("metallic", Sdf.ValueTypeNames.Float).Set(0.0)
            mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
            UsdShade.MaterialBindingAPI.Apply(geo.GetPrim()).Bind(mat)
            paths[name] = part
        scope = scene.GetPath().AppendChild("Behaviors")
        stage.DefinePrim(scope, "Scope")
        behavior(stage, scope, "FadeSkin", paths["skin"], "hide", [paths["skin"]])
        behavior(stage, scope, "FadeBrain", paths["brain"], "hide", [paths["brain"]])
        behavior(stage, scope, "BringBack", paths["tumor"], "show", [paths["skin"], paths["brain"]])
        stage.GetRootLayer().Save()
        if not UsdUtils.CreateNewUsdzPackage(layer, str(path)):
            raise SystemExit("could not write the usdz")


def main(src, out):
    meshes = {n: trimesh.load(Path(src) / f"{n}.ply") for n in LOOK}
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    glb(meshes, out / "head.glb")
    usdz(meshes, out / "head.usdz")


if __name__ == "__main__":
    main(*sys.argv[1:])
