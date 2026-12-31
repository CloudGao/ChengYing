"""Neural expression tracking and local inverse deformation, CPU only."""

from pathlib import Path
import hashlib
import cv2
import numpy as np

MODEL = Path(__file__).with_name("face_assets") / "face_landmarks.onnx"
SHA256 = "f38c3321ceffbc9e95103480ad38cc3f52e7e1bde2bcee7cd9355d0b9138ac0c"
EYES = ([33, 160, 159, 158, 133, 153, 145, 144], [362, 385, 386, 387, 263, 373, 374, 380])
LIPS = [61, 40, 37, 0, 267, 270, 291, 321, 314, 17, 84, 91]
BROWS = [70, 63, 105, 66, 107, 336, 296, 334, 293, 300]
OUTLINE = [
    10,
    109,
    67,
    103,
    54,
    21,
    162,
    127,
    234,
    93,
    132,
    58,
    172,
    136,
    150,
    149,
    176,
    148,
    152,
    377,
    400,
    378,
    379,
    365,
    397,
    288,
    361,
    323,
    454,
    356,
    389,
    251,
    284,
    332,
    297,
    338,
]
CONTROL = EYES[0] + EYES[1] + LIPS + BROWS + [1, 4, 6, 98, 327, 50, 280, 152, 234, 454, 10]
# Evaluate a smooth field at cell centers, then interpolate to texture resolution.
GRID = (np.indices((32, 32), dtype=np.float32)[::-1].reshape(2, -1).T.copy() + 0.5) * 1.5 - 0.5
BASE = np.indices((256, 256), dtype=np.float32)[::-1].transpose(1, 2, 0).copy()


def distance(points, a, b):
    return float(np.linalg.norm(points[a] - points[b]))


def crop_matrix(points):
    left, right = points[:2]
    dx, dy = right - left
    # A profile foreshortens the interocular distance. Use vertical face
    # scale as a lower bound so the crop still contains the chin and temples.
    d2 = dx * dx + dy * dy
    center = (left + right) * 0.5
    if len(points) >= 5:
        depth = np.linalg.norm(points[3:5].mean(0) - center)
        d2 = max(d2, float(np.sqrt(d2) * depth * 0.92))
        center = center.copy()
        center[0] -= (
            np.sign(points[2, 0] - center[0])
            * max(0, abs(points[2, 0] - center[0]) - 0.20 * np.sqrt(d2))
            * 0.78
        )
    rotation = np.float32([[dx, dy], [-dy, dx]]) * (70 / d2)
    return np.column_stack((rotation, [128, 103] - rotation @ center))


class Expression:
    def __init__(self, source, points):
        import onnxruntime as ort

        if not MODEL.is_file():
            raise ValueError("缺少表情模型，请查看 docs/FACE.md")
        data = MODEL.read_bytes()
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise ValueError("表情模型校验失败")
        config = ort.SessionOptions()
        config.intra_op_num_threads = 2
        config.inter_op_num_threads = 1
        config.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.net = ort.InferenceSession(data, config, providers=["CPUExecutionProvider"])
        self.texture, self.reference, source_matrix = self.measure(source, points)
        if self.reference is None:
            raise ValueError("照片中未找到清晰正脸")
        # A rotated target can otherwise sample ears or background from the photo.
        self.detail = cv2.warpAffine(
            source, source_matrix * 2, (512, 512), borderMode=cv2.BORDER_REPLICATE
        )
        # Restore detail attenuated by the two resampling steps without
        # sharpening the video underneath the mask.
        self.texture = cv2.addWeighted(
            self.texture, 1.35, cv2.GaussianBlur(self.texture, (5, 5), 1.1), -0.35, 0
        )
        self.detail = cv2.addWeighted(
            self.detail, 1.35, cv2.GaussianBlur(self.detail, (7, 7), 1.55), -0.35, 0
        )
        self.skin = np.zeros((256, 256), np.uint8)
        border = (self.reference[OUTLINE] - self.reference[1]) * 0.82 + self.reference[1]
        cv2.fillConvexPoly(self.skin, cv2.convexHull(np.int32(border)), 255)
        self.skin = cv2.GaussianBlur(self.skin, (25, 25), 6)
        from face_parts import Foreground

        self.foreground = Foreground()
        self.reset()

    def reset(self):
        if hasattr(self, "foreground"):
            self.foreground.reset()
        self.last = None
        self.bias = None
        self.history = None
        self.overlay = None

    def measure(self, rgb, points):
        matrix = crop_matrix(points)
        crop = cv2.warpAffine(rgb, matrix, (256, 256), borderMode=cv2.BORDER_REPLICATE)
        return crop, self.landmarks(crop), matrix

    def landmarks(self, crop):
        landmarks, score = self.net.run(
            ["Identity", "Identity_1"], {"input_12": crop[None].astype(np.float32) / 255}
        )
        xy = landmarks.reshape(-1, 3)[:, :2].copy()
        if score.item() < 1 or not np.isfinite(xy).all() or not 32 < distance(xy, 33, 263) < 165:
            xy = None
        return xy

    def render(self, rgb, points, *, blend=True):
        self.overlay = None
        # Start parsing alongside landmarks. Both networks see the same crop.
        matrix = crop_matrix(points)
        target = cv2.warpAffine(rgb, matrix, (256, 256), borderMode=cv2.BORDER_REPLICATE)
        parts = self.foreground.start(target)
        mesh = self.landmarks(target)
        if mesh is None:
            self.foreground.finish(parts)
            self.reset()
            return False
        if self.last is not None:
            # Suppress subpixel jitter without delaying rapid lip/eyelid motion.
            delta = mesh - self.last
            mesh -= delta * (0.55 * np.exp(-np.sum(delta**2, axis=1, keepdims=True) / 5))
        self.last = mesh
        occlusion = self.occlusion(target)
        # Interpolate inverse offsets on a coarse grid. Keep some of the source
        # proportions instead of fitting every facial feature to the actor.
        anchors = mesh[CONTROL]
        shift = self.reference[CONTROL] - anchors
        # Follow pose but retain the source's brow spacing, eye shape and nose.
        yaw = min(1.0, abs(float(mesh[1, 0] - mesh[[33, 263], 0].mean())) / 38)
        # Move the brow and eyelid vertically with the actor while keeping
        # horizontal proportions from the source. Never drag the nose with a blink.
        shift[:16, 0] *= 0.42 + 0.58 * yaw
        shift[16:28, 0] *= 0.56 + 0.44 * yaw
        shift[28:38, 0] *= 0.34 + 0.66 * yaw
        shift[38:] *= 0.18 + 0.82 * yaw
        shift[28:38, 1] *= 0.78 + 0.22 * yaw
        grid_anchors = (anchors + 0.5) * (48 / 256) - 0.5
        dist = (GRID[:, 0, None] - grid_anchors[:, 0]) ** 2 + (
            GRID[:, 1, None] - grid_anchors[:, 1]
        ) ** 2
        # Smooth displacement on large turns. Inverse distance weights alone
        # can fold the texture around the nose when one eye is foreshortened.
        width = 2 * (2.65 + 3.25 * yaw) ** 2
        diff = grid_anchors[:, None] - grid_anchors[None, :]
        kernel = np.exp(-np.sum(diff**2, axis=2) / width)
        kernel.flat[:: len(kernel) + 1] += 0.068 + 0.30 * yaw
        ok, coef = cv2.solve(kernel, shift, flags=cv2.DECOMP_CHOLESKY)
        if not ok:
            self.foreground.finish(parts)
            self.reset()
            return False
        offsets = cv2.gemm(np.exp(-dist / width), coef, 1, None, 0)
        field = BASE + cv2.resize(
            offsets.reshape(32, 32, 2), (256, 256), interpolation=cv2.INTER_CUBIC
        )
        face = cv2.remap(
            self.texture, field, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101
        )
        # Keep the actor's mouth interior, moving lids and gaze.
        mask = np.zeros((256, 256), np.uint8)
        # Keep the forehead above the eyebrows clear of hair and headwear.
        contour = (mesh[OUTLINE] - mesh[1]) * 0.88 + mesh[1]
        contour[:, 1] = np.maximum(contour[:, 1], mesh[BROWS, 1].min() - 9)
        hull = np.int32(contour)
        cv2.fillConvexPoly(mask, cv2.convexHull(hull), 255)
        bias = np.subtract(cv2.mean(target, mask), cv2.mean(face, mask))[:3]
        self.bias = bias if self.bias is None else 0.75 * self.bias + 0.25 * bias
        face = cv2.add(face, tuple(self.bias.tolist()) + (0.0,))
        mask = cv2.GaussianBlur(mask, (27, 27), 6)
        keep = np.zeros_like(mask)
        for indices in (*EYES, [78, 81, 13, 311, 308, 402, 14, 178]):
            polygon = np.int32(mesh[indices])
            # Preserve the source eye corners. Borrow the original gaze and
            # lashes in proportion to lid closure, not the entire socket.
            opacity = 255
            if indices in EYES:
                aperture = distance(mesh, indices[2], indices[-2])
                opacity = int(np.clip(240 - 17 * aperture, 90, 255))
                # Where the gaze is oblique the two irises cannot be cross-faded.
                # Preserve the actor's pupil in those frames and on closure.
                turn_strength = np.clip((yaw - 0.57) / 0.38, 0, 1)
                opacity = round(opacity + (255 - opacity) * turn_strength)
                if aperture < 4:
                    opacity = 255
            cv2.fillConvexPoly(keep, cv2.convexHull(polygon), opacity)
            if indices in EYES:
                # A closed eye needs the original lid rather than a stretched iris.
                thickness = 7 if aperture < 4 else 2 + round(2 * turn_strength)
            else:
                thickness = 4
            cv2.polylines(keep, [polygon], True, opacity, thickness)
        keep = cv2.GaussianBlur(keep, (13, 13), 2.5)
        mask = cv2.min(
            cv2.subtract(mask, keep), cv2.remap(self.skin, field, None, cv2.INTER_LINEAR)
        )
        inv = cv2.invertAffineTransform(matrix)
        h, w = rgb.shape[:2]
        bounds = cv2.transform(mesh[OUTLINE][None], inv)[0]
        x, y = np.maximum(0, np.floor(bounds.min(0) - 10)).astype(int)
        r, b = np.minimum([w, h], np.ceil(bounds.max(0) + 10)).astype(int)
        if r <= x or b <= y:
            self.foreground.finish(parts)
            return False
        inv[:, 2] -= [x, y]
        size = (r - x, b - y)
        roi = rgb[y:b, x:r]
        if max(size) > 220:
            fine = cv2.resize(field, (512, 512), interpolation=cv2.INTER_CUBIC) * 2
            face = cv2.remap(
                self.detail, fine, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101
            )
            face = cv2.add(face, tuple(self.bias.tolist()) + (0.0,))
            inv[:, :2] *= 0.5
        overlay = cv2.warpAffine(face, inv, size)
        mask = cv2.subtract(mask, cv2.max(occlusion, self.foreground.finish(parts)))
        # Keep the far contour and protruding nose of the actor on profiles.
        direction = np.sign(mesh[1, 0] - mesh[[33, 263], 0].mean())
        edge = (mesh[1, 0] - BASE[:, :, 0]) * direction
        profile = np.clip((edge - 14) / 34, 0, 1)
        # Exclude the full nose on extreme yaw, including its nearer nostril.
        nose = np.zeros_like(mask)
        cv2.fillConvexPoly(nose, cv2.convexHull(np.int32(mesh[[6, 98, 2, 327, 1]])), 255)
        nose = cv2.GaussianBlur(cv2.dilate(nose, np.ones((25, 25), np.uint8)), (31, 31), 7)
        profile *= 1 - nose.astype(np.float32) / 255
        turn = np.clip((abs(mesh[1, 0] - mesh[[234, 454], 0].mean()) - 52) / 21, 0, 1)
        # Suppress locally folded texture at the far cheek on side views.
        if yaw > 0.5:
            dx = cv2.Sobel(field, cv2.CV_32F, 1, 0, scale=0.125)
            dy = cv2.Sobel(field, cv2.CV_32F, 0, 1, scale=0.125)
            jac = dx[:, :, 0] * dy[:, :, 1] - dx[:, :, 1] * dy[:, :, 0]
            reliable = cv2.GaussianBlur(np.clip((jac - 0.04) * 3, 0, 1), (15, 15), 3)
            mask = (mask * (1 - (1 - reliable) * (2 * yaw - 1))).astype(np.uint8)
        mask = (mask * (1 - turn * (1 - profile))).astype(np.uint8)
        if max(size) > 220:
            mask = cv2.resize(mask, (512, 512))
        alpha = cv2.warpAffine(mask, inv, size).astype(np.float32) / 255
        self.overlay = (x, y, overlay, alpha)
        if blend:
            roi[:] = cv2.blendLinear(overlay, roi, alpha, 1 - alpha)
        return True

    def occlusion(self, target):
        # Protect sudden foreground changes in aligned space. Use a short
        # moving reference so a lighting change does not permanently erase skin.
        small = cv2.resize(target, (128, 128))
        current = cv2.GaussianBlur(small, (5, 5), 0)
        if self.history is None:
            self.history = current
        diff = cv2.absdiff(current, self.history)
        changed = (cv2.cvtColor(diff, cv2.COLOR_RGB2GRAY) > 48).astype(np.uint8) * 255
        changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, np.ones((4, 4), np.uint8))
        # Strongly coloured objects also need protection on the first frame.
        y, cr, cb = cv2.split(cv2.cvtColor(current, cv2.COLOR_RGB2YCrCb))
        foreign = ((cr < 113) | (cb > 144) | (cr > 192) | (cb < 65) | (y < 24)).astype(
            np.uint8
        ) * 255
        foreign = cv2.morphologyEx(foreign, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        # A uniformly coloured object can have the same chroma as skin.
        # Require a contiguous patch so individual smooth pixels do not cut holes.
        extent = np.ones((5, 5), np.uint8)
        spread = cv2.dilate(y, extent) - cv2.erode(y, extent)
        flat = cv2.morphologyEx((spread <= 1).astype(np.uint8) * 255, cv2.MORPH_OPEN, extent)
        foreign = cv2.max(foreign, cv2.dilate(flat, np.ones((11, 11), np.uint8)))
        blocked = cv2.dilate(cv2.max(changed, foreign), np.ones((5, 5), np.uint8))
        self.history = cv2.addWeighted(current, 0.55, self.history, 0.45, 0)
        return cv2.resize(cv2.GaussianBlur(blocked, (7, 7), 1.2), (256, 256))
