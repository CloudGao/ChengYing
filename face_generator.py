"""Optional local identity generator for the video worker."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import sys

import cv2
import numpy as np

from face_expression import Expression, OUTLINE, LIPS, EYES, BROWS
from face_lock import CANONICAL

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "face_assets" / "generation"
RUNTIME = Path(sys.prefix) / "face_cuda"
IDENTITY = "f1f79dc3b0b79a69f94799af1fffebff09fbd78fd96a275fd8f0cbbea23270d1"
GENERATOR = "5528c2d76fe9986c99d829278987ef9f3a630cb606db7628d02b57b330f406a5"


def enable_runtime():
    # Isolate the CUDA build from the GUI and the normal CPU-only preview.
    if RUNTIME.is_dir() and "onnxruntime" not in sys.modules:
        sys.path.insert(0, str(RUNTIME))
    import onnxruntime as ort

    if "CUDAExecutionProvider" not in ort.get_available_providers():
        raise RuntimeError("身份生成需要独立的 CUDA 推理环境")
    libs = Path(sys.prefix) / "Lib/site-packages/torch/lib"
    ort.preload_dlls(directory=str(libs), msvc=False)


def session(name, digest, cuda=False):
    import onnxruntime as ort

    path = MODELS / name
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError("身份生成模型校验失败")
    cfg = ort.SessionOptions()
    cfg.intra_op_num_threads = 2
    cfg.inter_op_num_threads = 1
    cfg.log_severity_level = 3
    cfg.add_session_config_entry("session.intra_op.allow_spinning", "0")
    providers = ["CPUExecutionProvider"]
    if cuda:
        providers = [
            (
                "CUDAExecutionProvider",
                {
                    "enable_cuda_graph": "1",
                    "cudnn_conv_algo_search": "HEURISTIC",
                    "arena_extend_strategy": "kSameAsRequested",
                    "cudnn_conv_use_max_workspace": "0",
                },
            )
        ]
    net = ort.InferenceSession(str(path), cfg, providers=providers)
    if cuda and net.get_providers()[0] != "CUDAExecutionProvider":
        raise RuntimeError("无法启用身份生成 GPU 推理")
    return net


def tensor(crop):
    return cv2.dnn.blobFromImage(crop, 1 / 127.5, mean=(127.5,) * 3)


def align(points, template):
    matrix, _ = cv2.estimateAffinePartial2D(points, template, method=cv2.LMEDS)
    if matrix is None or not np.isfinite(matrix).all():
        raise ValueError("人脸对齐失败")
    return matrix


class GeneratedExpression(Expression):
    def __init__(self, source, points):
        super().__init__(source, points)
        encoder = session("identity.onnx", IDENTITY)
        face = cv2.warpAffine(source, align(points, CANONICAL), (112, 112))
        vector = encoder.run(None, {encoder.get_inputs()[0].name: tensor(face)})[0]
        self.vector = vector.reshape(1, 512) / max(float(np.linalg.norm(vector)), 1e-8)
        del encoder
        self.generator = session("generator.onnx", GENERATOR, True)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="identity")
        self.binding = None
        self.pool.submit(self.generate, self.texture).result()

    def generate(self, target):
        # A captured graph needs stable device pointers. The single executor
        # owns the binding; each frame gets independent CPU output buffers.
        if self.binding is None:
            import onnxruntime as ort

            self.device_source = ort.OrtValue.ortvalue_from_numpy(
                self.vector, "cuda", 0
            )
            self.device_target = ort.OrtValue.ortvalue_from_numpy(
                tensor(target), "cuda", 0
            )
            self.binding = self.generator.io_binding()
            self.binding.bind_ortvalue_input("source", self.device_source)
            self.binding.bind_ortvalue_input("target", self.device_target)
            self.binding.bind_output("output", "cuda")
            self.binding.bind_output("mask", "cuda")
        else:
            self.device_target.update_inplace(tensor(target))
        self.generator.run_with_iobinding(self.binding)
        output, confidence = self.binding.copy_outputs_to_cpu()
        face = np.clip(output[0].transpose(1, 2, 0) * 127.5 + 127.5, 0, 255).astype(
            np.uint8
        )
        return face, np.clip(confidence[0, 0], 0, 1)

    def render(self, rgb, points, *, blend=True):
        self.overlay = None
        # The generator uses ArcFace's padded 128 template at twice its size.
        matrix = align(points, (CANONICAL + [8, 0]) * 2)
        target = cv2.warpAffine(
            rgb, matrix, (256, 256), borderMode=cv2.BORDER_REPLICATE
        )
        job = self.pool.submit(self.generate, target)
        parts = self.foreground.start(target)
        mesh = self.landmarks(target)
        if mesh is None:
            self.foreground.finish(parts)
            job.result()
            self.reset()
            return False
        self.last = mesh
        occlusion = self.occlusion(target)
        mask = np.zeros((256, 256), np.uint8)
        outline = np.int32((mesh[OUTLINE] - mesh[1]) * 0.96 + mesh[1])
        cv2.fillConvexPoly(mask, cv2.convexHull(outline), 255)
        mask = cv2.GaussianBlur(mask, (23, 23), 4)
        keep = np.zeros_like(mask)
        for indices in (BROWS[:5], BROWS[5:]):
            cv2.polylines(keep, [np.int32(mesh[indices])], False, 105, 9)
        for indices in [LIPS, *EYES]:
            polygon = cv2.convexHull(np.int32(mesh[indices]))
            strength = 235 if indices == LIPS else 175
            cv2.fillConvexPoly(keep, polygon, strength)
            cv2.polylines(keep, [polygon], True, strength, 2)
        # A generated nose can end inside the original silhouette. Give the
        # original tip and the strip out to the far contour a single owner.
        yaw = mesh[1, 0] - mesh[[33, 263], 0].mean()
        turn = float(np.clip((abs(yaw) - 13) / 10, 0, 1))
        if turn:
            nose = np.zeros_like(keep)
            tip = mesh[1].astype(int)
            cv2.ellipse(nose, tuple(tip), (28, 29), 0, 0, 360, 255, -1)
            edge = 255 if yaw > 0 else 0
            cv2.rectangle(nose, (tip[0], tip[1] - 33), (edge, tip[1] + 24), 255, -1)
            nose = cv2.GaussianBlur(nose, (31, 31), 6)
            keep = cv2.max(keep, cv2.convertScaleAbs(nose, alpha=turn))
        mask = cv2.subtract(mask, cv2.GaussianBlur(keep, (11, 11), 2))
        mask = cv2.subtract(mask, cv2.max(occlusion, self.foreground.finish(parts)))
        inv = cv2.invertAffineTransform(matrix)
        bounds = cv2.transform(outline.astype(np.float32)[None], inv)[0]
        x, y = np.maximum(0, np.floor(bounds.min(0) - 12)).astype(int)
        r, b = np.minimum(rgb.shape[1::-1], np.ceil(bounds.max(0) + 12)).astype(int)
        if r <= x or b <= y:
            job.result()
            return False
        inv[:, 2] -= [x, y]
        args = job, mask, inv, x, y, (r - x, b - y)
        if not blend:
            self.overlay = self.pool.submit(finish_overlay, *args)
            return True
        self.overlay = finish_overlay(*args)
        _, _, face, alpha = self.overlay
        roi = rgb[y:b, x:r]
        roi[:] = cv2.blendLinear(face, roi, alpha, 1 - alpha)
        return True


def finish_overlay(job, mask, inv, x, y, size):
    face, confidence = job.result()
    alpha = cv2.warpAffine(mask * (confidence / 255), inv, size)
    return x, y, cv2.warpAffine(face, inv, size), alpha
