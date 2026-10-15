//! The tantivy index over `chunks` and the shadow lexical retriever.
//!
//! Mirrors `fa.retrievers.LexicalFilingRetriever`: match with
//! `websearch_to_tsquery`, rank by `ts_rank_cd(..., 1)`, keep `k`; when fewer
//! than `min(k, 5)` chunks match, top up with the OR query over the
//! `plainto_tsquery` lexemes. Filters follow `_filter_clause`: CIKs, forms
//! and section labels apply when non-empty; an accession list applies
//! whenever present (an empty list matches nothing). A filing-date range is
//! an index-only extra (the app expresses dates as resolved accessions).

use std::ops::Bound;
use std::path::Path;
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use tantivy::collector::{Collector, SegmentCollector};
use tantivy::columnar::Column;
use tantivy::postings::{Postings, SegmentPostings};
use tantivy::query::{AllQuery, BooleanQuery, Occur, PhraseQuery, Query, RangeQuery, TermQuery, TermSetQuery};
use tantivy::schema::{
    Field, IndexRecordOption, NumericOptions, Schema, TextFieldIndexing, TextOptions, STORED, STRING,
};
use tantivy::tokenizer::{TextAnalyzer, Token, TokenStream, Tokenizer};
use tantivy::{DocId, DocSet, Index, IndexReader, IndexWriter, Score, SegmentOrdinal, SegmentReader, TantivyDocument, Term, TERMINATED};

use crate::analyzer;
use crate::rank::{rank_cd, Occurrence, RankQuery};
use crate::tsquery::{plainto_or_query, websearch_to_tsquery, TsQuery};

pub const TOKENIZER: &str = "pg_english";
/// `LEXICAL_MIN_AND_HITS` in fa/retrievers.py.
pub const MIN_AND_HITS: usize = 5;

/// The tantivy tokenizer: Postgres `to_tsvector('english', ...)` lexemes at
/// their Postgres positions (stop words leave gaps).
#[derive(Clone, Default)]
pub struct PgEnglishTokenizer;

pub struct PgTokenStream {
    tokens: Vec<Token>,
    index: usize,
}

impl Tokenizer for PgEnglishTokenizer {
    type TokenStream<'a> = PgTokenStream;

    fn token_stream<'a>(&'a mut self, text: &'a str) -> PgTokenStream {
        let (lexemes, _) = analyzer::index_tokens(text);
        let tokens = lexemes
            .into_iter()
            .map(|l| Token { offset_from: 0, offset_to: 0, position: l.position as usize, text: l.text, position_length: 1 })
            .collect();
        PgTokenStream { tokens, index: 0 }
    }
}

impl TokenStream for PgTokenStream {
    fn advance(&mut self) -> bool {
        if self.index < self.tokens.len() {
            self.index += 1;
            true
        } else {
            false
        }
    }

    fn token(&self) -> &Token {
        &self.tokens[self.index - 1]
    }

    fn token_mut(&mut self) -> &mut Token {
        &mut self.tokens[self.index - 1]
    }
}

/// Index fields.
#[derive(Clone, Copy)]
pub struct Fields {
    pub chunk_id: Field,
    pub document_id: Field,
    pub ordinal: Field,
    pub cik: Field,
    pub form: Field,
    pub accession: Field,
    pub section_label: Field,
    pub filing_date: Field,
    pub report_date: Field,
    pub pg_len: Field,
    pub text: Field,
}

pub fn schema() -> (Schema, Fields) {
    let mut b = Schema::builder();
    let num = || NumericOptions::default().set_indexed().set_fast().set_stored();
    let text_options = TextOptions::default().set_indexing_options(
        TextFieldIndexing::default()
            .set_tokenizer(TOKENIZER)
            .set_index_option(IndexRecordOption::WithFreqsAndPositions)
            .set_fieldnorms(false),
    );
    let fields = Fields {
        chunk_id: b.add_u64_field("chunk_id", num()),
        document_id: b.add_u64_field("document_id", NumericOptions::default().set_stored()),
        ordinal: b.add_u64_field("ordinal", NumericOptions::default().set_stored()),
        cik: b.add_u64_field("cik", num()),
        form: b.add_text_field("form", STRING | STORED),
        accession: b.add_text_field("accession", STRING | STORED),
        section_label: b.add_text_field("section_label", STRING | STORED),
        filing_date: b.add_u64_field("filing_date", num()),
        report_date: b.add_u64_field("report_date", NumericOptions::default().set_stored()),
        pg_len: b.add_u64_field("pg_len", NumericOptions::default().set_fast()),
        text: b.add_text_field("text", text_options),
    };
    (b.build(), fields)
}

fn fields_of(schema: &Schema) -> tantivy::Result<Fields> {
    let f = |name: &str| schema.get_field(name);
    Ok(Fields {
        chunk_id: f("chunk_id")?,
        document_id: f("document_id")?,
        ordinal: f("ordinal")?,
        cik: f("cik")?,
        form: f("form")?,
        accession: f("accession")?,
        section_label: f("section_label")?,
        filing_date: f("filing_date")?,
        report_date: f("report_date")?,
        pg_len: f("pg_len")?,
        text: f("text")?,
    })
}

/// One `chunks` row as exported by `scripts/capture_search_golden.py export`.
#[derive(Debug, Clone, Deserialize)]
pub struct ChunkRow {
    pub id: u64,
    pub document_id: u64,
    pub accession: String,
    pub cik: u64,
    pub form: String,
    pub filing_date: String,
    pub report_date: Option<String>,
    pub section_label: Option<String>,
    pub ordinal: u64,
    pub header: Option<String>,
    pub content: String,
}

impl ChunkRow {
    /// `coalesce(header, '') || ' ' || content`, the text behind `chunks.tsv`.
    pub fn indexed_text(&self) -> String {
        format!("{} {}", self.header.as_deref().unwrap_or(""), self.content)
    }
}

/// `YYYY-MM-DD` as the integer `YYYYMMDD` (ordered like the date).
pub fn date_key(date: &str) -> Option<u64> {
    let digits: String = date.chars().filter(char::is_ascii_digit).collect();
    (digits.len() == 8).then(|| digits.parse().ok()).flatten()
}

/// The search filters (`_filter_clause` semantics plus a date range).
#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct Filters {
    pub ciks: Option<Vec<u64>>,
    pub forms: Option<Vec<String>>,
    pub accessions: Option<Vec<String>>,
    pub section_labels: Option<Vec<String>>,
    #[serde(default)]
    pub filing_date_from: Option<String>,
    #[serde(default)]
    pub filing_date_to: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Leg {
    And,
    Or,
}

#[derive(Debug, Clone, Serialize)]
pub struct Hit {
    pub chunk_id: u64,
    pub score: f32,
    pub leg: Leg,
}

#[derive(Debug, Clone, Serialize)]
pub struct SearchOutcome {
    pub hits: Vec<Hit>,
    /// Chunks matching the AND (websearch) query under the filters.
    pub and_total: usize,
    /// Chunks matching the OR query (only when the top-up ran).
    pub or_total: Option<usize>,
    pub topped_up: bool,
}

pub struct SearchIndex {
    pub index: Index,
    pub reader: IndexReader,
    pub fields: Fields,
}

pub fn register_tokenizer(index: &Index) {
    index.tokenizers().register(TOKENIZER, TextAnalyzer::from(PgEnglishTokenizer));
}

/// Adds one chunk to a writer.
pub fn add_chunk(writer: &IndexWriter, fields: &Fields, row: &ChunkRow) -> tantivy::Result<()> {
    let text = row.indexed_text();
    let (_, pg_len) = analyzer::index_tokens(&text);
    let mut doc = TantivyDocument::default();
    doc.add_u64(fields.chunk_id, row.id);
    doc.add_u64(fields.document_id, row.document_id);
    doc.add_u64(fields.ordinal, row.ordinal);
    doc.add_u64(fields.cik, row.cik);
    doc.add_text(fields.form, &row.form);
    doc.add_text(fields.accession, &row.accession);
    if let Some(label) = &row.section_label {
        doc.add_text(fields.section_label, label);
    }
    if let Some(key) = date_key(&row.filing_date) {
        doc.add_u64(fields.filing_date, key);
    }
    if let Some(key) = row.report_date.as_deref().and_then(date_key) {
        doc.add_u64(fields.report_date, key);
    }
    doc.add_u64(fields.pg_len, u64::from(pg_len));
    doc.add_text(fields.text, &text);
    writer.add_document(doc)?;
    Ok(())
}

impl SearchIndex {
    pub fn create_in_ram() -> tantivy::Result<Self> {
        let (schema, fields) = schema();
        let index = Index::create_in_ram(schema);
        register_tokenizer(&index);
        let reader = index.reader()?;
        Ok(SearchIndex { index, reader, fields })
    }

    pub fn create_in_dir(path: &Path) -> tantivy::Result<Self> {
        let (schema, fields) = schema();
        let index = Index::create_in_dir(path, schema)?;
        register_tokenizer(&index);
        let reader = index.reader()?;
        Ok(SearchIndex { index, reader, fields })
    }

    pub fn open(path: &Path) -> tantivy::Result<Self> {
        let index = Index::open_in_dir(path)?;
        register_tokenizer(&index);
        let fields = fields_of(&index.schema())?;
        let reader = index.reader()?;
        Ok(SearchIndex { index, reader, fields })
    }

    /// The app's lexical retriever: AND query, then the OR top-up.
    pub fn lexical_search(&self, query: &str, filters: &Filters, k: usize) -> tantivy::Result<SearchOutcome> {
        let (and_hits, and_total) = match websearch_to_tsquery(query) {
            Some(tree) => self.ranked(&tree, filters, k)?,
            None => (Vec::new(), 0),
        };
        let mut hits: Vec<Hit> = and_hits.into_iter().map(|(chunk_id, score)| Hit { chunk_id, score, leg: Leg::And }).collect();
        let topped_up = hits.len() < k.min(MIN_AND_HITS);
        let mut or_total = None;
        if topped_up {
            let (or_hits, total) = match plainto_or_query(query) {
                Some(tree) => self.ranked(&tree, filters, k)?,
                None => (Vec::new(), 0),
            };
            or_total = Some(total);
            for (chunk_id, score) in or_hits {
                if !hits.iter().any(|h| h.chunk_id == chunk_id) {
                    hits.push(Hit { chunk_id, score, leg: Leg::Or });
                }
            }
            hits.truncate(k);
        }
        Ok(SearchOutcome { hits, and_total, or_total, topped_up })
    }

    /// Every chunk matching `tree` under `filters`, ranked by ts_rank_cd;
    /// returns the top `k` (score desc, chunk id asc on ties) and the count.
    pub fn ranked(&self, tree: &TsQuery, filters: &Filters, k: usize) -> tantivy::Result<(Vec<(u64, f32)>, usize)> {
        let Some(query) = self.build_query(tree, filters) else {
            return Ok((Vec::new(), 0));
        };
        let collector = RankCollector { rank: Arc::new(RankQuery::new(tree)), text: self.fields.text };
        let searcher = self.reader.searcher();
        let mut all = searcher.search(&query, &collector)?;
        let total = all.len();
        all.sort_by(|a, b| b.1.total_cmp(&a.1).then(a.0.cmp(&b.0)));
        all.truncate(k);
        Ok((all, total))
    }

    /// The tantivy query for `tree` plus filters; `None` when the filters
    /// can match nothing (an empty accession list).
    pub fn build_query(&self, tree: &TsQuery, filters: &Filters) -> Option<Box<dyn Query>> {
        let f = &self.fields;
        let mut clauses: Vec<(Occur, Box<dyn Query>)> = vec![(Occur::Must, text_query(tree, f.text))];
        if let Some(ciks) = filters.ciks.as_ref().filter(|v| !v.is_empty()) {
            clauses.push((Occur::Must, Box::new(TermSetQuery::new(ciks.iter().map(|&c| Term::from_field_u64(f.cik, c))))));
        }
        if let Some(forms) = filters.forms.as_ref().filter(|v| !v.is_empty()) {
            clauses.push((Occur::Must, Box::new(TermSetQuery::new(forms.iter().map(|v| Term::from_field_text(f.form, v))))));
        }
        if let Some(accessions) = &filters.accessions {
            if accessions.is_empty() {
                return None;
            }
            clauses.push((
                Occur::Must,
                Box::new(TermSetQuery::new(accessions.iter().map(|v| Term::from_field_text(f.accession, v)))),
            ));
        }
        if let Some(labels) = filters.section_labels.as_ref().filter(|v| !v.is_empty()) {
            clauses.push((
                Occur::Must,
                Box::new(TermSetQuery::new(labels.iter().map(|v| Term::from_field_text(f.section_label, v)))),
            ));
        }
        let from = filters.filing_date_from.as_deref().and_then(date_key);
        let to = filters.filing_date_to.as_deref().and_then(date_key);
        if from.is_some() || to.is_some() {
            let bound = |v: Option<u64>| v.map_or(Bound::Unbounded, |v| Bound::Included(Term::from_field_u64(f.filing_date, v)));
            clauses.push((Occur::Must, Box::new(RangeQuery::new(bound(from), bound(to)))));
        }
        Some(Box::new(BooleanQuery::new(clauses)))
    }
}

/// Translates a tsquery into a tantivy matching query (ranking is separate).
pub fn text_query(tree: &TsQuery, field: Field) -> Box<dyn Query> {
    match tree {
        TsQuery::Term(t) => Box::new(TermQuery::new(Term::from_field_text(field, t), IndexRecordOption::Basic)),
        TsQuery::Not(child) => Box::new(BooleanQuery::new(vec![
            (Occur::Must, Box::new(AllQuery) as Box<dyn Query>),
            (Occur::MustNot, text_query(child, field)),
        ])),
        TsQuery::And(..) => {
            let mut parts = Vec::new();
            flatten_and(tree, &mut parts);
            Box::new(BooleanQuery::new(parts.into_iter().map(|p| (Occur::Must, text_query(p, field))).collect()))
        }
        TsQuery::Or(..) => {
            let mut parts = Vec::new();
            flatten_or(tree, &mut parts);
            Box::new(BooleanQuery::new(parts.into_iter().map(|p| (Occur::Should, text_query(p, field))).collect()))
        }
        TsQuery::Phrase(..) => match phrase_terms(tree) {
            Some(terms) => Box::new(PhraseQuery::new_with_offset(
                terms.into_iter().map(|(offset, t)| (offset, Term::from_field_text(field, &t))).collect(),
            )),
            // Not produced by the english config (phrases are chains of
            // lexemes); match on all lexemes instead of failing.
            None => {
                let lexemes = tree.lexemes();
                Box::new(BooleanQuery::new(
                    lexemes
                        .iter()
                        .map(|t| {
                            (Occur::Must, Box::new(TermQuery::new(Term::from_field_text(field, t), IndexRecordOption::Basic)) as Box<dyn Query>)
                        })
                        .collect(),
                ))
            }
        },
    }
}

fn flatten_and<'a>(tree: &'a TsQuery, out: &mut Vec<&'a TsQuery>) {
    match tree {
        TsQuery::And(a, b) => {
            flatten_and(a, out);
            flatten_and(b, out);
        }
        other => out.push(other),
    }
}

fn flatten_or<'a>(tree: &'a TsQuery, out: &mut Vec<&'a TsQuery>) {
    match tree {
        TsQuery::Or(a, b) => {
            flatten_or(a, out);
            flatten_or(b, out);
        }
        other => out.push(other),
    }
}

/// A phrase chain as (offset, lexeme) pairs: `a <-> b <2> c` is
/// `[(0, a), (1, b), (3, c)]`. `None` if the phrase is not a chain of terms.
pub fn phrase_terms(tree: &TsQuery) -> Option<Vec<(usize, String)>> {
    fn walk(tree: &TsQuery, out: &mut Vec<(usize, String)>) -> Option<usize> {
        match tree {
            TsQuery::Term(t) => {
                out.push((0, t.clone()));
                Some(0)
            }
            TsQuery::Phrase(left, right, distance) => {
                let end = walk(left, out)?;
                let TsQuery::Term(t) = right.as_ref() else { return None };
                let offset = end + usize::from(*distance);
                out.push((offset, t.clone()));
                Some(offset)
            }
            _ => None,
        }
    }
    let mut out = Vec::new();
    walk(tree, &mut out)?;
    Some(out)
}

/// Scores every matching document with ts_rank_cd from its postings.
struct RankCollector {
    rank: Arc<RankQuery>,
    text: Field,
}

struct RankSegment {
    rank: Arc<RankQuery>,
    postings: Vec<Option<SegmentPostings>>,
    chunk_id: Column<u64>,
    pg_len: Column<u64>,
    positions: Vec<u32>,
    occurrences: Vec<Occurrence>,
    out: Vec<(u64, f32)>,
}

impl Collector for RankCollector {
    type Fruit = Vec<(u64, f32)>;
    type Child = RankSegment;

    fn for_segment(&self, _segment: SegmentOrdinal, reader: &SegmentReader) -> tantivy::Result<RankSegment> {
        let inverted = reader.inverted_index(self.text)?;
        let mut postings = Vec::with_capacity(self.rank.lexemes.len());
        for lexeme in &self.rank.lexemes {
            let term = Term::from_field_text(self.text, lexeme);
            postings.push(inverted.read_postings(&term, IndexRecordOption::WithFreqsAndPositions)?);
        }
        let fast = reader.fast_fields();
        Ok(RankSegment {
            rank: Arc::clone(&self.rank),
            postings,
            chunk_id: fast.u64("chunk_id")?,
            pg_len: fast.u64("pg_len")?,
            positions: Vec::new(),
            occurrences: Vec::new(),
            out: Vec::new(),
        })
    }

    fn requires_scoring(&self) -> bool {
        false
    }

    fn merge_fruits(&self, fruits: Vec<Vec<(u64, f32)>>) -> tantivy::Result<Vec<(u64, f32)>> {
        Ok(fruits.into_iter().flatten().collect())
    }
}

impl SegmentCollector for RankSegment {
    type Fruit = Vec<(u64, f32)>;

    fn collect(&mut self, doc: DocId, _score: Score) {
        self.occurrences.clear();
        for (lexeme, postings) in self.postings.iter_mut().enumerate() {
            let Some(postings) = postings.as_mut() else { continue };
            if postings.doc() == TERMINATED {
                continue;
            }
            if postings.doc() < doc && postings.seek(doc) != doc {
                continue;
            }
            if postings.doc() != doc {
                continue;
            }
            self.positions.clear();
            postings.positions(&mut self.positions);
            self.occurrences.extend(self.positions.iter().map(|&position| Occurrence { position, lexeme }));
        }
        let length = self.pg_len.first(doc).unwrap_or(0) as u32;
        let score = rank_cd(&self.rank, &mut self.occurrences, length);
        let chunk_id = self.chunk_id.first(doc).unwrap_or(0);
        self.out.push((chunk_id, score));
    }

    fn harvest(self) -> Vec<(u64, f32)> {
        self.out
    }
}
