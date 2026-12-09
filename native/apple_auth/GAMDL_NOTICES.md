# Apple Account SDK shipped with Gamdl

This package contains apple-auth v0.1.3, pinned at
https://github.com/apple-auth/apple-auth/commit/98c862f7bebc8283a9b87f1578e703f0765dc81d.
The upstream MIT license and third-party notices are included alongside this
file. Gamdl's native extension links the SDK and these dependencies:

| Component | Version | License | Source |
| --- | --- | --- | --- |
| Mbed TLS | 3.6.8 | Apache-2.0 | https://github.com/Mbed-TLS/mbedtls/releases/tag/mbedtls-3.6.8 |
| nlohmann/json | 3.12.0 | MIT | https://github.com/nlohmann/json/tree/v3.12.0 |
| libplist (Linux/Windows) | 2.7.0 | LGPL-2.1-or-later | https://github.com/libimobiledevice/libplist/tree/2.7.0 |

Corresponding license texts are in `LICENSES/`. CoreFoundation supplies plist
support on macOS. curl and the SDK's optional download modules are not linked.

The SDK's C/C++ source, the Python binding adaptations, and the complete build/
relink instructions ship in Gamdl's source distribution under
`native/vendor/apple-auth`, `native/apple_auth`, and `build_support`. Dependency archives are
pinned by URL and SHA-256 there. The SDK's byte-only `bit_cast` helper uses
equivalent `memcpy` operations for GCC 10 compatibility.
The libplist source modification disables its
DLL initializer for static linking; it is applied by that build recipe.
Rebuilding Gamdl's extension permits replacing or modifying these libraries.
