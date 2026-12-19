//! Python bindings for retrieval over an immutable, filtered Memoria snapshot.
#![forbid(unsafe_code)]

mod buffers;
mod lexical_index;
mod tag_graph;

use lexical_index::LexicalIndex;
use pyo3::types::PyModule;
use pyo3::{pymodule, Bound, PyResult};
use tag_graph::TagGraph;

/// Register the two indexes used by the Python retrieval engine.
#[pymodule]
fn memoria_native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    use pyo3::types::PyModuleMethods;

    module.add("API_VERSION", 1)?;
    module.add_class::<LexicalIndex>()?;
    module.add_class::<TagGraph>()
}
