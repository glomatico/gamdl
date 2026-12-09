//! Gamdl's native media processing, streaming and Apple Account support.

use pyo3::prelude::*;

mod alac;
mod apple_auth;
mod decrypt;
mod input;
mod mp3_tags;
mod remux;
mod store_playback;
mod stream;
mod tags;
mod video_mux;

#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    // I/O concurrency is independent of worker count. A small runtime avoids
    // spreading variable-sized fragments across one allocator arena per CPU.
    // Respect Tokio's existing environment override for CPU-heavy workloads.
    let mut runtime = tokio::runtime::Builder::new_multi_thread();
    runtime.enable_all();
    if std::env::var_os("TOKIO_WORKER_THREADS").is_none() {
        runtime.worker_threads(std::thread::available_parallelism().map_or(2, |n| n.get().min(2)));
    }
    pyo3_async_runtimes::tokio::init(runtime);
    m.add_function(wrap_pyfunction!(tags::write_mp4_tags, m)?)?;
    m.add_function(wrap_pyfunction!(tags::write_mp4_tags_bounded, m)?)?;
    m.add_function(wrap_pyfunction!(mp3_tags::write_mp3_tags, m)?)?;
    m.add_function(wrap_pyfunction!(tags::read_mp4_title_id, m)?)?;
    m.add_function(wrap_pyfunction!(tags::read_mp4_organize_tags, m)?)?;
    m.add_function(wrap_pyfunction!(mp3_tags::read_mp3_organize_tags, m)?)?;
    m.add_function(wrap_pyfunction!(remux::remux_mp4, m)?)?;
    m.add_function(wrap_pyfunction!(remux::remux_mp4_file, m)?)?;
    m.add_function(wrap_pyfunction!(video_mux::mux_av_mp4, m)?)?;
    m.add_function(wrap_pyfunction!(video_mux::mux_av_mp4_file, m)?)?;
    m.add_class::<stream::NativeStream>()?;
    m.add_function(wrap_pyfunction!(apple_auth::apple_auth_symbols, m)?)?;
    m.add_function(wrap_pyfunction!(store_playback::store_playback_proof, m)?)?;
    Ok(())
}
