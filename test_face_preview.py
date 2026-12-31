"""Regression checks for the optional local preview."""

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")
import face_preview as face


def test_reject_invalid_model(tmp_path, monkeypatch):
    model = tmp_path / "yunet.onnx"
    model.write_bytes(b"bad")
    monkeypatch.setattr(face, "MODEL", model)
    with pytest.raises(ValueError, match="校验失败"):
        face.FacePreview("unused")


def test_preview_only_changes_face_and_label():
    preview = face.FacePreview.__new__(face.FacePreview)
    preview.points = np.float32(
        [[80, 90], [120, 90], [100, 110], [85, 130], [115, 130]]
    )
    from unittest.mock import Mock

    preview.expression = Mock()

    def paint(rgb, points, *, blend):
        assert blend
        rgb[90, 80] = 0
        return True

    preview.expression.render.side_effect = paint
    preview.previous = None
    preview.select = lambda rgb: preview.points.copy()
    frame = np.full((220, 220, 3), 120, np.uint8)
    output = preview.apply(frame.copy())
    assert output[90, 80, 0] == 0
    assert np.array_equal(output[180:], frame[180:])
    assert np.any(output[:32] != frame[:32])
    preview.select = lambda rgb: None
    assert np.array_equal(preview.apply(frame.copy()), frame)
    assert preview.previous is None
    preview.expression.reset.assert_called_once()


def test_crop_normalizes_roll_and_scale():
    import face_expression as expr

    points = np.float32([[12, 15], [38, 23]])
    result = cv2.transform(points[None], expr.crop_matrix(points))[0]
    np.testing.assert_allclose(result, [[93, 103], [163, 103]], atol=0.001)


def test_lost_mesh_passes_through():
    import face_expression as expr

    preview = expr.Expression.__new__(expr.Expression)
    preview.last = preview.bias = np.ones(3)
    from unittest.mock import Mock

    preview.foreground = Mock()
    preview.landmarks = lambda crop: None
    frame = np.full((256, 256, 3), 123, np.uint8)
    assert not preview.render(frame, np.float32([[93, 103], [163, 103]]))
    preview.foreground.finish.assert_called_once()
    preview.foreground.reset.assert_called_once()
    assert preview.last is None and preview.bias is None
    assert (frame == 123).all()


def test_model_rejects_background(tmp_path):
    import face_expression as expr

    if not expr.MODEL.exists() or not face.MODEL.exists():
        pytest.skip("optional face weights")
    pytest.importorskip("onnxruntime")
    image = np.zeros((256, 256, 3), np.uint8)
    points = np.float32([[93, 103], [163, 103]])
    with pytest.raises(ValueError, match="正脸"):
        expr.Expression(image, points)


def test_lock_survives_seek_rejects_strangers_and_ambiguity():
    from unittest.mock import Mock

    preview = face.FacePreview.__new__(face.FacePreview)
    preview.expression = Mock()
    preview.identity = Mock()
    preview.identity.encode.return_value = np.float32([1, 0])
    frame = np.zeros((240, 400, 3), np.uint8)
    left = np.float32([[60, 90], [120, 90], [90, 115], [75, 145], [115, 145]])
    right = left + [160, 0]
    anchor = preview.lock(frame, left)
    preview.reset()
    assert preview.anchor.tolist() == anchor
    preview.candidates = lambda rgb: [left, right]
    preview.identity.encode.side_effect = [np.float32([0, 1]), np.float32([1, 0])]
    np.testing.assert_array_equal(preview.select(frame), right)
    preview.identity.encode.side_effect = [np.float32([1, 0]), np.float32([0.98, 0.2])]
    assert preview.select(frame) is None
    preview.candidates = lambda rgb: [left]
    preview.identity.encode.side_effect = [np.float32([0, 1])]
    assert preview.select(frame) is None


def test_snapshot_discards_padding_and_restores_rgb():
    data = bytes([10, 20, 30, 0, 40, 50, 60, 0, 255, 255, 255, 255])
    frame = face.video_snapshot(dict(w=2, h=1, stride=12, data=data, format="bgr0"))
    assert frame.tolist() == [[[30, 20, 10], [60, 50, 40]]]


def test_face_only_preserves_yuv_outside_region():
    from types import SimpleNamespace
    import av

    src = np.full((270, 320), 128, np.uint8)
    frame = av.VideoFrame.from_ndarray(src.copy(), format="yuv420p")
    preview = SimpleNamespace(
        expression=SimpleNamespace(overlay=None), apply=lambda *a, **kw: None
    )
    np.testing.assert_array_equal(
        face.composite_frame(preview, frame).to_ndarray(), src
    )
    preview.expression.overlay = (
        101,
        61,
        np.full((60, 60, 3), 210, np.uint8),
        np.ones((60, 60), np.float32),
    )
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = face.composite_frame(preview, frame, pool)
        preview.expression.overlay = None
        result = pending.result().to_ndarray()
    assert result[85, 120] > 180
    np.testing.assert_array_equal(result[130:180], src[130:180])


def test_preview_only_excludes_other_effects():
    import worker

    assert not worker.preview_only({})
    assert worker.preview_only({"face_preview": "photo", "voice": 0})
    for key in (
        "voice",
        "motion",
        "sr",
        "clean",
        "repair",
        "extensions",
        "plugins",
        "_live_flow",
    ):
        assert not worker.preview_only({"face_preview": "photo", key: True})


def test_transient_occluder_and_reset():
    from face_expression import Expression

    expr = Expression.__new__(Expression)
    expr.reset()
    target = np.random.default_rng(42).integers(90, 180, (256, 256, 3), dtype=np.uint8)
    expr.occlusion(target)
    target[100:160, 100:160] = [30, 60, 235]
    assert expr.occlusion(target)[130, 130] == 255
    expr.reset()
    assert expr.history is None and expr.overlay is None


def test_foreground_refresh_and_seek():
    from concurrent.futures import ThreadPoolExecutor
    from face_parts import Foreground

    fg = Foreground.__new__(Foreground)
    fg.reset()
    fg.segment = lambda rgb: rgb[:, :, 1].copy()
    target = np.full((256, 256, 3), 140, np.uint8)
    with ThreadPoolExecutor(max_workers=1) as fg.pool:
        first = fg.finish(fg.start(target))
        assert fg.finish(fg.start(target)) is first
        target[80:120, 80:120] = 0
        assert fg.finish(fg.start(target))[50, 50] == 0
        assert fg.start(target) is None
        assert fg.start(target) is None
        assert fg.start(target).result() is not None
        fg.reset()
        assert fg.last is None and fg.mask is None


def test_generation_requires_explicit_opt_in(monkeypatch):
    from policy import generate_identity

    options = {"face_preview": "photo"}
    monkeypatch.delenv("CHENGYING_GENERATE", raising=False)
    assert not generate_identity(options)
    monkeypatch.setenv("CHENGYING_GENERATE", "1")
    assert generate_identity(options)
    assert not generate_identity({})
    assert not generate_identity(dict(options, motion=2))


def test_generation_rejects_bad_weights(tmp_path, monkeypatch):
    pytest.importorskip("onnxruntime")
    import face_generator as gen

    monkeypatch.setattr(gen, "MODELS", tmp_path)
    (tmp_path / "generator.onnx").write_bytes(b"truncated")
    with pytest.raises(ValueError, match="校验失败"):
        gen.session("generator.onnx", gen.GENERATOR)


def test_generation_align_and_mask():
    from concurrent.futures import Future
    from face_generator import align, tensor, finish_overlay, CANONICAL

    points = CANONICAL * 3 + 10
    transform = align(points, CANONICAL)
    np.testing.assert_allclose(
        cv2.transform(points[None], transform)[0], CANONICAL, atol=1e-4
    )
    face = np.full((16, 16, 3), (255, 0, 0), np.uint8)
    np.testing.assert_allclose(tensor(face)[0, :, 0, 0], [1, -1, -1])
    mask = np.full((16, 16), 255, np.uint8)
    mask[:2] = 0
    job = Future()
    job.set_result((face, np.full((16, 16), 0.5, np.float32)))
    _, _, output, alpha = finish_overlay(job, mask, np.eye(2, 3), 1, 2, (16, 16))
    np.testing.assert_array_equal(output, face)
    assert not alpha[:2].any()
    np.testing.assert_allclose(alpha[2:], 0.5)
