//! The shadow retriever over a small in-memory index: filters follow the
//! app's `_filter_clause`, thin AND results are topped up with the OR query,
//! and scores equal Postgres' `ts_rank_cd(tsv, query, 1)`. The expected scores
//! were read from Postgres 17 (`select ts_rank_cd(to_tsvector('english', t),
//! websearch_to_tsquery('english', q), 1)`), so no database is needed here.

use fa_search::index::{add_chunk, ChunkRow, Filters, Leg, SearchIndex};

fn row(id: u64, cik: u64, form: &str, accession: &str, date: &str, label: &str, content: &str) -> ChunkRow {
    ChunkRow {
        id,
        document_id: id,
        accession: accession.to_string(),
        cik,
        form: form.to_string(),
        filing_date: date.to_string(),
        report_date: None,
        section_label: Some(label.to_string()),
        ordinal: 0,
        header: None,
        content: content.to_string(),
    }
}

fn index() -> SearchIndex {
    let index = SearchIndex::create_in_ram().expect("ram index");
    let mut writer = index.index.writer_with_num_threads(1, 15_000_000).expect("writer");
    let rows = [
        row(1, 100, "10-K", "a-1", "2025-02-01", "1A", "Tariffs Tariffs raised costs. Tariffs on China imports."),
        row(2, 100, "10-Q", "a-2", "2025-05-01", "PII-1A", "Supply chain disruption hurt margins; the supply chain recovered."),
        row(3, 200, "10-K", "b-1", "2024-02-01", "7", "Revenue grew on cloud demand."),
        row(4, 200, "10-K", "b-1", "2024-02-01", "1A", "Tariffs and a chain of suppliers."),
        row(5, 300, "8-K", "c-1", "2026-01-15", "", "Cloud revenue and supply commentary."),
    ];
    for r in &rows {
        add_chunk(&writer, &index.fields, r).expect("add");
    }
    writer.commit().expect("commit");
    index.reader.reload().expect("reload");
    index
}

fn ids(index: &SearchIndex, query: &str, filters: &Filters) -> Vec<u64> {
    index.lexical_search(query, filters, 30).expect("search").hits.iter().map(|h| h.chunk_id).collect()
}

#[test]
fn ranks_with_postgres_ts_rank_cd_scores() {
    let index = index();
    let filters = Filters { ciks: Some(vec![100]), ..Filters::default() };
    let hits = index.lexical_search("tariffs", &filters, 30).expect("search").hits;
    assert_eq!(hits[0].score, 0.144_269_51_f32);
    let hits = index.lexical_search("\"supply chain\" disruption", &filters, 30).expect("search").hits;
    assert_eq!(hits[0].score, 0.056_889_95_f32);
}

#[test]
fn a_cik_filter_keeps_other_issuers_out() {
    let filters = Filters { ciks: Some(vec![200]), ..Filters::default() };
    assert_eq!(ids(&index(), "tariffs", &filters), vec![4]);
}

#[test]
fn form_and_section_filters_combine_with_and() {
    let filters = Filters {
        forms: Some(vec!["10-K".into()]),
        section_labels: Some(vec!["1A".into()]),
        ..Filters::default()
    };
    assert_eq!(ids(&index(), "tariffs", &filters), vec![1, 4]);
}

#[test]
fn an_empty_accession_list_matches_nothing() {
    let filters = Filters { accessions: Some(Vec::new()), ..Filters::default() };
    assert!(ids(&index(), "tariffs", &filters).is_empty());
}

#[test]
fn an_empty_cik_list_means_no_cik_filter() {
    let filters = Filters { ciks: Some(Vec::new()), ..Filters::default() };
    assert_eq!(ids(&index(), "tariffs", &filters).len(), 2);
}

#[test]
fn a_filing_date_range_bounds_both_ends() {
    let filters = Filters {
        filing_date_from: Some("2025-01-01".into()),
        filing_date_to: Some("2025-12-31".into()),
        ..Filters::default()
    };
    assert_eq!(ids(&index(), "tariffs", &filters), vec![1]);
}

#[test]
fn a_quoted_phrase_needs_adjacent_words() {
    let filters = Filters::default();
    let outcome = index().lexical_search("\"supply chain\"", &filters, 30).expect("search");
    assert_eq!(outcome.and_total, 1);
}

#[test]
fn thin_and_results_are_topped_up_with_the_or_query() {
    let outcome = index().lexical_search("cloud tariffs", &Filters::default(), 30).expect("search");
    assert!(outcome.topped_up && outcome.and_total == 0);
    assert_eq!(outcome.or_total, Some(4));
    assert!(outcome.hits.iter().all(|h| h.leg == Leg::Or));
}

#[test]
fn negation_excludes_the_negated_term() {
    let filters = Filters::default();
    assert_eq!(index().lexical_search("tariffs -china", &filters, 30).expect("search").and_total, 1);
}
