//! Native-endian float64 buffers shared with `NumPy`.

use pyo3::types::PyBytes;
use pyo3::{Bound, PyResult, Python};
use std::mem;

/// Write directly into Python-owned bytes without an intermediate byte vector.
pub(super) fn scores<'py>(py: Python<'py>, values: &[f64]) -> PyResult<Bound<'py, PyBytes>> {
    PyBytes::new_with(py, mem::size_of_val(values), |bytes| {
        for (chunk, value) in bytes.chunks_exact_mut(mem::size_of::<f64>()).zip(values) {
            chunk.copy_from_slice(&value.to_ne_bytes());
        }
        Ok(())
    })
}
