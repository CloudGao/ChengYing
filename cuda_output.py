"""Optional CUDA packing of 2x luminance residuals and source chroma."""
from functools import lru_cache
import ctypes as C
import torch


# One source pixel owns a 2x2 luma block and one Cb/Cr pair. Bilinear
# coordinates match interpolate(align_corners=False), including edge clamp.
SOURCE=b'''
__device__ float up(const float *p, int i, int dx, int dy) {
    return .5625f*p[i] + .1875f*(p[i+dx]+p[i+dy]) + .0625f*p[i+dx+dy];
}
__device__ float clip(float x) { return fminf(1.f,fmaxf(0.f,x)); }
extern "C" __global__ void pack420(const float *l, const float *c, const float *detail,
                                   unsigned char *dst, int w, int h) {
    int x = blockIdx.x*blockDim.x+threadIdx.x;
    int y = blockIdx.y*blockDim.y+threadIdx.y;
    if (x>=w || y>=h) return;
    int n=w*h, i=y*w+x;
    float cb=0.f, cr=0.f;
    #pragma unroll
    for (int j=0; j<4; ++j) {
        int dx=(j&1) ? (x+1<w) : -(x>0);
        int dy=((j&2) ? (y+1<h) : -(y>0))*w;
        int o=(2*y+(j>>1))*(2*w)+2*x+(j&1);
        float base=up(l,i,dx,dy)+detail[o];
        float r=clip(base+up(c,i,dx,dy));
        float g=clip(base+up(c+n,i,dx,dy));
        float b=clip(base+up(c+2*n,i,dx,dy));
        float v=.299f*r+.587f*g+.114f*b;
        dst[o]=__float2int_rn(16.f+219.f*v);
        cb+=(b-v)*126.41f;
        cr+=(r-v)*159.77f;
    }
    dst[4*n+i]=__float2int_rn(128.f+cb*.25f);
    dst[5*n+i]=__float2int_rn(128.f+cr*.25f);
}
'''


@lru_cache(maxsize=8)
def kernel(device):
    # Header-free NVRTC compilation also works with a PyTorch wheel on
    # machines lacking the standalone CUDA SDK and a host C++ compiler.
    from torch.cuda._utils import _get_nvrtc_library,_cuda_load_module
    lib=_get_nvrtc_library()
    def check(code):
        if code: raise RuntimeError(f'NVRTC error {code}')
    major,minor=torch.cuda.get_device_capability(device)
    options=(C.c_char_p*1)(f'--gpu-architecture=compute_{major}{minor}'.encode())
    program=C.c_void_p()
    check(lib.nvrtcCreateProgram(C.byref(program),SOURCE,b'output.cu',0,None,None))
    try:
        check(lib.nvrtcCompileProgram(program,len(options),options))
        size=C.c_size_t()
        check(lib.nvrtcGetPTXSize(program,C.byref(size)))
        ptx=C.create_string_buffer(size.value)
        check(lib.nvrtcGetPTX(program,ptx))
        return _cuda_load_module(ptx.value,['pack420'])['pack420']
    finally:
        lib.nvrtcDestroyProgram(C.byref(program))


def pack(luma,color,detail):
    h,w=luma.shape[-2:]
    device=luma.device
    if (device.type!='cuda' or luma.shape!=(1,1,h,w) or color.shape!=(3,1,h,w)
            or detail.shape!=(1,1,2*h,2*w) or not 0<h*w<2**31//6
            or any(t.dtype!=torch.float32 or t.device!=device for t in (luma,color,detail))):
        raise ValueError('incompatible 2x output planes')
    with torch.cuda.device(device):
        out=torch.empty((3*h,2*w),device=device,dtype=torch.uint8)
        kernel(device)(grid=((w+31)//32,(h+7)//8,1),block=(32,8,1),
                       args=[luma.contiguous(),color.contiguous(),detail.contiguous(),out,w,h])
        return out
