"""The quick method's air around the model on the graphics card (OpenCL): the sum over every panel's sources and doublets
at each point of a path of the air. The same sum as wind.QuickField.at in numpy, which is used where there is no card.

On testplane.stl (10,656 source points) the numpy sum took about 0.09 s for 76 points, so drawing the paths of the air took
39 of the 49 s of a quick run."""
from functools import lru_cache

import numpy as np

from . import gpu

LOCAL = 256                                  # work items sharing one point; each sums every 256th source

SOURCE = """
#ifdef DOUBLE
#pragma OPENCL EXTENSION cl_khr_fp64 : enable
typedef double real;
#else
typedef float real;
#endif

__kernel void field(__global const real *X, __global const real *C, __global const real *AN, __global const real *MU,
                    __global const real *SA, __global const real *CORE, int m, __global real *out) {
    int i = get_group_id(0), l = get_local_id(0);
    real x = X[3 * i], y = X[3 * i + 1], z = X[3 * i + 2];
    real gx = 0, gy = 0, gz = 0, in = 0;
    for (int j = l; j < m; j += LOCAL) {
        real rx = x - C[3 * j], ry = y - C[3 * j + 1], rz = z - C[3 * j + 2];
        real ax = AN[3 * j], ay = AN[3 * j + 1], az = AN[3 * j + 2];
        real R2 = rx * rx + ry * ry + rz * rz + CORE[j];
        real R3 = R2 * sqrt(R2);
        real nr = rx * ax + ry * ay + rz * az;
        real k = 3 * nr / (R2 * R3), mu = MU[j], s = SA[j] / R3;
        gx += -mu * (ax / R3 - k * rx) + s * rx;
        gy += -mu * (ay / R3 - k * ry) + s * ry;
        gz += -mu * (az / R3 - k * rz) + s * rz;
        in -= nr / R3;
    }
    __local real sx[LOCAL], sy[LOCAL], sz[LOCAL], si[LOCAL];
    sx[l] = gx; sy[l] = gy; sz[l] = gz; si[l] = in;
    barrier(CLK_LOCAL_MEM_FENCE);
    for (int h = LOCAL / 2; h > 0; h >>= 1) {
        if (l < h) { sx[l] += sx[l + h]; sy[l] += sy[l + h]; sz[l] += sz[l + h]; si[l] += si[l + h]; }
        barrier(CLK_LOCAL_MEM_FENCE);
    }
    if (l == 0) { out[4 * i] = sx[0]; out[4 * i + 1] = sy[0]; out[4 * i + 2] = sz[0]; out[4 * i + 3] = si[0]; }
}
"""


def available():
    return gpu.device() is not None


@lru_cache(maxsize=1)
def _program():
    import pyopencl as cl
    d = gpu.device()
    double = "cl_khr_fp64" in d.extensions
    ctx = cl.Context([d])
    opts = [f"-DLOCAL={LOCAL}"] + (["-DDOUBLE"] if double else [])
    prog = cl.Program(ctx, SOURCE).build(options=opts)
    return ctx, cl.CommandQueue(ctx), cl.Kernel(prog, "field"), np.float64 if double else np.float32


class Sums:
    """The panels' sources and doublets held on the card, to sum at any points."""

    def __init__(self, c, an, mu, sa, core2):
        import pyopencl as cl
        self.cl = cl
        self.ctx, self.queue, self.kernel, self.real = _program()
        mf = cl.mem_flags

        def put(a):
            return cl.Buffer(self.ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=np.ascontiguousarray(a, self.real).ravel())
        self.m = len(c)
        self.bufs = [put(c), put(an), put(mu), put(sa), put(core2)]

    def __call__(self, X):
        """(gradient of the potential (n, 3), the solid-angle sum telling inside from outside (n))."""
        cl, n = self.cl, len(X)
        out = np.empty((n, 4), self.real)
        if not n:
            return out[:, :3].astype(float), out[:, 3].astype(float)
        mf = cl.mem_flags
        x = cl.Buffer(self.ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=np.ascontiguousarray(X, self.real).ravel())
        o = cl.Buffer(self.ctx, mf.WRITE_ONLY, out.nbytes)
        self.kernel(self.queue, (n * LOCAL,), (LOCAL,), x, *self.bufs, np.int32(self.m), o)
        cl.enqueue_copy(self.queue, out, o)
        return out[:, :3].astype(float), out[:, 3].astype(float)
