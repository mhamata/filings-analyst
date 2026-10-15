//! A small, fast, non-cryptographic hasher (the Fx hash used by rustc) for
//! the analysis' internal lookup tables, whose keys are short strings the
//! calculation builds (line keys, period labels, evidence ids).
//!
//! Only lookups use it: every map whose iteration order reaches a result is
//! an [`indexmap::IndexMap`], which iterates in insertion order whatever the
//! hasher, and the `HashMap`/`HashSet`s that use it are never iterated. So
//! the hasher changes speed, not results. std's default SipHash was a
//! visible share of `analyze` in the S1.4 profile.

use std::hash::{BuildHasherDefault, Hasher};

/// `BuildHasher` for [`FxHasher`].
pub type FastHash = BuildHasherDefault<FxHasher>;

const SEED: u64 = 0x51_7c_c1_b7_27_22_0a_95;

/// The Fx hasher: one rotate, xor and multiply per word.
#[derive(Clone, Copy, Debug, Default)]
pub struct FxHasher {
    hash: u64,
}

impl FxHasher {
    #[inline]
    fn add(&mut self, word: u64) {
        self.hash = (self.hash.rotate_left(5) ^ word).wrapping_mul(SEED);
    }
}

impl Hasher for FxHasher {
    #[inline]
    fn write(&mut self, bytes: &[u8]) {
        let mut chunks = bytes.chunks_exact(8);
        for chunk in &mut chunks {
            self.add(u64::from_le_bytes(chunk.try_into().expect("eight bytes")));
        }
        let mut rest = chunks.remainder();
        if rest.len() >= 4 {
            self.add(u64::from(u32::from_le_bytes(rest[..4].try_into().expect("four bytes"))));
            rest = &rest[4..];
        }
        for byte in rest {
            self.add(u64::from(*byte));
        }
    }

    #[inline]
    fn write_u8(&mut self, value: u8) {
        self.add(u64::from(value));
    }

    #[inline]
    fn write_u32(&mut self, value: u32) {
        self.add(u64::from(value));
    }

    #[inline]
    fn write_u64(&mut self, value: u64) {
        self.add(value);
    }

    #[inline]
    fn write_usize(&mut self, value: usize) {
        self.add(value as u64);
    }

    #[inline]
    fn finish(&self) -> u64 {
        self.hash
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::hash::{BuildHasher, Hash};

    #[test]
    fn equal_keys_hash_equally_and_borrowed_forms_match_owned() {
        let build = FastHash::default();
        let owned = (String::from("revenue"), String::from("Q3 2025"));
        let borrowed = ("revenue", "Q3 2025");
        assert_eq!(build.hash_one(&owned), build.hash_one(borrowed));
        let mut first = FxHasher::default();
        "evidence".hash(&mut first);
        let mut second = FxHasher::default();
        "evidencf".hash(&mut second);
        assert_ne!(first.finish(), second.finish());
    }
}
