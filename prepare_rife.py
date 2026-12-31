"""Build the flow-only RIFE graph with onnx 1.19.1 from the verified full model."""
from pathlib import Path
import hashlib
from general_models import checked,ROOT,VIDEO

def prepare():
    import onnx
    net=onnx.load(checked(VIDEO['motion']))
    graph=net.graph
    # Retain both backward flow fields (in pixels) and the learned visibility mask.
    # Final sampling and blending are performed at full source resolution instead.
    del graph.output[:]
    wanted={'/n/Add_35_output_0':4,'/n/Sigmoid_output_0':1}
    for key,n in wanted.items():
        graph.output.append(onnx.helper.make_tensor_value_info(key,onnx.TensorProto.FLOAT,[1,n,'h','w']))
    needed=set(wanted)
    kept=[]
    for node in reversed(graph.node):
        if needed.intersection(node.output):
            kept.append(node)
            needed.update(node.input)
    del graph.node[:]
    graph.node.extend(reversed(kept))
    onnx.checker.check_model(net)
    data=net.SerializeToString()
    print(hashlib.sha256(data).hexdigest())
    (ROOT/'rife_flow.onnx').write_bytes(data)
if __name__=='__main__': prepare()
