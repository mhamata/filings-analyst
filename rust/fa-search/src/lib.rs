//! Shadow lexical search over filing chunks (Rust phase 5, slice 5.9).
//!
//! A tantivy index that reproduces the app's Postgres keyword search
//! (`fa.retrievers.LexicalFilingRetriever`): the `english` text-search
//! analyzer ([`pgparse`], [`analyzer`]), `websearch_to_tsquery` and the OR
//! top-up query ([`tsquery`]), `ts_rank_cd(..., 1)` ranking ([`rank`]) and the
//! filters ([`index`]). Shadow only: the app still searches Postgres, which
//! stays the system of record for `chunks` and for dense search.

pub mod analyzer;
pub mod index;
pub mod pgparse;
pub mod rank;
pub mod tsquery;
