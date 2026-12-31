"""RGB color adjustment on the negotiated device."""
import torch

def open_session(device):
    global gains
    gains=torch.tensor([.90,1.,1.12],device=device)

@torch.inference_mode()
def frame(rgb,metadata):
    x=torch.from_numpy(rgb.copy()).to(gains.device)
    return (x*gains).round().clamp(0,255).byte().cpu().numpy()
