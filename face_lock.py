"""Local SFace descriptors for a single playback session."""

import hashlib
from pathlib import Path
import cv2
import numpy as np

MODEL = Path(__file__).with_name("face_assets") / "sface.onnx"
SHA256 = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"
CANONICAL = np.float32(
    [
        [38.2946, 51.6963],
        [73.5318, 51.5014],
        [56.0252, 71.7366],
        [41.5493, 92.3655],
        [70.7299, 92.2041],
    ]
)


class Identity:
    def __init__(self):
        import onnxruntime as ort

        model = MODEL.read_bytes()
        if hashlib.sha256(model).hexdigest() != SHA256:
            raise ValueError("人物锁定模型校验失败")
        cfg = ort.SessionOptions()
        cfg.intra_op_num_threads = 2
        cfg.inter_op_num_threads = 1
        cfg.log_severity_level = 3
        cfg.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.net = ort.InferenceSession(model, cfg, providers=["CPUExecutionProvider"])

    def encode(self, rgb, points):
        matrix, _ = cv2.estimateAffinePartial2D(points, CANONICAL, method=cv2.LMEDS)
        if matrix is None:
            return np.zeros(128, np.float32)
        crop = cv2.warpAffine(rgb, matrix, (112, 112))
        vector = self.net.run(["fc1"], {"data": crop.transpose(2, 0, 1)[None].astype(np.float32)})[
            0
        ][0]
        return vector / max(float(np.linalg.norm(vector)), 1e-8)
