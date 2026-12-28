"""Rebuild the skin, brain and tumor models from the MRBrainTumor1 scan.

    pip install numpy scipy scikit-image SimpleITK trimesh fast-simplification
    python build_models.py MRBrainTumor1.nrrd out/

Writes skin.ply, brain.ply and tumor.ply: life size, in metres, y up, face
towards +z, standing on y = 0. The boundaries come from brightness, and for
the brain's folds from their shape too. They were checked by eye, not by a doctor.
"""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import fast_simplification
import numpy as np
import scipy.ndimage as nd
import SimpleITK as sitk
import trimesh
from skimage.measure import marching_cubes

SPACING = 0.9375  # mm, the scan's own in-plane resolution
TUMOR_SEED = np.s_[121:130, 92:110, 122:142]  # a box inside the tumor (z, y, x)


def ball(r):
    return np.linalg.norm(np.mgrid[-r:r + 1, -r:r + 1, -r:r + 1], axis=0) <= r + .3


def largest(mask):
    labels, _ = nd.label(mask)
    counts = np.bincount(labels.ravel())
    counts[0] = 0
    return labels == counts.argmax()


def fill_slices(mask):
    return np.stack([nd.binary_fill_holes(s) for s in mask])


def close(mask, r, mode="constant"):
    p = r + 4
    return nd.binary_closing(np.pad(mask, p, mode=mode), ball(r))[p:-p, p:-p, p:-p]


def load(path):
    """Read the scan, make the voxels cubes and even out the brightness."""
    im = sitk.Cast(sitk.ReadImage(str(path)), sitk.sitkFloat32)
    size = [int(round(n * s / SPACING)) for n, s in zip(im.GetSize(), im.GetSpacing())]
    im = sitk.Resample(im, size, sitk.Transform(), sitk.sitkBSpline, im.GetOrigin(),
                       (SPACING,) * 3, im.GetDirection(), 0.0)
    a = np.clip(sitk.GetArrayFromImage(im), 0, None)
    head = largest(nd.gaussian_filter(a, 1.0) > 22)
    head = largest(nd.binary_opening(fill_slices(close(head, 4, "edge")), ball(2)))

    mask = sitk.GetImageFromArray(head.astype(np.uint8))
    mask.CopyInformation(im)
    n4 = sitk.N4BiasFieldCorrectionImageFilter()
    n4.SetMaximumNumberOfIterations([30, 30, 20])
    n4.Execute(sitk.Maximum(sitk.Shrink(im, [3] * 3), 1.0), sitk.Shrink(mask, [3] * 3) > 0)
    a = a / np.exp(sitk.GetArrayFromImage(n4.GetLogBiasFieldAsImage(im)))
    tissue = float(np.median(nd.gaussian_filter(a, .6)[nd.distance_transform_edt(head) > 45]))
    return a / tissue, head  # 1.0 is now ordinary brain tissue


def find_tumor(a):
    """The tumor took up the contrast dye, so it is about twice as bright."""
    a = nd.gaussian_filter(a, .6)
    bright = nd.binary_opening(a > .5 * (np.median(a[TUMOR_SEED]) + 1.12), ball(3))
    labels, _ = nd.label(bright)
    counts = np.bincount(labels[TUMOR_SEED].ravel())
    counts[0] = 0
    return nd.binary_fill_holes(labels == counts.argmax())


def ramp(x, low, high):
    return np.clip((x - low) / (high - low), 0, 1)


def to_mesh(field, level, faces, smooth, soften=0):
    """The surface where `field` crosses `level`. With `soften`, the field is
    first redrawn twice as fine and blurred by that many of the finer steps."""
    field = np.pad(field.astype(np.float32), 3)
    cell = 1.0
    if soften:
        coarse = np.array(field.shape)
        field = nd.gaussian_filter(nd.zoom(field, 2, order=1), soften)
        cell = (coarse - 1) / (np.array(field.shape) - 1)
    v, f, _, _ = marching_cubes(field, level)
    v = (v * cell - 3) * SPACING / 1000
    m = trimesh.Trimesh(np.c_[v[:, 2], v[:, 0], -v[:, 1]], f)
    m = max(m.split(only_watertight=False), key=lambda part: len(part.faces))
    if m.volume < 0:
        m.invert()
    trimesh.smoothing.filter_taubin(m, lamb=.5, nu=.53, iterations=smooth)
    if len(m.faces) > faces:
        v, f = fast_simplification.simplify(m.vertices.astype(np.float32), m.faces.astype(np.int32),
                                            target_count=faces, agg=4)
        m = trimesh.Trimesh(v, f)
    return m


def build_skin(a, head):
    m = largest(nd.binary_opening((nd.gaussian_filter(a, .9) > .6) & head, ball(1)))
    m = largest(nd.binary_opening(fill_slices(close(m, 6, "edge")), ball(4)))
    # The scan ends right at the crown, and an echo from the scanner sits on
    # it. Replace the last 11 mm with a rounded cap.
    start, height = 155, 12.0
    m = np.pad(m, ((0, 4), (0, 0), (0, 0)))
    depth = nd.distance_transform_edt(m[start - 1])
    for z in range(start, len(m)):
        u = (z - start + 1) / height
        m[z] = (depth > depth.max() * (1 - np.sqrt(1 - u))) & (depth > 0) if u < 1 else False
    field = nd.gaussian_filter(m.astype(np.float32), .8, mode="nearest")
    cap = nd.gaussian_filter(m.astype(np.float32), 2.5, mode="nearest")
    w = np.clip((np.arange(len(m)) - (start - 16)) / 10, 0, 1)[:, None, None]
    return to_mesh(field * (1 - w) + cap * w, .5, 60000, 12)


def build_brain(a, head, tumor):
    near_tumor = nd.binary_dilation(tumor, ball(3))
    inside = nd.distance_transform_edt(head) > 6
    even = a
    for _ in range(3):
        s = nd.gaussian_filter(even, .6)
        tissue = (s > .72) & (s < 1.45) & inside
        core = largest(nd.binary_erosion(tissue, ball(3)))
        brain = largest((nd.binary_dilation(core, ball(4)) & tissue) | tumor)
        brain = fill_slices(close(brain, 6))
        # What is left of the uneven brightness, measured on brain tissue only.
        w = (nd.binary_erosion(brain, ball(3)) & ~near_tumor & (a > .6) & (a < 2)).astype(np.float32)
        level = nd.gaussian_filter(a * w, 14, truncate=3) / np.maximum(nd.gaussian_filter(w, 14, truncate=3), 1e-4)
        even = a / np.maximum(level, .4)
    brain = largest(nd.binary_opening(brain, ball(4)))

    # Grey matter and the fluid around it are too close in brightness for one
    # threshold to trace the folds: they come out as rows of pits. So look for
    # their shape as well. A fold is a thin dark sheet, and the dye-filled
    # vessels that lie in the folds count as fold too.
    s = nd.gaussian_filter(even, .6)
    depth = nd.distance_transform_edt(np.pad(brain, 1))[1:-1, 1:-1, 1:-1]
    shell = depth < 10  # folds are followed 9 mm in; deeper is solid
    f = np.minimum(s, 1.3)
    f[nd.binary_dilation((s > 1.54) & shell, ball(1)) & (s > 1.27) & shell] = .5
    fold = nd.grey_closing(f, footprint=ball(2)) - f
    solid = ramp(f, .62, .86) * (1 - ramp(fold, .08, .25))
    solid = np.minimum(solid, ramp(nd.gaussian_filter(brain.astype(np.float32), .8), .3, .6))
    solid = np.where(nd.binary_dilation(tumor, ball(1)) | ~shell, 1, solid).astype(np.float32)
    # A dent too small to be a fold is noise.
    dents, _ = nd.label((solid < .5) & nd.binary_erosion(brain, ball(1)))
    small = np.bincount(dents.ravel()) < 200
    small[0] = False
    solid[small[dents]] = 1
    return to_mesh(solid, .5, 160000, 10, soften=2.4)


def build_tumor(tumor):
    return to_mesh(nd.gaussian_filter(tumor.astype(np.float32), .8), .5, 8000, 8)


def main(scan, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    a, head = load(scan)
    tumor = find_tumor(a)
    with ProcessPoolExecutor(3) as pool:
        jobs = {"skin": pool.submit(build_skin, a, head),
                "brain": pool.submit(build_brain, a, head, tumor),
                "tumor": pool.submit(build_tumor, tumor)}
        meshes = {name: job.result() for name, job in jobs.items()}
    low, high = meshes["skin"].bounds
    for name, m in meshes.items():
        m.apply_translation([-(low[0] + high[0]) / 2, -low[1], -(low[2] + high[2]) / 2])
        m.vertex_normals
        m.export(out / f"{name}.ply")
        print(f"{name}: {len(m.faces)} triangles, {m.volume * 1e6:.0f} ml")


if __name__ == "__main__":
    main(*sys.argv[1:])
