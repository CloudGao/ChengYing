"""Single-face preview with YuNet detection and neural expression tracking."""

from pathlib import Path
from concurrent.futures import Future, ThreadPoolExecutor
import hashlib
import cv2
import numpy as np

MODEL = Path(__file__).with_name("face_assets") / "yunet.onnx"
SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"


class FacePreview:
    def __init__(self, path, anchor=None, *, generate=False):
        try:
            model = MODEL.read_bytes()
        except OSError as exc:
            raise ValueError("缺少人脸检测模型，请查看 docs/FACE.md") from exc
        if hashlib.sha256(model).hexdigest() != SHA256:
            raise ValueError("人脸检测模型校验失败，请查看 docs/FACE.md")
        # Use the verified bytes directly, including on Windows with Unicode paths.
        self.detector = cv2.FaceDetectorYN.create(
            "onnx",
            np.frombuffer(model, np.uint8),
            np.empty(0, np.uint8),
            (320, 320),
            0.8,
        )
        image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("无法读取人脸照片")
        source = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        points = self.detect(source)
        if points is None:
            raise ValueError("请选择只有一张清晰正脸的照片")
        if generate:
            from face_generator import GeneratedExpression as Expression, enable_runtime

            enable_runtime()
        else:
            from face_expression import Expression

        self.expression = Expression(source, points)
        from face_lock import Identity

        self.identity = Identity()
        self.verifiers = (
            ThreadPoolExecutor(max_workers=3, thread_name_prefix="face-verify")
            if generate
            else None
        )
        self.anchor = None if anchor is None else np.asarray(anchor, np.float32)
        self.reset()

    def reset(self):
        self.previous = None
        self.expression.reset()
        self.patch = None
        self.age = 0

    def candidates(self, rgb):
        h, w = rgb.shape[:2]
        scale = 384 / max(h, w)
        size = (max(1, round(w * scale)), max(1, round(h * scale)))
        small = cv2.resize(rgb, size)
        self.detector.setInputSize(size)
        _, faces = self.detector.detect(cv2.cvtColor(small, cv2.COLOR_RGB2BGR))
        if faces is None:
            return []
        return [
            row[4:14].reshape(5, 2) / scale
            for row in faces
            if np.linalg.norm(row[4:6] - row[6:8]) / scale >= 12
        ]

    def detect(self, rgb):
        faces = self.candidates(rgb)
        if len(faces) != 1:
            return None
        points = faces[0]
        if abs(points[2, 0] - points[:2, 0].mean()) > 0.64 * np.linalg.norm(
            points[1] - points[0]
        ):
            return None
        return points

    def lock(self, rgb, points):
        self.anchor = self.identity.encode(rgb, points)
        self.reset()
        return self.anchor.tolist()

    def select(self, rgb):
        from face_expression import crop_matrix

        faces = self.candidates(rgb)
        if self.anchor is None:
            if len(faces) != 1:
                return None
            self.lock(rgb, faces[0])
        matches = []
        candidates = faces[:6]
        # Compute independent SFace embeddings concurrently, then compare in
        # detector order. No worker may mutate the lock or the temporal state.
        pool = getattr(self, "verifiers", None)
        jobs = (
            [pool.submit(self.identity.encode, rgb, p) for p in candidates]
            if pool and len(candidates) > 1
            else []
        )
        for index, points in enumerate(candidates):
            matrix = crop_matrix(points)
            patch = cv2.warpAffine(rgb, matrix / 4, (64, 64))
            patch = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)[18:52, 15:49]
            change = (
                255
                if self.patch is None
                else cv2.mean(cv2.absdiff(patch, self.patch))[0]
            )
            near = self.previous is not None and np.linalg.norm(
                points[2] - self.previous[2]
            ) < 0.65 * np.linalg.norm(points[1] - points[0])
            continuous = near and change < 19 and len(faces) == 1
            if continuous:
                # A cut to a similarly lit person may have the same mean brightness.
                continuous = (
                    cv2.matchTemplate(patch, self.patch, cv2.TM_CCOEFF_NORMED)[0, 0]
                    > 0.76
                )
            if continuous and self.age < 5:
                matches.append((1.0, points, patch, self.age + 1))
            else:
                vector = (
                    jobs[index].result() if jobs else self.identity.encode(rgb, points)
                )
                similarity = float(self.anchor @ vector)
                if similarity >= 0.36 or (continuous and similarity >= 0.26):
                    matches.append((similarity, points, patch, 0))
        if not matches:
            return None
        matches.sort(key=lambda t: t[0], reverse=True)
        if len(matches) > 1 and matches[0][0] - matches[1][0] < 0.07:
            return None
        _, points, self.patch, self.age = matches[0]
        return points

    def apply(self, rgb, *, label=True):
        points = self.select(rgb)
        if points is None:
            self.reset()
            return rgb
        if self.previous is not None and np.max(
            np.abs(points - self.previous)
        ) > 0.65 * np.linalg.norm(points[1] - points[0]):
            self.expression.reset()
        self.previous = points
        if not self.expression.render(rgb, points, blend=label):
            return rgb
        if not label:
            return rgb
        for color, width in [((0, 0, 0), 4), ((255, 255, 255), 1)]:
            cv2.putText(
                rgb,
                "FACE COMPOSITE",
                (10, 28),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                color,
                width,
                cv2.LINE_AA,
            )
        return rgb


def video_snapshot(data):
    if data["format"] not in ("bgr0", "bgra"):
        raise ValueError("当前画面格式无法锁定，请切换至 SDR 视频")
    pixels = np.frombuffer(data["data"], np.uint8).reshape(
        data["h"], data["stride"] // 4, 4
    )
    return cv2.cvtColor(pixels[:, : data["w"]], cv2.COLOR_BGRA2RGB)


def plane(p):
    return np.frombuffer(p, np.uint8).reshape(p.height, p.line_size)[:, : p.width]


def composite_frame(preview, frame, pool=None):
    """Run on a bounded analysis image and blend just the ROI into native planes."""
    import av

    if (
        frame.format.name != "yuv420p"
        or frame.width % 2
        or frame.height % 2
        or frame.color_range == 2
    ):
        return av.VideoFrame.from_ndarray(
            preview.apply(frame.to_ndarray(format="rgb24")), format="rgb24"
        )
    w, h = frame.width, frame.height
    scale = min(1.0, 960 / max(w, h))
    width, height = max(2, round(w * scale / 2) * 2), max(2, round(h * scale / 2) * 2)

    reduced = np.empty((height * 3 // 2, width), np.uint8)
    for i, p in enumerate(frame.planes):
        dst = (
            reduced[:height]
            if i == 0
            else reduced[height:].reshape(2, height // 2, width // 2)[i - 1]
        )
        cv2.resize(plane(p), (dst.shape[1], dst.shape[0]), dst=dst)
    rgb = cv2.cvtColor(reduced, cv2.COLOR_YUV2RGB_I420)
    preview.apply(rgb, label=False)
    if preview.expression.overlay is None:
        return frame
    args = frame, preview.expression.overlay, width, height
    return pool.submit(blend_native, *args) if pool else blend_native(*args)


def blend_native(frame, overlay, width, height):
    if isinstance(overlay, Future):
        overlay = overlay.result()
    w, h = frame.width, frame.height
    x, y, face, alpha = overlay
    # Trim transparent outer margins before expanding the overlay to native size.
    ax, ay, aw, ah = cv2.boundingRect(cv2.compare(alpha, 0.005, cv2.CMP_GT))
    if not aw or not ah:
        return frame
    x0 = round((x + ax) * w / width / 2) * 2
    y0 = round((y + ay) * h / height / 2) * 2
    x1 = round((x + ax + aw) * w / width / 2) * 2
    y1 = round((y + ay + ah) * h / height / 2) * 2
    if x1 <= x0 or y1 <= y0:
        return frame
    face = face[ay : ay + ah, ax : ax + aw]
    alpha = cv2.convertScaleAbs(alpha[ay : ay + ah, ax : ax + aw], alpha=255)
    frame.make_writable()
    # Alpha compositing in limited-range YUV avoids a full 4K RGB round trip.
    matrix = np.float32(
        [
            [0.257, 0.504, 0.098, 16],
            [-0.148, -0.291, 0.439, 128],
            [0.439, -0.368, -0.071, 128],
        ]
    )
    if frame.colorspace == 1:
        matrix = np.float32(
            [
                [0.183, 0.614, 0.062, 16],
                [-0.101, -0.339, 0.439, 128],
                [0.439, -0.399, -0.040, 128],
            ]
        )
    channels = cv2.split(cv2.transform(face, matrix))
    for i, p in enumerate(frame.planes):
        step = 1 if i == 0 else 2
        roi = plane(p)[y0 // step : y1 // step, x0 // step : x1 // step]
        size = (roi.shape[1], roi.shape[0])
        if i < 2:
            weight = cv2.resize(alpha, size)
            inverse = cv2.bitwise_not(weight)
        # Premultiply before upsampling so the native planes need only one
        # multiplication each. Preserve exact pixels outside the matte.
        colour = cv2.multiply(channels[i], alpha, scale=1 / 255)
        cv2.multiply(roi, inverse, dst=roi, scale=1 / 255)
        cv2.add(roi, cv2.resize(colour, size), dst=roi)
    luma = plane(frame.planes[0])
    factor = max(0.55, w / 1700)
    for color, thickness in [(16, 4), (235, 1)]:
        cv2.putText(
            luma,
            "FACE COMPOSITE",
            (10, int(35 * factor)),
            cv2.FONT_HERSHEY_SIMPLEX,
            factor,
            color,
            max(1, round(thickness * factor)),
            cv2.LINE_AA,
        )
    return frame
