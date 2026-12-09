use std::{env, fs, path::PathBuf};

fn main() {
    println!("cargo:rerun-if-changed=apple_auth/CMakeLists.txt");
    println!("cargo:rerun-if-changed=vendor/apple-auth");
    let target = env::var("TARGET").unwrap();
    let mut config = cmake::Config::new("apple_auth");
    config.profile("Release");
    // Avoid oversubscribing small build runners while Cargo builds other crates.
    config.env("CMAKE_BUILD_PARALLEL_LEVEL", "2");
    let dst = config.build();
    println!("cargo:rustc-link-search=native={}/lib", dst.display());
    for library in ["apple_auth_sdk", "mbedx509", "mbedcrypto"] {
        println!("cargo:rustc-link-lib=static={library}");
    }
    if target.contains("apple") {
        println!("cargo:rustc-link-lib=framework=CoreFoundation");
        println!("cargo:rustc-link-lib=c++");
    } else {
        println!("cargo:rustc-link-lib=static=plist");
        if target.contains("windows") {
            for library in ["advapi32", "crypt32", "bcrypt"] {
                println!("cargo:rustc-link-lib={library}");
            }
        } else {
            println!("cargo:rustc-link-lib=stdc++");
        }
    }

    // Only addresses cross this bridge. The pinned Python SDK declares the
    // actual ctypes signatures, so there is no second hand-maintained C ABI.
    let header = fs::read_to_string("vendor/apple-auth/include/apple_auth/client_c_api.h")
        .expect("apple-auth client header");
    let names: Vec<_> = header
        .split("APPLE_AUTH_CLIENT_EXPORT")
        .skip(1)
        .map(|declaration| {
            declaration
                .split_once('(')
                .expect("exported function")
                .0
                .split_whitespace()
                .last()
                .expect("function name")
        })
        .collect();
    let mut generated = String::from("unsafe extern \"C\" {\n");
    for name in &names {
        assert!(name.starts_with("aauth_"));
        generated.push_str(&format!("fn {name}();\n"));
    }
    generated.push_str("}\nfn symbols() -> Vec<(&'static str, usize)> {\nvec![\n");
    for name in &names {
        generated.push_str(&format!("(\"{name}\", {name} as *const () as usize),\n"));
    }
    generated.push_str("]\n}\n");
    fs::write(
        PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("apple_auth_symbols.rs"),
        generated,
    )
    .expect("write apple-auth address table");
}
