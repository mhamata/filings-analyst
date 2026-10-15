//! `ts_rank_cd(tsv, query, 1)`: Postgres' cover-density rank (`tsrank.c`
//! `calc_rank_cd` and `Cover`) with normalization 1 (divide by
//! `ln(cnt_length + 1)`), default weights (every lexeme has weight D, 0.1).
//!
//! Inputs are the positions of the query's lexemes in one document, which
//! the index reads from its postings. Phrase operators inside a cover are
//! evaluated on every position seen in the window (Postgres keeps a short
//! per-operand position buffer); AND, OR and NOT covers follow Postgres
//! exactly.

use crate::tsquery::TsQuery;

/// The query compiled against a lexeme table.
#[derive(Debug, Clone)]
pub enum Node {
    Val(usize),
    Not(Box<Node>),
    And(Box<Node>, Box<Node>),
    Or(Box<Node>, Box<Node>),
    Phrase(Box<Node>, Box<Node>, u32),
}

/// A query ready for ranking: its distinct lexemes and the compiled tree.
#[derive(Debug, Clone)]
pub struct RankQuery {
    pub lexemes: Vec<String>,
    pub root: Node,
}

impl RankQuery {
    pub fn new(query: &TsQuery) -> Self {
        let lexemes = query.lexemes();
        let root = compile(query, &lexemes);
        RankQuery { lexemes, root }
    }
}

fn compile(query: &TsQuery, lexemes: &[String]) -> Node {
    match query {
        TsQuery::Term(t) => Node::Val(lexemes.iter().position(|l| l == t).expect("lexeme is in the table")),
        TsQuery::Not(c) => Node::Not(Box::new(compile(c, lexemes))),
        TsQuery::And(a, b) => Node::And(Box::new(compile(a, lexemes)), Box::new(compile(b, lexemes))),
        TsQuery::Or(a, b) => Node::Or(Box::new(compile(a, lexemes)), Box::new(compile(b, lexemes))),
        TsQuery::Phrase(a, b, d) => Node::Phrase(Box::new(compile(a, lexemes)), Box::new(compile(b, lexemes)), u32::from(*d)),
    }
}

/// The lexemes seen so far in a cover window, with their positions.
struct Window {
    exists: Vec<bool>,
    positions: Vec<Vec<u32>>,
}

impl Window {
    fn new(n: usize) -> Self {
        Window { exists: vec![false; n], positions: vec![Vec::new(); n] }
    }

    fn reset(&mut self) {
        self.exists.iter_mut().for_each(|e| *e = false);
        self.positions.iter_mut().for_each(Vec::clear);
    }

    fn add(&mut self, lexeme: usize, position: u32) {
        self.exists[lexeme] = true;
        let list = &mut self.positions[lexeme];
        if let Err(at) = list.binary_search(&position) {
            list.insert(at, position);
        }
    }

    fn eval(&self, node: &Node) -> bool {
        match node {
            Node::Val(i) => self.exists[*i],
            Node::Not(c) => !self.eval(c),
            Node::And(a, b) => self.eval(a) && self.eval(b),
            Node::Or(a, b) => self.eval(a) || self.eval(b),
            Node::Phrase(..) => !self.phrase_ends(node).is_empty(),
        }
    }

    /// End positions of phrase matches inside the window.
    fn phrase_ends(&self, node: &Node) -> Vec<u32> {
        match node {
            Node::Val(i) => self.positions[*i].clone(),
            Node::Phrase(left, right, distance) => {
                let left = self.phrase_ends(left);
                self.phrase_ends(right)
                    .into_iter()
                    .filter(|&r| r >= *distance && left.binary_search(&(r - distance)).is_ok())
                    .collect()
            }
            // Not produced by the english config inside a phrase; treat as
            // "present anywhere" so the cover search still terminates.
            other => {
                if self.eval(other) {
                    self.positions.iter().flatten().copied().collect()
                } else {
                    Vec::new()
                }
            }
        }
    }
}

/// One query-lexeme occurrence in the document (`DocRepresentation`).
#[derive(Debug, Clone, Copy)]
pub struct Occurrence {
    pub position: u32,
    pub lexeme: usize,
}

struct Extent {
    pos: usize,
    p: u32,
    q: u32,
    begin: usize,
    end: usize,
}

/// `Cover`: the next minimal window satisfying the query, from `ext.pos`.
fn cover(doc: &[Occurrence], query: &Node, window: &mut Window, ext: &mut Extent) -> bool {
    loop {
        window.reset();
        ext.p = u32::MAX;
        ext.q = 0;
        let mut lastpos = ext.pos;
        let mut found = false;
        let mut i = ext.pos;
        while i < doc.len() {
            window.add(doc[i].lexeme, doc[i].position);
            if window.eval(query) {
                if doc[i].position > ext.q {
                    ext.q = doc[i].position;
                    ext.end = i;
                    lastpos = i;
                    found = true;
                }
                break;
            }
            i += 1;
        }
        if !found {
            return false;
        }
        window.reset();
        let mut j = lastpos as isize;
        while j >= ext.pos as isize {
            let at = j as usize;
            window.add(doc[at].lexeme, doc[at].position);
            if window.eval(query) {
                if doc[at].position < ext.p {
                    ext.begin = at;
                    ext.p = doc[at].position;
                }
                break;
            }
            j -= 1;
        }
        if ext.p <= ext.q {
            ext.pos = (j + 1) as usize;
            return true;
        }
        ext.pos += 1;
    }
}

/// `ts_rank_cd(tsv, query, 1)` for a document whose query-lexeme
/// occurrences are `doc` (any order) and whose `cnt_length` is `doc_length`.
/// Returns Postgres' float4 value.
pub fn rank_cd(query: &RankQuery, doc: &mut [Occurrence], doc_length: u32) -> f32 {
    if doc.is_empty() {
        return 0.0;
    }
    doc.sort_by_key(|o| (o.position, o.lexeme));
    // Weight D is float4 0.1 in Postgres; invws = 1 / weight in double.
    let inv_weight = 1.0f64 / f64::from(0.1f32);
    let mut window = Window::new(query.lexemes.len());
    let mut ext = Extent { pos: 0, p: u32::MAX, q: 0, begin: 0, end: 0 };
    let mut wdoc = 0.0f64;
    while cover(doc, &query.root, &mut window, &mut ext) {
        let mut inv_sum = 0.0f64;
        for _ in ext.begin..=ext.end {
            inv_sum += inv_weight;
        }
        let cpos = ((ext.end - ext.begin + 1) as f64) / inv_sum;
        let span = ext.q as i64 - ext.p as i64;
        let entries = (ext.end - ext.begin) as i64;
        let mut noise = span - entries;
        if noise < 0 {
            noise = entries / 2;
        }
        wdoc += cpos / (1 + noise) as f64;
    }
    if doc_length > 0 {
        wdoc /= (f64::from(doc_length) + 1.0).ln();
    }
    wdoc as f32
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::analyzer::to_tsvector;
    use crate::tsquery::websearch_to_tsquery;

    /// Rank `text` against `query` the way the index does it.
    fn rank(text: &str, query: &str) -> f32 {
        let vector = to_tsvector(text);
        let rq = RankQuery::new(&websearch_to_tsquery(query).unwrap());
        let mut doc: Vec<Occurrence> = rq
            .lexemes
            .iter()
            .enumerate()
            .flat_map(|(i, l)| {
                vector.entries.get(l).into_iter().flatten().map(move |&p| Occurrence { position: p, lexeme: i })
            })
            .collect();
        rank_cd(&rq, &mut doc, vector.cnt_length())
    }

    #[test]
    fn a_single_term_scores_a_tenth_per_occurrence_over_log_length() {
        // ts_rank_cd(to_tsvector('english','cat sat'), 'cat', 1) = 0.1 / ln(3)
        assert!((rank("cat sat", "cat") - (0.1f64 / 3f64.ln()) as f32).abs() < 1e-7);
    }

    #[test]
    fn noise_words_inside_a_cover_lower_the_score() {
        assert!(rank("cat dog", "cat dog") > rank("cat big red dog", "cat dog") * 1.5);
    }

    #[test]
    fn a_document_without_the_terms_scores_zero() {
        assert_eq!(rank("cat dog", "fish"), 0.0);
    }
}
