//! Addresses of the statically linked SDK's C API, used by its private ctypes bindings.

use pyo3::prelude::*;

include!(concat!(env!("OUT_DIR"), "/apple_auth_symbols.rs"));

#[pyfunction]
pub fn apple_auth_symbols() -> Vec<(&'static str, usize)> {
    symbols()
}
