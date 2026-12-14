"""Weather over the large map, for the eye only (ROADMAP §15): rain and cloud carried along by the wind on the graphics card.

Nothing here changes a result: radar and weapon losses come from the site's weather settings, not from these particles.
Rain drops and cloud puffs live in a square round where the camera looks. Each frame an OpenCL kernel moves them by the
wind (rangewind.quick at 10 m above the ground, a grid sampled between its points), drops fall to the ground and start
again at the top, and anything carried off one side comes back on the other. Weather zones drawn on the map (Site.weather_zones)
set the rain and the share of sky covered where they lie, so a particle shows only where its zone has enough of it.

The air moves faster than it really does, so that it can be seen to move at the map's scale (VISIBLE). Without an OpenCL
graphics card the animation is off and the range shows the weather standing still (ui.effects).
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from . import gpu

RAIN_MOST = 700              # drops at the heaviest rain, as ui.effects draws them
PUFFS = 40                   # cloud puffs under a fully covered sky, likewise
GRID = 24                    # wind, ground and zone grid points along each side of the square
FALL = 1.2                   # s a drop takes to fall the shown column (ui.effects.FALL)
VISIBLE = 120.0              # s for the wind to carry the weather across half the square, at the least
SPRING_TOP = 1.5             # the rain column is at most this many times half the square high, as in ui.effects

SOURCE = r"""
float grid(__global const float *g, int n, float x0, float y0, float dx, float x, float y) {
    float s = clamp((x - x0) / dx, 0.0f, n - 1.001f), t = clamp((y - y0) / dx, 0.0f, n - 1.001f);
    int i = (int)s, j = (int)t;
    float a = s - i, b = t - j;
    return (1 - b) * ((1 - a) * g[j * n + i] + a * g[j * n + i + 1]) + b * ((1 - a) * g[(j + 1) * n + i] + a * g[(j + 1) * n + i + 1]);
}

float wrap(float x, float lo, float w) {
    float r = fmod(x - lo, w);
    return lo + (r < 0 ? r + w : r);
}

/* p: x, y, height (above the ground for rain, above the sea for cloud), seed. out: x, y, z, shown (0 or 1).
   g: 5 grids of n x n: wind east, wind north, ground, rain (mm/h), cover (0 to 1). */
__kernel void step(__global float4 *p, __global float4 *out, __global const float *g, int n, float x0, float y0, float dx,
                   float cx, float cy, float side, float dt, float speed, float fall, float top, int rain) {
    int k = get_global_id(0);
    float4 q = p[k];
    int nn = n * n;
    float u = grid(g, n, x0, y0, dx, q.x, q.y), v = grid(g + nn, n, x0, y0, dx, q.x, q.y);
    q.x = wrap(q.x + speed * u * dt, cx - side, 2 * side);
    q.y = wrap(q.y + speed * v * dt, cy - side, 2 * side);
    float shown;
    float ground = grid(g + 2 * nn, n, x0, y0, dx, q.x, q.y);
    if (rain) {
        q.z = wrap(q.z - fall * dt, 0.0f, top);
        float r = grid(g + 3 * nn, n, x0, y0, dx, q.x, q.y);
        float many = r > 0 ? clamp(60 * sqrt(r), 60.0f, (float)RAIN_MOST) / RAIN_MOST : 0.0f;
        shown = q.w < many ? 1.0f : 0.0f;
        out[k] = (float4)(q.x, q.y, ground + q.z, shown);
    } else {
        float c = grid(g + 4 * nn, n, x0, y0, dx, q.x, q.y);
        shown = q.w < c ? 1.0f : 0.0f;
        out[k] = (float4)(q.x, q.y, q.z, shown);
    }
    p[k] = q;
}
"""


@lru_cache(maxsize=1)
def _program():
    import pyopencl as cl
    ctx = cl.Context([gpu.device()])
    return ctx, cl.CommandQueue(ctx), cl.Program(ctx, SOURCE).build(options=[f"-DRAIN_MOST={RAIN_MOST}"])


def available():
    """Whether the animation can run: an OpenCL graphics card is there."""
    return gpu.device() is not None


def local(site, x, y):
    """(rain mm/h, cloud cover 0 to 1) at points: the site's weather, then each zone drawn on the map over it, in order."""
    from . import air, ground
    w = {**air.CLEAR, **site.weather}
    x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
    rain = np.full(x.shape, float(w["rain"] or 0.0))
    cover = np.full(x.shape, float(w["cloud_cover"]) / 100 if w["cloud"] else 0.0)
    for _, z, pts in site.weather_zones:
        inside = ground.inside(x, y, pts)
        if "rain" in z:
            rain = np.where(inside, float(z["rain"]), rain)
        if "cloud_cover" in z:
            cover = np.where(inside, float(z["cloud_cover"]) / 100, cover)
    return rain, cover


def any_weather(site):
    """Whether there is rain or cloud anywhere: the site's own, or in a zone."""
    from . import air
    w = {**air.CLEAR, **site.weather}
    return bool(w["rain"] or w["cloud"] or any(z.get("rain") or z.get("cloud_cover") for _, z, _ in site.weather_zones))


def grids(site, centre, half, n=GRID, wind=None):
    """(x0, y0, dx, g) with g the five n x n grids the kernel reads, float32, rows along y."""
    from . import rangewind
    xs = centre[0] + np.linspace(-half, half, n)
    ys = centre[1] + np.linspace(-half, half, n)
    X, Y = np.meshgrid(xs, ys)
    if wind is None:
        wind = rangewind.quick(site, site.wind, site.wind_dir, half, n=n, centre=centre)
    rain, cover = local(site, X, Y)
    g = np.stack([wind["u"], wind["v"], site.surface(X, Y), rain, cover]).astype(np.float32)
    return float(xs[0]), float(ys[0]), float(xs[1] - xs[0]), g


def seeds(n, centre, half, seed, low, high):
    """Particles spread evenly over the square: x, y, height from low to high, and a seed from 0 to 1 that says how dense
    the weather must be for each to show."""
    r = np.random.default_rng(seed)
    return np.c_[centre[0] + half * (2 * r.random(n) - 1), centre[1] + half * (2 * r.random(n) - 1),
                 low + (high - low) * r.random(n), r.random(n)].astype(np.float32)


def speed_for(site, half):
    """How many times faster than the real wind the weather moves on screen, so it crosses half the square in VISIBLE s."""
    return max(1.0, half / (VISIBLE * max(float(site.wind), .5)))


def step_numpy(p, grid, centre, half, dt, speed, fall, top, rain):
    """The kernel's step in numpy, for tests: (new p, out)."""
    x0, y0, dx, g = grid
    n = g.shape[1]

    def at(G, x, y):
        s = np.clip((x - x0) / dx, 0, n - 1.001)
        t = np.clip((y - y0) / dx, 0, n - 1.001)
        i, j = s.astype(int), t.astype(int)
        a, b = s - i, t - j
        return (1 - b) * ((1 - a) * G[j, i] + a * G[j, i + 1]) + b * ((1 - a) * G[j + 1, i] + a * G[j + 1, i + 1])

    def wrap(x, lo, w):
        return lo + np.mod(x - lo, w)
    q = p.astype(np.float64).copy()
    u, v = at(g[0], q[:, 0], q[:, 1]), at(g[1], q[:, 0], q[:, 1])
    q[:, 0] = wrap(q[:, 0] + speed * u * dt, centre[0] - half, 2 * half)
    q[:, 1] = wrap(q[:, 1] + speed * v * dt, centre[1] - half, 2 * half)
    gr = at(g[2], q[:, 0], q[:, 1])
    if rain:
        q[:, 2] = wrap(q[:, 2] - fall * dt, 0.0, top)
        r = at(g[3], q[:, 0], q[:, 1])
        many = np.where(r > 0, np.clip(60 * np.sqrt(np.maximum(r, 0)), 60, RAIN_MOST) / RAIN_MOST, 0)
        out = np.c_[q[:, :2], gr + q[:, 2], q[:, 3] < many]
    else:
        out = np.c_[q[:, :3], q[:, 3] < at(g[4], q[:, 0], q[:, 1])]
    return q.astype(np.float32), out.astype(np.float32)


class Sky:
    """Rain and cloud particles on the graphics card, for one site, round a centre that follows the camera."""

    def __init__(self, site):
        import pyopencl as cl
        from . import air
        self.cl = cl
        self.ctx, self.queue, prog = _program()
        self.step = cl.Kernel(prog, "step")
        self.site = site
        w = {**air.CLEAR, **site.weather}
        self.base, self.cloud_top = float(w["cloud_base"]), float(w["cloud_top"])
        self.rain_top = float(w["rain_top"])
        self.key = None
        self.drops = self.puffs = None

    def _buffers(self, centre, half):
        cl, mf = self.cl, self.cl.mem_flags
        top = max(min(self.rain_top, SPRING_TOP * half), 1.0)
        low, high = self.base, self.base + .3 * max(self.cloud_top - self.base, 0.0)    # puff bases, as ui.effects
        self.top = top
        self.p = {"rain": cl.Buffer(self.ctx, mf.READ_WRITE | mf.COPY_HOST_PTR, hostbuf=seeds(RAIN_MOST, centre, half, 7, 0, top)),
                  "cloud": cl.Buffer(self.ctx, mf.READ_WRITE | mf.COPY_HOST_PTR, hostbuf=seeds(PUFFS, centre, half, 11, low, high))}
        self.out = {"rain": np.empty((RAIN_MOST, 4), np.float32), "cloud": np.empty((PUFFS, 4), np.float32)}
        self.dev_out = {k: cl.Buffer(self.ctx, mf.WRITE_ONLY, v.nbytes) for k, v in self.out.items()}

    def frame(self, centre, half, dt):
        """Move the weather on by dt seconds of screen time round centre. Returns {"rain": (V, shown), "cloud": (V, shown)}."""
        cl = self.cl
        centre = (float(centre[0]), float(centre[1]))
        key = (round(centre[0] / (half / 4)), round(centre[1] / (half / 4)), round(np.log2(half) * 2))
        if key != self.key:                                       # the camera moved a quarter of the square, or zoomed
            if self.key is None or key[2] != self.key[2]:
                self._buffers(centre, half)
            self.grid = grids(self.site, centre, half)
            self.g = cl.Buffer(self.ctx, cl.mem_flags.READ_ONLY | cl.mem_flags.COPY_HOST_PTR, hostbuf=np.ascontiguousarray(self.grid[3]))
            self.key, self.centre, self.half = key, centre, half
        x0, y0, dx, g = self.grid
        speed = speed_for(self.site, self.half)
        fall = self.top / FALL
        events = []
        for k, rain in (("rain", 1), ("cloud", 0)):
            n = len(self.out[k])
            self.step(self.queue, (n,), None, self.p[k], self.dev_out[k], self.g, np.int32(g.shape[1]), np.float32(x0),
                           np.float32(y0), np.float32(dx), np.float32(self.centre[0]), np.float32(self.centre[1]),
                           np.float32(self.half), np.float32(dt), np.float32(speed), np.float32(fall), np.float32(self.top),
                           np.int32(rain))
            events.append(cl.enqueue_copy(self.queue, self.out[k], self.dev_out[k], is_blocking=False))
        cl.wait_for_events(events)
        return {k: (v[:, :3].astype(float), v[:, 3] > .5) for k, v in self.out.items()}
