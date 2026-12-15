//! Geometry the window rebuilds every animation frame, compiled. `rcsrange/native.py` holds the same functions in
//! numpy, gives identical results, and is used when this module is missing or switched off.

use numpy::ndarray::{Array2, Array3, ArrayView1, ArrayView2};
use numpy::{IntoPyArray, PyArray1, PyArray2, PyArray3, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;

type Mesh<'py> = (Bound<'py, PyArray2<f64>>, Bound<'py, PyArray2<i64>>);

fn cross(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}

fn unit(a: [f64; 3]) -> [f64; 3] {
    let l = (a[0] * a[0] + a[1] * a[1] + a[2] * a[2]).sqrt();
    [a[0] / l, a[1] / l, a[2] / l]
}

/// (u, w, a): two directions across the axis and the axis itself, as markers._frame chooses them.
fn frame(axis: [f64; 3]) -> ([f64; 3], [f64; 3], [f64; 3]) {
    let a = unit(axis);
    let up = if a[2].abs() < 0.9 { [0.0, 0.0, 1.0] } else { [1.0, 0.0, 0.0] };
    let u = unit(cross(a, up));
    (u, cross(a, u), a)
}

fn vec3(v: ArrayView1<f64>) -> PyResult<[f64; 3]> {
    if v.len() != 3 {
        return Err(PyValueError::new_err("a point or direction needs 3 numbers"));
    }
    Ok([v[0], v[1], v[2]])
}

fn profile(p: &ArrayView2<f64>) -> PyResult<()> {
    if p.ncols() != 2 || p.nrows() < 2 {
        return Err(PyValueError::new_err("a profile needs at least two (radius, height) rows"));
    }
    Ok(())
}

/// The turned surface of one profile about the axis from the origin, unit-scaled: vertices in profile-major order.
fn ring_points(prof: &ArrayView2<f64>, axis: [f64; 3], n: usize) -> Vec<[f64; 3]> {
    let (u, w, a) = frame(axis);
    let mut ring = Vec::with_capacity(n);
    for i in 0..n {
        let t = 2.0 * std::f64::consts::PI * i as f64 / n as f64;
        let (s, c) = t.sin_cos();
        ring.push([c * u[0] + s * w[0], c * u[1] + s * w[1], c * u[2] + s * w[2]]);
    }
    let mut out = Vec::with_capacity(prof.nrows() * n);
    for k in 0..prof.nrows() {
        let (r, h) = (prof[[k, 0]], prof[[k, 1]]);
        for q in &ring {
            out.push([r * q[0] + h * a[0], r * q[1] + h * a[1], r * q[2] + h * a[2]]);
        }
    }
    out
}

/// Faces of one turned part, offset by `start`, in markers.lathe's order: per band, the first triangles, then the second.
fn bands(rows: usize, n: usize, start: i64, f: &mut Vec<[i64; 3]>) {
    let n64 = n as i64;
    for k in 0..rows as i64 - 1 {
        for i in 0..n64 {
            let j = (i + 1) % n64;
            f.push([start + k * n64 + i, start + k * n64 + j, start + (k + 1) * n64 + j]);
        }
        for i in 0..n64 {
            let j = (i + 1) % n64;
            f.push([start + k * n64 + i, start + (k + 1) * n64 + j, start + (k + 1) * n64 + i]);
        }
    }
}

fn to_arrays<'py>(py: Python<'py>, v: Vec<[f64; 3]>, f: Vec<[i64; 3]>) -> Mesh<'py> {
    let nv = v.len();
    let nf = f.len();
    let v = Array2::from_shape_vec((nv, 3), v.into_iter().flatten().collect()).expect("3 per vertex");
    let f = Array2::from_shape_vec((nf, 3), f.into_iter().flatten().collect()).expect("3 per face");
    (v.into_pyarray(py), f.into_pyarray(py))
}

/// Turn a profile of (radius, height) rows about an axis from base, with n sides: (V, F).
#[pyfunction]
fn lathe<'py>(py: Python<'py>, prof: PyReadonlyArray2<f64>, base: PyReadonlyArray1<f64>, axis: PyReadonlyArray1<f64>,
              n: usize) -> PyResult<Mesh<'py>> {
    let prof = prof.as_array();
    profile(&prof)?;
    if n < 3 {
        return Err(PyValueError::new_err("a turned part needs at least 3 sides"));
    }
    let b = vec3(base.as_array())?;
    let pts = ring_points(&prof, vec3(axis.as_array())?, n);
    let v = pts.into_iter().map(|p| [p[0] + b[0], p[1] + b[1], p[2] + b[2]]).collect();
    let mut f = Vec::with_capacity(2 * n * (prof.nrows() - 1));
    bands(prof.nrows(), n, 0, &mut f);
    Ok(to_arrays(py, v, f))
}

/// Many copies of one turned profile about one axis, copy k scaled by scales[k] and moved to bases[k]: one (V, F).
#[pyfunction]
fn lathes<'py>(py: Python<'py>, prof: PyReadonlyArray2<f64>, bases: PyReadonlyArray2<f64>, scales: PyReadonlyArray1<f64>,
               axis: PyReadonlyArray1<f64>, n: usize) -> PyResult<Mesh<'py>> {
    let prof = prof.as_array();
    profile(&prof)?;
    let (bases, scales) = (bases.as_array(), scales.as_array());
    if bases.ncols() != 3 || bases.nrows() != scales.len() {
        return Err(PyValueError::new_err("one base (x, y, z) is needed per scale"));
    }
    if n < 3 {
        return Err(PyValueError::new_err("a turned part needs at least 3 sides"));
    }
    let unit_pts = ring_points(&prof, vec3(axis.as_array())?, n);
    let per = unit_pts.len();
    let mut v = Vec::with_capacity(per * scales.len());
    let mut f = Vec::with_capacity(2 * n * (prof.nrows() - 1) * scales.len());
    for k in 0..scales.len() {
        let s = scales[k];
        let b = [bases[[k, 0]], bases[[k, 1]], bases[[k, 2]]];
        v.extend(unit_pts.iter().map(|p| [b[0] + s * p[0], b[1] + s * p[1], b[2] + s * p[2]]));
        bands(prof.nrows(), n, (k * per) as i64, &mut f);
    }
    Ok(to_arrays(py, v, f))
}

/// Points along many polylines, as numpy.interp on each coordinate. Line k is points[starts[k]..starts[k+1]] with
/// running distances dist over the same rows; at[k] are distances along it. Returns (lines, len(at[k]), 3).
#[pyfunction]
fn along<'py>(py: Python<'py>, points: PyReadonlyArray2<f64>, dist: PyReadonlyArray1<f64>, starts: PyReadonlyArray1<i64>,
              at: PyReadonlyArray2<f64>) -> PyResult<Bound<'py, PyArray3<f64>>> {
    let (p, d, s, at) = (points.as_array(), dist.as_array(), starts.as_array(), at.as_array());
    if p.ncols() != 3 || p.nrows() != d.len() || s.len() != at.nrows() + 1 {
        return Err(PyValueError::new_err("points, distances, starts and at do not fit together"));
    }
    let mut out = Array3::<f64>::zeros((at.nrows(), at.ncols(), 3));
    for k in 0..at.nrows() {
        let (a, b) = (s[k] as usize, s[k + 1] as usize);
        if a >= b || b > p.nrows() {
            return Err(PyValueError::new_err("a line has no points"));
        }
        let dk = &d.as_slice().ok_or_else(|| PyValueError::new_err("distances must be contiguous"))?[a..b];
        for j in 0..at.ncols() {
            let x = at[[k, j]];
            let row: [f64; 3] = if x <= dk[0] {
                [p[[a, 0]], p[[a, 1]], p[[a, 2]]]
            } else if x >= dk[dk.len() - 1] {
                [p[[b - 1, 0]], p[[b - 1, 1]], p[[b - 1, 2]]]
            } else {
                let i = dk.partition_point(|&q| q <= x) - 1;       // dk[i] <= x < dk[i + 1]
                let t = (x - dk[i]) / (dk[i + 1] - dk[i]);
                let (r0, r1) = (a + i, a + i + 1);
                [0, 1, 2].map(|c| p[[r0, c]] + t * (p[[r1, c]] - p[[r0, c]]))
            };
            for c in 0..3 {
                out[[k, j, c]] = row[c];
            }
        }
    }
    Ok(out.into_pyarray(py))
}

/// Apply terrain brush strokes in order to heights h at points (x, y), as terrain.Site.height does.
/// Each row of s is (op, x, y, radius, value, c0, c1, c2): op 0 raise by value, 1 flatten toward value, 2 smooth
/// toward the plane c0 + c1 (x - sx) + c2 (y - sy). Weight (1 - (d / r)^2)^2 inside the radius, none outside.
#[pyfunction]
fn strokes<'py>(py: Python<'py>, x: PyReadonlyArray1<f64>, y: PyReadonlyArray1<f64>, h: PyReadonlyArray1<f64>,
                s: PyReadonlyArray2<f64>) -> PyResult<Bound<'py, PyArray1<f64>>> {
    let (x, y, s) = (x.as_array(), y.as_array(), s.as_array());
    let mut h = h.as_array().to_owned();
    if x.len() != y.len() || x.len() != h.len() || (s.nrows() > 0 && s.ncols() != 8) {
        return Err(PyValueError::new_err("points, heights and strokes do not fit together"));
    }
    let rows: Vec<[f64; 8]> = (0..s.nrows()).map(|k| std::array::from_fn(|c| s[[k, c]])).collect();
    let (xs, ys) = (x.to_vec(), y.to_vec());
    let hs = h.as_slice_mut().expect("an owned array is contiguous");
    // each point depends only on the strokes before it at that point, so points run in parallel, strokes in order
    py.detach(|| {
        hs.par_iter_mut().enumerate().for_each(|(i, hi)| {
            for &[op, sx, sy, r, val, c0, c1, c2] in &rows {
                let (dx, dy) = (xs[i] - sx, ys[i] - sy);
                let d2 = dx * dx + dy * dy;
                if !(d2 < r * r) {
                    continue;
                }
                let q2 = d2 / (r * r);
                let w = (1.0 - q2) * (1.0 - q2);
                *hi = if op == 0.0 {
                    *hi + w * val
                } else if op == 1.0 {
                    *hi + w * (val - *hi)
                } else {
                    *hi + 0.7 * w * (c0 + c1 * dx + c2 * dy - *hi)
                };
            }
        })
    });
    Ok(h.into_pyarray(py))
}

mod euler;

/// The detailed airflow method's steps on the processor (see euler.rs). u: (5, N) cells; link: (N); six: (M, 6);
/// ghosts: normal and wall speed (G, 4), corner cells (G, 8), weights (G, 8), speed along the wall (G, 4);
/// inv: 1 / cell size along x, then y, then z; dims: nx, ny, nz, mirrored below, mirrored above; free: (5);
/// alphas: CFL times each stage's share. Returns u after `steps` steps.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn euler_run<'py>(py: Python<'py>, u: PyReadonlyArray2<f32>, link: PyReadonlyArray1<i32>, six: PyReadonlyArray2<i32>,
                  gh_n: PyReadonlyArray2<f32>, gh_i: PyReadonlyArray2<i32>, gh_w: PyReadonlyArray2<f32>,
                  gh_t: PyReadonlyArray2<f32>, inv: PyReadonlyArray1<f32>, dims: PyReadonlyArray1<i32>,
                  free: PyReadonlyArray1<f32>, alphas: PyReadonlyArray1<f32>, steps: usize) -> PyResult<Bound<'py, PyArray2<f32>>> {
    let (ua, d) = (u.as_array(), dims.as_array());
    if d.len() != 5 || ua.shape()[0] != 5 {
        return Err(PyValueError::new_err("euler_run: dims must hold 5 numbers and u 5 rows"));
    }
    let n = (d[0] * d[1] * d[2]) as usize;
    if ua.shape()[1] != n || link.as_array().len() != n {
        return Err(PyValueError::new_err("euler_run: u and link must hold nx * ny * nz cells"));
    }
    let (gn, gi, gw, gt) = (gh_n.as_array(), gh_i.as_array(), gh_w.as_array(), gh_t.as_array());
    let gh: Vec<euler::Ghost> = (0..gn.shape()[0])
        .map(|k| euler::Ghost {
            n: std::array::from_fn(|j| gn[[k, j]]),
            i: std::array::from_fn(|j| gi[[k, j]]),
            w: std::array::from_fn(|j| gw[[k, j]]),
            t: std::array::from_fn(|j| gt[[k, j]]),
        })
        .collect();
    let link: Vec<i32> = link.as_array().iter().copied().collect();
    let six: Vec<i32> = six.as_array().iter().copied().collect();
    let inv: Vec<f32> = inv.as_array().iter().copied().collect();
    let fr = free.as_array();
    let alphas: Vec<f32> = alphas.as_array().iter().copied().collect();
    let start: Vec<f32> = ua.iter().copied().collect();                     // row by row: the five quantities in turn
    let grid = euler::Grid { nx: d[0], ny: d[1], nz: d[2], lo: d[3] != 0, hi: d[4] != 0,
                             free: std::array::from_fn(|j| fr[j]), link: &link, six: &six, gh: &gh, inv: &inv };
    let out = py.detach(|| euler::run(start, &grid, &alphas, steps));
    let arr = numpy::ndarray::Array2::from_shape_vec((5, n), out).map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(arr.into_pyarray(py))
}

#[pymodule]
fn rcsrange_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(lathe, m)?)?;
    m.add_function(wrap_pyfunction!(lathes, m)?)?;
    m.add_function(wrap_pyfunction!(along, m)?)?;
    m.add_function(wrap_pyfunction!(strokes, m)?)?;
    m.add_function(wrap_pyfunction!(euler_run, m)?)?;
    Ok(())
}
