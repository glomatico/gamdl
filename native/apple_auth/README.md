# Bundled Apple Account client

Gamdl builds the MIT-licensed `apple-auth` SDK into `gamdl._native`.
The pinned submodule is in `native/vendor/apple-auth`; its Python bindings are
private to `gamdl._vendor.apple_auth`. Users install the normal Gamdl wheel.
There is no separately installed Python SDK or native authentication library.

## Sources and local changes

- SDK: https://github.com/apple-auth/apple-auth,
  commit `a8a86399f556fc861d4047ce427800178f72eca0` (v0.1.4).
- `CMakeLists.txt` selects the core/account/Store sources with the SDK's
  external-transport option. GCC 10 compatibility (manylinux2014) is provided
  upstream; no SDK source or Python binding patches are applied.
- `Library.from_symbols()` binds the SDK C ABI through a function-address table
  in `gamdl._native`. ctypes uses the upstream signatures and releases the GIL
  during native work.
- `collect_http_timings=False` disables the SDK's optional per-request timing
  collector for long-lived playback clients.
- `src/gamdl/api/apple_music/app/transport.py` supplies HTTPX HTTPS requests
  on the SDK worker thread, passing response bodies through unchanged.
  The SDK handles successful native Store login responses that omit the
  legacy `SetUserAndReset` action.
  The SDK owns authentication, request signing, redirects, cookies and state.
  The SDK's `apple-roots.pem` supplies two public Apple CA certificates,
  supplementing HTTPX's normal trusted roots.

The build downloads SHA-256-verified release sources for Mbed TLS 3.6.8
(Apache-2.0), nlohmann/json 3.12.0 (MIT), and libplist 2.7.0
(LGPL-2.1-or-later; Linux and Windows). macOS uses CoreFoundation for plists.
Their license texts and the SDK notices ship inside the Python package.
The CMake build disables libplist's DLL initializer for static linking,
as in the vcpkg port; the other dependency sources are unchanged.

To rebuild or relink the extension, including with a modified libplist:

```sh
git submodule update --init --recursive  # Git checkouts only
uv build --wheel
```

This requires Rust, a C/C++20 compiler and internet access for the pinned
build dependencies. CMake is supplied by the Python build environment.
The complete build recipe is in this directory and `native/build.rs`;
dependency source URLs and hashes are in `CMakeLists.txt`. CMake's
`FETCHCONTENT_SOURCE_DIR_*` settings can select local replacement sources;
for example, put `set(FETCHCONTENT_SOURCE_DIR_PLIST "/path/to/libplist" CACHE PATH "")`
in a toolchain file and run
`CMAKE_TOOLCHAIN_FILE=/absolute/path/to/overrides.cmake uv build --wheel`.
Wheel installation needs none of these build tools or downloads.

## Playback wire format

`native/src/store_playback.rs` implements Store subscription playback framing.
The protocol reference and deterministic comparison vectors come from
[`SyngUp/Hiro`, commit `6c41f63fdf4c495c41aa2db23d524a743de016e3`](https://github.com/SyngUp/Hiro/blob/6c41f63fdf4c495c41aa2db23d524a743de016e3/hiro/sbsync.py).
Hiro is not a runtime/build dependency. Kotone is separately bundled for
FairPlay license processing; it is not used for these playback proofs.

Each 708-byte packet consists of a 4-byte version, 12 random context bytes,
672 bytes of AES-CBC ciphertext, and a 20-byte HMAC-SHA1. The plaintext holds
14 tagged, padded fields, including the account DSID, request type (`302`
for dispatch, `308` for lease-start), creation/expiry times, and the SDK's
60-byte `X-Apple-AMD-M` machine header. Fresh OS randomness supplies context,
opaque fields and padding on every call.

The playback machine ID is the first 18 bytes of
`SHA256(b"gamdl:store-playback:v1\0" + native_hardware_hash)`. Its hex form plus
five zero-filled 14-character segments gives the playback GUID. The SDK's
saved Store GUID and identity remain authoritative for login and signing.
No separate playback state file is needed.
