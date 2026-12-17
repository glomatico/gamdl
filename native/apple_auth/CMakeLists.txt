cmake_minimum_required(VERSION 3.24)
project(gamdl_apple_auth LANGUAGES C CXX)

set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_C_VISIBILITY_PRESET hidden)
set(CMAKE_CXX_VISIBILITY_PRESET hidden)
set(CMAKE_VISIBILITY_INLINES_HIDDEN ON)
set(CMAKE_POLICY_VERSION_MINIMUM 3.5)
include(FetchContent)

# Sources are downloaded only when building Gamdl, never when using a wheel.
# Hashes cover release archives rather than mutable Git branches.
set(ENABLE_PROGRAMS OFF CACHE BOOL "" FORCE)
set(ENABLE_TESTING OFF CACHE BOOL "" FORCE)
set(MBEDTLS_FATAL_WARNINGS OFF CACHE BOOL "" FORCE)
set(USE_SHARED_MBEDTLS_LIBRARY OFF CACHE BOOL "" FORCE)
set(USE_STATIC_MBEDTLS_LIBRARY ON CACHE BOOL "" FORCE)
FetchContent_Declare(mbedtls
    URL https://github.com/Mbed-TLS/mbedtls/releases/download/mbedtls-3.6.8/mbedtls-3.6.8.tar.bz2
    URL_HASH SHA256=bc54b818e87f49c0b3281dd85d24adaede0e63b4e822e3fbd49c005a38b9595b)
set(JSON_BuildTests OFF CACHE BOOL "" FORCE)
set(JSON_Install OFF CACHE BOOL "" FORCE)
FetchContent_Declare(json
    URL https://codeload.github.com/nlohmann/json/tar.gz/refs/tags/v3.12.0
    URL_HASH SHA256=4b92eb0c06d10683f7447ce9406cb97cd4b453be18d7279320f7b2f025c10187)
FetchContent_MakeAvailable(mbedtls json)

if(NOT APPLE)
    FetchContent_Declare(plist
        URL https://codeload.github.com/libimobiledevice/libplist/tar.gz/refs/tags/2.7.0
        URL_HASH SHA256=66fa17a29270cb25ceaf189430ea38037c066652c2989b58d7ef6120b1a208d3)
    FetchContent_MakeAvailable(plist)
    # libplist ships an Autotools build. Compile its C API, without C++ wrappers
    # or command-line tools. Disable the DLL-only initializer as in vcpkg's port.
    file(READ "${plist_SOURCE_DIR}/src/plist.c" plist_c)
    string(REPLACE "extern void plist_xml_init(void);"
        "#ifndef LIBPLIST_STATIC\nextern void plist_xml_init(void);" plist_c "${plist_c}")
    string(REPLACE "#ifndef HAVE_MEMMEM"
        "#endif\n#ifndef HAVE_MEMMEM" plist_c "${plist_c}")
    file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/plist.c" CONTENT "${plist_c}" @ONLY)
    file(GLOB plist_sources "${plist_SOURCE_DIR}/src/*.c")
    list(REMOVE_ITEM plist_sources "${plist_SOURCE_DIR}/src/plist.c")
    add_library(plist STATIC ${plist_sources} "${CMAKE_CURRENT_BINARY_DIR}/plist.c"
        "${plist_SOURCE_DIR}/libcnary/node.c" "${plist_SOURCE_DIR}/libcnary/node_list.c")
    target_include_directories(plist PUBLIC "${plist_SOURCE_DIR}/include"
        PRIVATE "${plist_SOURCE_DIR}/src" "${plist_SOURCE_DIR}/libcnary/include")
    target_compile_definitions(plist PUBLIC LIBPLIST_STATIC PRIVATE PACKAGE_VERSION="2.7.0")
    if(WIN32)
        target_compile_definitions(plist PRIVATE _CRT_SECURE_NO_WARNINGS)
    else()
        target_compile_definitions(plist PRIVATE HAVE_STRNDUP)
        target_link_libraries(plist PRIVATE m)
    endif()
    install(TARGETS plist ARCHIVE DESTINATION lib)
endif()

set(sdk "${CMAKE_CURRENT_LIST_DIR}/../vendor/apple-auth")
# Remove the pre-0.1.4 compatibility header from incremental build trees.
# GCC 10 support is now provided directly by the SDK.
file(REMOVE "${CMAKE_CURRENT_BINARY_DIR}/include/data_mask.hpp")
set(sources
    adi/core.cpp adi/key_derivation.cpp adi/file_key/mutation.cpp
    adi/state.cpp adi/otp.cpp adi/mac.cpp adi/android.cpp adi/parameters.cpp
    adi/provisioning.cpp adi/provisioning/mixer.cpp adi/provisioning/seed.cpp
    api/c_api.cpp api/client_api.cpp
    crypto/crypto.cpp crypto/session_crypto.cpp crypto/srp.cpp
    sap/session.cpp sap/certificate.cpp store/core.cpp
    client/client.cpp client/client_support.cpp client/file_io.cpp
    client/session_storage.cpp client/state_storage.cpp client/external_transport.cpp
    client/authentication.cpp client/store.cpp)
list(TRANSFORM sources PREPEND "${sdk}/src/")
add_library(apple_auth_sdk STATIC ${sources})
target_compile_features(apple_auth_sdk PUBLIC cxx_std_20)
target_include_directories(apple_auth_sdk PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/include"
    "${sdk}/src" "${sdk}/include")
file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/include/apple_auth/export.h" CONTENT
    "#pragma once\n#define APPLE_AUTH_EXPORT\n")
file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/include/apple_auth/client_export.h" CONTENT
    "#pragma once\n#define APPLE_AUTH_CLIENT_EXPORT\n")
target_link_libraries(apple_auth_sdk PRIVATE mbedcrypto mbedx509 nlohmann_json::nlohmann_json)
if(APPLE)
    target_sources(apple_auth_sdk PRIVATE "${sdk}/src/client/apple_plist.cpp")
    target_link_libraries(apple_auth_sdk PRIVATE "-framework CoreFoundation")
else()
    target_link_libraries(apple_auth_sdk PRIVATE plist)
    target_compile_definitions(apple_auth_sdk PRIVATE APPLE_AUTH_PLIST_UNIX_DATE)
endif()
if(MSVC)
    target_compile_options(apple_auth_sdk PRIVATE /utf-8 /permissive-)
    target_compile_definitions(apple_auth_sdk PRIVATE NOMINMAX)
endif()
install(TARGETS apple_auth_sdk mbedcrypto mbedx509 ARCHIVE DESTINATION lib)
