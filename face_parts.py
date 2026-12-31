"""Semantic foreground protection for aligned face crops."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib

import cv2
import numpy as np

MODEL = Path(__file__).with_name("face_assets") / "face_parts.onnx"
SHA256 = "d2243881290f78d323275e2f181c2daf06879c127daf7594a439c42b1e86e22f"


class Foreground:
    def __init__(self):
        import onnxruntime as ort

        model = MODEL.read_bytes()
        if hashlib.sha256(model).hexdigest() != SHA256:
            raise ValueError("遮挡模型校验失败，请检查换脸模型包")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.net = ort.InferenceSession(model, options, providers=["CPUExecutionProvider"])
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="face-parts")
        self.reset()

    def reset(self):
        self.last = None
        self.mask = None
        self.age = 0

    def start(self, target):
        # One outstanding inference at most, always joined by finish(). Stable
        # regions can reuse the mask in aligned space for two frames.
        rgb = cv2.resize(target, (128, 128))
        if self.last is not None and self.mask is not None and self.age < 2:
            delta = cv2.absdiff(rgb, self.last)
            if (
                cv2.mean(delta)[1] < 6
                and cv2.countNonZero(cv2.inRange(delta, (0, 39, 0), (255, 255, 255))) < 130
            ):
                self.age += 1
                return None
        self.last = rgb
        self.age = 0
        return self.pool.submit(self.segment, rgb)

    def segment(self, rgb):
        logits = self.net.run(["Identity"], {"input_29": rgb[None].astype(np.float32) / 255})[0][0]
        # Score the strongest non-face class against face skin. Keep a soft
        # border around hair, fingers and accessories instead of a hard cut.
        other = np.maximum.reduce([logits[:, :, i] for i in (0, 1, 2, 4, 5)])
        matte = np.clip((other - logits[:, :, 3] + 0.65) * 165, 0, 255).astype(np.uint8)
        matte = cv2.dilate(matte, np.ones((3, 3), np.uint8))
        return cv2.resize(cv2.GaussianBlur(matte, (5, 5), 0.9), (256, 256))

    def finish(self, job):
        if job is not None:
            self.mask = job.result()
        return self.mask
