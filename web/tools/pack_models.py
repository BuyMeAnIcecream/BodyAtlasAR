"""Pack skin.ply, brain.ply and tumor.ply for the page.

    pip install trimesh usd-core pillow
    python pack_models.py out/ ../models/

Writes head.glb (raw; `npm run models` squeezes it) for the browser and
head.usdz for the iPhone's own AR viewer. That viewer has no sliders, so the head
comes with a small board of buttons: solid, see-through or off for skin and brain.
Tapping the skin or brain takes it away, and tapping the tumor brings both back.
"""
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageFont
from pxr import Gf, Kind, Sdf, Usd, UsdGeom, UsdShade, UsdUtils, Vt

# base colour (linear), roughness
LOOK = {"skin": ((.46, .28, .20), .62),
        "brain": ((.56, .30, .27), .5),
        "tumor": ((.85, .22, .02), .4)}
CLEAR = {"skin": .28, "brain": .3}  # how solid the see-through copies are
FONT = "/System/Library/Fonts/Helvetica.ttc"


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
    return 1 - .86 * np.clip(sunk / np.percentile(sunk, 92), 0, 1) ** .9


def glb(meshes, path):
    scene = trimesh.Scene()
    for name, m in meshes.items():
        colour, rough = LOOK[name]
        m = m.copy()
        shade = groove_shade(m) if name == "brain" else None
        m.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
            name=name, baseColorFactor=[*colour, 1.0], metallicFactor=0.0, roughnessFactor=rough))
        if shade is not None:
            m.visual.vertex_attributes["color"] = np.c_[np.repeat(np.uint8(shade * 255)[:, None], 3, 1),
                                                        np.full(len(shade), 255, np.uint8)]
        scene.add_geometry(m, node_name=name, geom_name=name)
    path.write_bytes(scene.export(file_type="glb", include_normals=True))


def attr(prim, name, kind, value, uniform=True):
    args = (False, Sdf.VariabilityUniform) if uniform else (False,)
    prim.CreateAttribute(name, kind, *args).Set(value)


def visibility(stage, path, kind, targets, seconds):
    """Show or hide some parts, fading over a moment."""
    T, D = Sdf.ValueTypeNames.Token, Sdf.ValueTypeNames.Double
    prim = stage.DefinePrim(path, "Preliminary_Action")
    prim.CreateRelationship("affectedObjects").SetTargets(targets)
    for n, v in (("info:id", "Visibility"), ("type", kind), ("motionType", "none"),
                 ("easeType", "inout"), ("style", "basic")):
        attr(prim, n, T, v)
    attr(prim, "duration", D, seconds, False)
    attr(prim, "moveDistance", D, 0.0, False)


def behavior(stage, scope, name, tapped, show, hide, seconds=.4):
    """When `tapped` is tapped (or, if it is None, when AR starts), show and hide parts."""
    T = Sdf.ValueTypeNames.Token
    base = scope.AppendChild(name)
    prim = stage.DefinePrim(base, "Preliminary_Behavior")
    attr(prim, "exclusive", Sdf.ValueTypeNames.Bool, False)
    trigger = stage.DefinePrim(base.AppendChild("When"), "Preliminary_Trigger")
    if tapped is None:
        attr(trigger, "info:id", T, "SceneTransition")
        attr(trigger, "type", T, "enter")
    else:
        attr(trigger, "info:id", T, "TapGesture")
        trigger.CreateRelationship("affectedObjects").SetTargets([tapped])
    both = stage.DefinePrim(base.AppendChild("Do"), "Preliminary_Action")
    attr(both, "info:id", T, "Group")
    attr(both, "type", T, "parallel")
    attr(both, "loops", Sdf.ValueTypeNames.Bool, False, False)
    attr(both, "performCount", Sdf.ValueTypeNames.Int, 1, False)
    steps = []
    for kind, targets in (("show", show), ("hide", hide)):
        if targets:
            steps.append(both.GetPath().AppendChild(kind.capitalize()))
            visibility(stage, steps[-1], kind, targets, seconds)
    both.CreateRelationship("actions").SetTargets(steps)
    prim.CreateRelationship("triggers").SetTargets([trigger.GetPath()])
    prim.CreateRelationship("actions").SetTargets([both.GetPath()])


def picture_node(mat, name, file, st, space):
    tex = UsdShade.Shader.Define(mat.GetPrim().GetStage(), mat.GetPath().AppendChild(name))
    tex.CreateIdAttr("UsdUVTexture")
    tex.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(file)
    tex.CreateInput("sourceColorSpace", Sdf.ValueTypeNames.Token).Set(space)
    tex.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(st)
    for edge in ("wrapS", "wrapT"):
        tex.CreateInput(edge, Sdf.ValueTypeNames.Token).Set("clamp")
    return tex


def material(stage, path, colour, rough, opacity=1.0, picture=None, folds=None):
    """`picture` glows by itself, so words read the same in any room. `folds` is
    a pair of strips for the brain: its colour, and how much light gets in."""
    F, C = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f
    mat = UsdShade.Material.Define(stage, path)
    shader = UsdShade.Shader.Define(stage, mat.GetPath().AppendChild("Surface"))
    shader.CreateIdAttr("UsdPreviewSurface")
    shader.CreateInput("diffuseColor", C).Set(Gf.Vec3f(*colour))
    shader.CreateInput("roughness", F).Set(rough)
    shader.CreateInput("metallic", F).Set(0.0)
    if opacity < 1:
        shader.CreateInput("opacity", F).Set(opacity)
    if picture or folds:
        st = UsdShade.Shader.Define(stage, mat.GetPath().AppendChild("St"))
        st.CreateIdAttr("UsdPrimvarReader_float2")
        st.CreateInput("varname", Sdf.ValueTypeNames.String).Set("st")
        st = st.CreateOutput("result", Sdf.ValueTypeNames.Float2)
        rgb = lambda tex: tex.CreateOutput("rgb", Sdf.ValueTypeNames.Float3)
    if picture:
        shader.CreateInput("emissiveColor", C).ConnectToSource(rgb(picture_node(mat, "Picture", picture, st, "sRGB")))
    if folds:
        shader.CreateInput("diffuseColor", C).ConnectToSource(rgb(picture_node(mat, "Colour", folds[0], st, "sRGB")))
        shader.CreateInput("occlusion", F).ConnectToSource(
            picture_node(mat, "Light", folds[1], st, "raw").CreateOutput("r", F))
    mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    return mat


def mesh(stage, path, v, f, n, mat, uv=None):
    geo = UsdGeom.Mesh.Define(stage, path)
    geo.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(np.asarray(v, np.float32)))
    geo.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.full(len(f), 3, np.int32)))
    geo.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(np.asarray(f, np.int32).ravel()))
    geo.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(np.asarray(n, np.float32)))
    geo.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    geo.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
    geo.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(*map(float, v.min(0))), Gf.Vec3f(*map(float, v.max(0)))]))
    if uv is not None:
        UsdGeom.PrimvarsAPI(geo).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex).Set(
            Vt.Vec2fArray.FromNumpy(np.asarray(uv, np.float32)))
    UsdShade.MaterialBindingAPI.Apply(geo.GetPrim()).Bind(mat)


def tile(w, h, deep=.006, r=.008):
    """A rounded slab lying in x and y with its front at z = 0."""
    a = np.linspace(0, np.pi / 2, 9)
    rim = np.concatenate([np.c_[cx + r * np.cos(a + t), cy + r * np.sin(a + t)] for cx, cy, t in (
        (w / 2 - r, h / 2 - r, 0), (r - w / 2, h / 2 - r, np.pi / 2),
        (r - w / 2, r - h / 2, np.pi), (w / 2 - r, r - h / 2, 1.5 * np.pi))])
    k = len(rim)
    out = rim / np.linalg.norm(rim, axis=1)[:, None]
    i, j = np.arange(k), np.roll(np.arange(k), -1)
    z = lambda d: np.full((k, 1), -d)
    v = np.r_[np.c_[rim, z(0)], np.c_[rim, z(deep)], np.c_[rim, z(0)], np.c_[rim, z(deep)]]
    n = np.r_[np.tile([0, 0, 1.], (k, 1)), np.tile([0, 0, -1.], (k, 1)), np.c_[out, z(0)], np.c_[out, z(0)]]
    fan = np.c_[np.zeros(k - 2, int), np.arange(1, k - 1), np.arange(2, k)]
    f = np.r_[fan, fan[:, ::-1] + k, np.c_[i + 2 * k, i + 3 * k, j + 3 * k], np.c_[i + 2 * k, j + 3 * k, j + 2 * k]]
    return v, f, n, v[:, :2] / [w, h] + .5


def words(text, w, h, path, button):
    """The picture on a tile."""
    size = (int(w * 8000), int(h * 8000))
    back, ink = ((226, 164, 92), (27, 18, 5)) if button else ((21, 23, 26), (236, 234, 230))
    img = Image.new("RGB", size, back)
    font = ImageFont.truetype(FONT, int(size[1] * .27))
    ImageDraw.Draw(img).text((size[0] / 2, size[1] / 2), text, ink, font, anchor="mm")
    img.save(path)


def strips(colour, folder, steps=256):
    """Apple's viewer ignores colours stored on the points, so the brain's fold
    shading goes in as two thin pictures running from dark to full: one of the
    colour and one of how much of the room's light gets in. Each point's shade
    is how far along them it reads."""
    shade = np.linspace(0, 1, steps)[:, None]
    c = shade * np.array(colour)
    srgb = np.where(c <= .0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - .055)
    files = os.path.join(folder, "BrainColour.png"), os.path.join(folder, "BrainLight.png")
    Image.fromarray(np.uint8(np.tile(srgb * 255 + .5, (4, 1, 1)))).save(files[0])
    Image.fromarray(np.uint8(np.tile(shade * 255 + .5, (4, 1, 3)))).save(files[1])
    return files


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
            attr(scene, n, Sdf.ValueTypeNames.Token, v)
        at = scene.GetPath().AppendChild
        parts = {}
        for name, m in meshes.items():
            colour, rough = LOOK[name]
            v, f, n, uv, folds = m.vertices, m.faces, m.vertex_normals, None, None
            if name == "brain":
                folds = strips(colour, tmp)
                # stay half a step inside the strips' ends
                uv = np.c_[.5 / 256 + groove_shade(m) * (255 / 256), np.full(len(v), .5)]
            # the see-through copy shares its shape with the solid one inside the file
            for look, opacity in {"Solid": 1.0, **({"Clear": CLEAR[name]} if name in CLEAR else {})}.items():
                part = f"{name.capitalize()}{look}"
                UsdGeom.Xform.Define(stage, at(part))
                mat = material(stage, f"/Root/Materials/{part}", colour, rough, opacity, folds=folds)
                mesh(stage, at(part).AppendChild("Mesh"), v, f, n, mat, uv)
                parts[part] = at(part)

        # A small board in front of the face, leaning back so it reads from above.
        board = UsdGeom.Xform.Define(stage, at("Buttons"))
        board.AddTranslateOp().Set(Gf.Vec3d(0, .036, .225))
        board.AddRotateXOp().Set(-50.0)
        w, h, gap = .078, .046, .006
        moves = {}
        for row, layer_name in enumerate(("Skin", "Brain")):
            y = (h + gap) * (.5 - row)
            for col, text in enumerate((layer_name, "Solid", "See-through", "Off")):
                here = board.GetPath().AppendChild("Button" + layer_name + text.replace("-", ""))
                x = (w + gap) * (col - 1.5)
                UsdGeom.Xform.Define(stage, here).AddTranslateOp().Set(Gf.Vec3d(x, y, 0))
                png = os.path.join(tmp, here.name + ".png")
                words(text, w, h, png, col > 0)
                mat = material(stage, f"/Root/Materials/{here.name}", (0, 0, 0), 1.0, picture=png)
                v, f, n, uv = tile(w, h)
                mesh(stage, here.AppendChild("Mesh"), v, f, n, mat, uv)
                if col:
                    moves[here] = (layer_name, {"Solid": "Solid", "See-through": "Clear", "Off": None}[text])

        scope = at("Behaviors")
        stage.DefinePrim(scope, "Scope")
        behavior(stage, scope, "Start", None, [], [parts["SkinSolid"], parts["BrainClear"]], 0.0)
        for here, (layer_name, look) in moves.items():
            show = [parts[layer_name + look]] if look else []
            hide = [parts[layer_name + o] for o in ("Solid", "Clear") if o != look]
            behavior(stage, scope, "Tap" + here.name[6:], here, show, hide)
        # Tapping the head works too: a layer goes away, and the tumor brings both back.
        for part in ("SkinSolid", "SkinClear", "BrainSolid", "BrainClear"):
            behavior(stage, scope, "Tap" + part + "Itself", parts[part], [], [parts[part]])
        behavior(stage, scope, "TapTumor", parts["TumorSolid"], [parts["SkinClear"], parts["BrainSolid"]], [])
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
