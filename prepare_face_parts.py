"""Prepare a verified local foreground model. No network access."""

import argparse
import hashlib
from pathlib import Path

import numpy as np
import onnx
from onnx import numpy_helper as n

from face_parts import MODEL, SHA256


def convert(source):
    raw = source.read_bytes()
    if (
        hashlib.sha256(raw).hexdigest()
        != "35ec1ecd9ee7f85073c99c00020b7f6751b69506eeacf683bc8665f6117f85b0"
    ):
        raise ValueError("分割模型输入与指定版本不符")
    m = onnx.load_model_from_string(raw)
    # Adjust the attention windows for a 128-pixel aligned face crop.
    new = {
        31: [4, 4, 4, 512],
        33: [1, 16, 16, 128],
        41: [1, 16, 1, 16],
        43: [1, 16, 16, 1],
        62: [1, 16, 1, 16],
        64: [1, 16, 16, 1],
        78: [4, 4, 4, 512],
        80: [1, 16, 16, 128],
        93: [2, 4, 2, 768],
        95: [1, 4, 16, 192],
        180: [2, 2, 4, 768],
        182: [1, 8, 8, 192],
    }
    for i in [103, 124, 144, 164]:
        new[i] = [1, 16, 1, 4]
        new[i + 2] = [1, 16, 4, 1]
    for i, shape in new.items():
        node = m.graph.node[i]
        assert node.op_type == "Reshape"
        name = "window_shape_" + str(i)
        m.graph.initializer.append(n.from_array(np.array(shape, np.int64), name))
        node.input[1] = name
    for tensor in (m.graph.input[0], m.graph.output[0]):
        for i in [1, 2]:
            tensor.type.tensor_type.shape.dim[i].dim_value = 128
    for c in list(m.graph.initializer):
        if not any(c.name in node.input for node in m.graph.node):
            m.graph.initializer.remove(c)
    onnx.checker.check_model(m, full_check=True)
    result = m.SerializeToString()
    if hashlib.sha256(result).hexdigest() != SHA256:
        raise ValueError("转换结果与预期不符，请检查 ONNX 版本")
    MODEL.parent.mkdir(exist_ok=True)
    with MODEL.open("xb") as file:
        file.write(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    convert(parser.parse_args().source)
