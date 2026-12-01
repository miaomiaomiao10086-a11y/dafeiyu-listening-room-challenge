"""Rebuild gait assets from the original GLB. Only 'weights' needs NumPy/SciPy."""
from pathlib import Path
import argparse
import json
import struct
import zlib

from gait import ANGLE_STEP, PATCH, PHASES, STRENGTHS


ROOT = Path(__file__).resolve().parent
DEST = ROOT / "model" / "walk"


def bake_weights():
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components, dijkstra

    raw = (ROOT / "model" / "dafeiyu-002.glb").read_bytes()
    header_size = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20:20+header_size])
    binary = memoryview(raw)[28+header_size:]
    primitive = doc["meshes"][0]["primitives"][0]

    def field(index, dtype, columns):
        accessor = doc["accessors"][index]
        view = doc["bufferViews"][accessor["bufferView"]]
        start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        return np.frombuffer(binary, dtype, accessor["count"] * columns, start).reshape(-1, columns)

    positions = field(primitive["attributes"]["POSITION"], "<f4", 3)
    triangles = field(primitive["indices"], "<u4", 1).reshape(-1, 3)
    # Weld the material's UV seams solely for the surface-distance calculation.
    vertices, lookup = np.unique(positions, axis=0, return_inverse=True)
    lookup = lookup.ravel()
    face = lookup[triangles]
    edges = np.concatenate((face[:, [0,1]], face[:, [1,2]], face[:, [2,0]]))
    edges.sort(axis=1)
    edges = np.unique(edges, axis=0)
    lengths = np.linalg.norm(vertices[edges[:, 0]] - vertices[edges[:, 1]], axis=1)
    graph = coo_matrix((lengths, (edges[:, 0], edges[:, 1])),
                       shape=(len(vertices), len(vertices))).tocsr()
    graph = graph + graph.T
    x, y, z = vertices.T

    def separated_parts(cut, marks):
        ids = np.flatnonzero(cut)
        _, labels = connected_components(graph[ids][:, ids], directed=False)
        seeds = []
        for mark in marks:
            nearest = np.argmin(np.linalg.norm(vertices[ids] - mark, axis=1))
            seeds.extend(ids[labels == labels[nearest]])
        return np.asarray(seeds)

    def surface_distance(seeds, limit):
        return dijkstra(graph, indices=seeds, min_only=True, limit=limit)

    def smooth(lo, hi, value):
        t = np.clip((value - lo) / (hi - lo), 0.0, 1.0)
        return t*t*(3-2*t)

    feet = separated_parts(y < 0.148, [(-0.045, 0.03, 0.11), (0.078, 0.03, 0.11)])
    legs = 1 - smooth(0.003, 0.054, surface_distance(feet, 0.055))
    hands = separated_parts((y > 0.26) & (y < 0.301),
                            [(-0.165, 0.29, 0.066), (0.197, 0.29, 0.066)])
    hand_distance = surface_distance(hands, 0.36)
    outer = np.abs(x - 0.016)
    sleeve_seam = 0.129 - 0.47*(y - 0.30)
    arms = smooth(sleeve_seam, sleeve_seam + 0.029, outer)
    arms *= smooth(0.008, 0.038, z) * (1 - smooth(0.116, 0.161, z))
    arms *= smooth(0.271, 0.304, y) * (1 - smooth(0.439, 0.494, y))
    arms *= 1 - smooth(0.152, 0.285, hand_distance)
    arms = np.maximum(arms, 1 - smooth(0.002, 0.040, hand_distance))
    quantized = np.rint(np.column_stack((legs, arms))[lookup] * 255).astype("u1")
    DEST.mkdir(parents=True, exist_ok=True)
    (DEST / "weights.z").write_bytes(zlib.compress(quantized.tobytes(), level=9))


def bake_atlases(angles):
    from PIL import Image, ImageChops, ImageFilter
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from model_renderer import model_renderer

    app = QApplication.instance() or QApplication([])
    renderer = model_renderer(ROOT)
    if renderer.backend != "opengl":
        raise RuntimeError(renderer.reason or "需要原生 OpenGL")
    DEST.mkdir(parents=True, exist_ok=True)
    x, y, w, h = PATCH
    rectangle = (x, y, x+w, y+h)

    def rgba(pixmap):
        img = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        return Image.frombytes("RGBA", (img.width(), img.height()), bytes(img.constBits()))

    for yaw in angles:
        # Keep the unchanging face, apron and hair bit-for-bit from the static
        # PNG. One stencil per angle reserves only pixels swept by the limbs.
        original = rgba(renderer.frame(yaw))
        stencil = Image.new("L", original.size)
        crops = {}
        for strength in STRENGTHS:
            crops[strength] = []
            for step in range(PHASES):
                frame = renderer.frame(yaw, step/PHASES, strength)
                if renderer.backend != "opengl" or frame.isNull():
                    raise RuntimeError(renderer.reason or "没有取得原模型渲染帧")
                full = rgba(frame)
                changed = ImageChops.difference(original, full)
                for channel in changed.split():
                    stencil = ImageChops.lighter(stencil, channel)
                crops[strength].append(full.crop(rectangle))
        stencil = stencil.point(lambda p: 255 if p else 0).filter(ImageFilter.MaxFilter(3))
        left, top, right, bottom = stencil.getbbox()
        if left < x or top < y or right > x+w or bottom > y+h:
            raise ValueError(f"步态画面超出图集保存范围：{yaw}°")
        stencil = stencil.crop(rectangle)
        mask = Image.new("RGBA", (w,h))
        mask.putalpha(stencil)
        mask.save(DEST / f"{yaw:03}-mask.png", optimize=True)
        empty = Image.new("RGBA", (w,h))
        for strength, frames in crops.items():
            sheet = Image.new("RGBA", (w*4, h*(PHASES//4)))
            for step, crop in enumerate(frames):
                patch = Image.composite(crop, empty, stencil)
                sheet.paste(patch, ((step%4)*w, (step//4)*h))
            file = DEST / f"{yaw:03}-{round(strength*100):03}.webp"
            sheet.save(file, "WEBP", quality=94, method=4)
        print(f"{yaw:03}", flush=True)
    renderer.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("weights", "atlas"))
    parser.add_argument("--angles", nargs="+", type=int, default=range(0, 360, ANGLE_STEP))
    args = parser.parse_args()
    if args.action == "weights":
        bake_weights()
    else:
        bake_atlases(args.angles)
