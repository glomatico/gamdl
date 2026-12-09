//! Store subscription playback proof framing (sbsync types 302 and 308).
//! The wire layout is documented in native/apple_auth/README.md.

use aes::{
    Aes128,
    cipher::{BlockEncrypt, KeyInit, generic_array::GenericArray},
};
use hmac::{Hmac, Mac};
use pyo3::{exceptions::PyValueError, prelude::*, types::PyBytes};
use sha1::{Digest, Sha1};
use std::time::{SystemTime, UNIX_EPOCH};

const HEADER: [u8; 4] = [4, 2, 0, 1];
const MAC_MASK: [u8; 20] = [
    0x29, 0x8b, 0x81, 0xfb, 0xf2, 0x21, 0x8c, 0xfd, 0xf4, 0xda, 0xfd, 0x4f, 0x09, 0x99, 0x0e, 0xa5,
    0xc6, 0x7a, 0x26, 0xc1,
];
const WRAPPING_KEY: [u8; 16] = [
    0x7a, 0x95, 0x7c, 0x7b, 0xca, 0x06, 0xe4, 0x62, 0x2d, 0x6c, 0xea, 0xaa, 0xc9, 0x39, 0xc6, 0x90,
];
const IV: [u8; 16] = [
    0x26, 0xec, 0x5a, 0xf1, 0x2f, 0x71, 0xab, 0x6a, 0xd2, 0x94, 0x3e, 0xae, 0x68, 0x4d, 0xd8, 0xc3,
];

fn proof(
    dsid: u64,
    machine: &[u8; 18],
    profile: &[u8; 60],
    kind: u32,
    now: u64,
    entropy: &[u8; 684],
) -> [u8; 708] {
    let mut packet = [0u8; 708];
    packet[..4].copy_from_slice(&HEADER);
    packet[4..16].copy_from_slice(&entropy[..12]);
    let mut plain = [0u8; 672];
    plain.copy_from_slice(&entropy[12..]);
    let mut offset = 0;
    let mut field = |tag: u64, size: usize, value: Option<&[u8]>| {
        let padded = (size / 16 + 1) * 16;
        plain[offset..offset + 8].copy_from_slice(&tag.to_be_bytes());
        plain[offset + 8..offset + 12].copy_from_slice(&(padded as u32).to_be_bytes());
        plain[offset + 12..offset + 16].copy_from_slice(&(size as u32).to_be_bytes());
        if let Some(value) = value {
            plain[offset + 16..offset + 16 + size].copy_from_slice(value);
        }
        offset += 16 + padded;
    };
    field(0x0fce6514f2ff4860, 4, Some(&kind.to_be_bytes()));
    field(0x8e338ed8f25c1ca1, 8, Some(&dsid.to_be_bytes()));
    field(0x5fcac2ce0b03ac4a, 4, Some(&0x42u32.to_be_bytes()));
    field(0x31aec49c4e24b122, 4, Some(&[0; 4]));
    field(0x991cf04adddb793e, 4, Some(&[1, 0x49, 0, 0]));
    field(0x191244a82046603d, 8, Some(&now.to_be_bytes()));
    field(0x7cec558d741cf3f5, 60, Some(profile));
    field(0x2c23cac3ac541d05, 4, None);
    field(0x9c89d589224c9b38, 48, None);
    let mut created = [0u8; 16];
    created[8..].copy_from_slice(&now.to_be_bytes());
    field(0x5581caa1d0a845b3, 16, Some(&created));
    field(0x8ae076c3bcdfd5d8, 103, None);
    field(
        0x38ed5984ca76529d,
        8,
        Some(&(now + 30 * 86400).to_be_bytes()),
    );
    field(
        0xc48273000e5f4895,
        16,
        Some(&[0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]),
    );
    field(
        0xbdc367843cf56853,
        12,
        Some(&[0, 0, 0, 1, 0, 0, 0, 0, 5, 0, 0, 2]),
    );
    debug_assert_eq!(offset, plain.len());

    let mut hash = Sha1::new();
    hash.update(HEADER);
    hash.update(machine);
    hash.update(dsid.to_be_bytes());
    hash.update(&packet[4..16]);
    let hash = hash.finalize();
    let mut key = GenericArray::clone_from_slice(&hash[..16]);
    Aes128::new(&WRAPPING_KEY.into()).encrypt_block(&mut key);
    let cipher = Aes128::new(&key);
    let mut previous = IV;
    for (source, destination) in plain
        .chunks_exact(16)
        .zip(packet[16..688].chunks_exact_mut(16))
    {
        let mut block = GenericArray::clone_from_slice(source);
        for (value, previous) in block.iter_mut().zip(previous) {
            *value ^= previous;
        }
        cipher.encrypt_block(&mut block);
        destination.copy_from_slice(&block);
        previous.copy_from_slice(&block);
    }
    let mut mac_key = MAC_MASK;
    for (value, hash) in mac_key.iter_mut().zip(hash) {
        *value ^= hash;
    }
    let mut mac =
        <Hmac<Sha1> as Mac>::new_from_slice(&mac_key).expect("HMAC accepts any key length");
    mac.update(&packet[..688]);
    packet[688..].copy_from_slice(&mac.finalize().into_bytes());
    packet
}

#[pyfunction]
pub fn store_playback_proof(
    py: Python<'_>,
    dsid: u64,
    machine_id: &[u8],
    profile_data: &[u8],
    sync_type: u32,
) -> PyResult<Py<PyBytes>> {
    let machine = machine_id
        .try_into()
        .map_err(|_| PyValueError::new_err("Playback machine ID must be 18 bytes"))?;
    let profile = profile_data
        .try_into()
        .map_err(|_| PyValueError::new_err("Store machine header must be 60 bytes"))?;
    if dsid == 0 || !matches!(sync_type, 302 | 308) {
        return Err(PyValueError::new_err(
            "Invalid Store playback account or sync type",
        ));
    }
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| PyValueError::new_err("Invalid system clock"))?
        .as_secs();
    let mut entropy = [0u8; 684];
    getrandom::fill(&mut entropy)
        .map_err(|_| PyValueError::new_err("System randomness unavailable"))?;
    Ok(PyBytes::new(py, &proof(dsid, machine, profile, sync_type, now, &entropy)).unbind())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn matches_independent_track_and_lease_wire_vectors() {
        for (kind, expected) in [
            (302, "f1516a9ce971af6eea7b67e485f4d10e232a40a0"),
            (308, "2615a8a75563e5fa0d3c90b600680a60313ea31f"),
        ] {
            let packet = proof(12345, &[b'M'; 18], &[b'P'; 60], kind, 1700000000, &[0; 684]);
            assert_eq!(format!("{:x}", Sha1::digest(packet)), expected);
        }
    }
}
