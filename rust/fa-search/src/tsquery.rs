//! `websearch_to_tsquery('english', q)` and the app's OR top-up query
//! `replace(plainto_tsquery('english', q)::text, '&', '|')::tsquery`,
//! ported from Postgres 17 `tsquery.c` / `to_tsany.c` / `tsquery_cleanup.c`.

use crate::analyzer::{self, quote_lexeme};

/// A parsed tsquery. Phrase nodes carry Postgres' `<N>` distance.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum TsQuery {
    Term(String),
    Not(Box<TsQuery>),
    And(Box<TsQuery>, Box<TsQuery>),
    Or(Box<TsQuery>, Box<TsQuery>),
    Phrase(Box<TsQuery>, Box<TsQuery>, u16),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Op {
    Not,
    And,
    Or,
    Phrase(u16),
}

impl Op {
    /// `tsearch_op_priority`: NOT 4, PHRASE 3, AND 2, OR 1.
    fn priority(self) -> u8 {
        match self {
            Op::Not => 4,
            Op::Phrase(_) => 3,
            Op::And => 2,
            Op::Or => 1,
        }
    }
}

/// Postfix items, as Postgres builds them before `findoprnd`.
#[derive(Debug, Clone, PartialEq, Eq)]
enum Item {
    Val(String),
    Stop,
    Op(Op),
}

/// Pre-cleanup tree (stop-word placeholders still present).
#[derive(Debug)]
enum Node {
    Val(String),
    Stop,
    Not(Box<Node>),
    Bin(Op, Box<Node>, Box<Node>),
}

/// `pushval_morph`: one operand string through the parser and dictionaries.
/// Lexemes are joined by `joiner` (PHRASE for websearch, AND for plainto),
/// and every stop word between two lexemes becomes a placeholder.
fn push_morph(text: &str, joiner: Op, out: &mut Vec<Item>) {
    let words = analyzer::parse_lexemes(text);
    if words.is_empty() {
        out.push(Item::Stop);
        return;
    }
    let mut pos: u32 = 0;
    let mut cntpos = 0usize;
    let mut i = 0;
    while i < words.len() {
        if pos > 0 && pos + 1 < words[i].position {
            while pos + 1 < words[i].position {
                out.push(Item::Stop);
                if cntpos > 0 {
                    out.push(Item::Op(joiner));
                }
                cntpos += 1;
                pos += 1;
            }
        }
        pos = words[i].position;
        let mut variants = 0;
        while i < words.len() && words[i].position == pos {
            out.push(Item::Val(words[i].text.clone()));
            if variants > 0 {
                out.push(Item::Op(Op::Or));
            }
            variants += 1;
            i += 1;
        }
        if cntpos > 0 {
            out.push(Item::Op(joiner));
        }
        cntpos += 1;
    }
}

fn is_operator_char(c: char) -> bool {
    matches!(c, '!' | '&' | '|' | '(' | ')' | '<')
}

#[derive(Debug, PartialEq)]
enum Token {
    Val(String),
    Op(Op),
}

/// `parse_or_operator`: "or" (any case) not glued to a word, followed later
/// by something other than space.
fn or_at(chars: &[char], i: usize) -> bool {
    if i + 1 >= chars.len() || !chars[i].eq_ignore_ascii_case(&'o') || !chars[i + 1].eq_ignore_ascii_case(&'r') {
        return false;
    }
    let mut j = i + 2;
    if j >= chars.len() {
        return false;
    }
    let c = chars[j];
    if c == '-' || c == '_' || c.is_alphanumeric() {
        return false;
    }
    loop {
        j += 1;
        if j >= chars.len() {
            return false;
        }
        if !chars[j].is_whitespace() {
            return true;
        }
    }
}

/// `gettoken_query_websearch` over the whole query.
fn websearch_tokens(query: &str) -> Vec<Token> {
    // The names mirror Postgres' tsquery.c states (WAITFIRSTOPERAND, WAITOPERAND,
    // WAITOPERATOR) so the port reads side by side with the C source.
    #[allow(clippy::enum_variant_names)]
    #[derive(PartialEq)]
    enum State {
        WaitFirstOperand,
        WaitOperand,
        WaitOperator,
    }
    let chars: Vec<char> = query.chars().collect();
    let mut tokens = Vec::new();
    let mut state = State::WaitFirstOperand;
    let mut i = 0;
    loop {
        let c = chars.get(i).copied();
        match state {
            State::WaitFirstOperand | State::WaitOperand => match c {
                None => {
                    // A dangling operator gets an empty (stop) operand.
                    if state == State::WaitOperand {
                        tokens.push(Token::Val(String::new()));
                    }
                    break;
                }
                Some('-') => {
                    i += 1;
                    state = State::WaitOperand;
                    tokens.push(Token::Op(Op::Not));
                }
                Some('"') => {
                    i += 1;
                    let start = i;
                    while i < chars.len() && chars[i] != '"' {
                        i += 1;
                    }
                    tokens.push(Token::Val(chars[start..i].iter().collect()));
                    if i < chars.len() {
                        i += 1;
                    }
                    state = State::WaitOperator;
                }
                Some(c) if is_operator_char(c) => {
                    i += 1;
                    state = State::WaitOperand;
                }
                Some(c) if !c.is_whitespace() => {
                    // The tsvector word reader: up to space, an operator
                    // character, a double quote or a colon; backslash escapes.
                    let mut word = String::new();
                    while i < chars.len() {
                        let c = chars[i];
                        if c == '\\' && i + 1 < chars.len() {
                            word.push(chars[i + 1]);
                            i += 2;
                            continue;
                        }
                        if c.is_whitespace() || is_operator_char(c) || c == '"' || (c == ':' && !word.is_empty()) {
                            break;
                        }
                        word.push(c);
                        i += 1;
                    }
                    tokens.push(Token::Val(word));
                    state = State::WaitOperator;
                }
                Some(_) => i += 1,
            },
            State::WaitOperator => match c {
                None => break,
                Some('"') => {
                    state = State::WaitOperand;
                    tokens.push(Token::Op(Op::And));
                }
                Some(_) if or_at(&chars, i) => {
                    i += 2;
                    state = State::WaitOperand;
                    tokens.push(Token::Op(Op::Or));
                }
                Some(c) if !c.is_whitespace() => {
                    state = State::WaitOperand;
                    tokens.push(Token::Op(Op::And));
                }
                Some(_) => i += 1,
            },
        }
    }
    tokens
}

/// `makepol` + `cleanOpStack`: infix tokens to postfix items.
fn to_postfix(tokens: Vec<Token>, joiner: Op) -> Vec<Item> {
    let mut out = Vec::new();
    let mut stack: Vec<Op> = Vec::new();
    let clean = |stack: &mut Vec<Op>, out: &mut Vec<Item>, op: Op| {
        while let Some(&top) = stack.last() {
            let stop = if op == Op::Not { op.priority() >= top.priority() } else { op.priority() > top.priority() };
            if stop {
                break;
            }
            stack.pop();
            out.push(Item::Op(top));
        }
    };
    for token in tokens {
        match token {
            Token::Val(text) => push_morph(&text, joiner, &mut out),
            Token::Op(op) => {
                clean(&mut stack, &mut out, op);
                stack.push(op);
            }
        }
    }
    clean(&mut stack, &mut out, Op::Or);
    while let Some(op) = stack.pop() {
        out.push(Item::Op(op));
    }
    out
}

fn to_tree(items: Vec<Item>) -> Option<Node> {
    let mut stack: Vec<Node> = Vec::new();
    for item in items {
        match item {
            Item::Val(v) => stack.push(Node::Val(v)),
            Item::Stop => stack.push(Node::Stop),
            Item::Op(Op::Not) => {
                let child = stack.pop().unwrap_or(Node::Stop);
                stack.push(Node::Not(Box::new(child)));
            }
            Item::Op(op) => {
                let right = stack.pop().unwrap_or(Node::Stop);
                let left = stack.pop().unwrap_or(Node::Stop);
                stack.push(Node::Bin(op, Box::new(left), Box::new(right)));
            }
        }
    }
    stack.pop()
}

/// `clean_stopwords_intree`: drop placeholders, folding the positions they
/// held into the neighbouring phrase distances.
fn clean(node: Node) -> (Option<TsQuery>, u16, u16) {
    match node {
        Node::Val(v) => (Some(TsQuery::Term(v)), 0, 0),
        Node::Stop => (None, 0, 0),
        Node::Not(child) => {
            let (child, ladd, radd) = clean(*child);
            match child {
                Some(c) => (Some(TsQuery::Not(Box::new(c))), ladd, radd),
                None => (None, ladd, radd),
            }
        }
        Node::Bin(op, left, right) => {
            let (left, lladd, lradd) = clean(*left);
            let (right, rladd, rradd) = clean(*right);
            let (isphrase, ndistance) = match op {
                Op::Phrase(d) => (true, d),
                _ => (false, 0),
            };
            match (left, right) {
                (None, None) => {
                    let add = if isphrase { lladd + ndistance + rladd } else { lladd.max(rladd) };
                    (None, add, add)
                }
                (None, Some(r)) => {
                    if isphrase {
                        (Some(r), lladd + ndistance + rladd, rradd)
                    } else {
                        (Some(r), rladd, rradd)
                    }
                }
                (Some(l), None) => {
                    if isphrase {
                        (Some(l), lladd, lradd + ndistance + rradd)
                    } else {
                        (Some(l), lladd, lradd)
                    }
                }
                (Some(l), Some(r)) => {
                    let node = match op {
                        Op::Phrase(d) => TsQuery::Phrase(Box::new(l), Box::new(r), d + lradd + rladd),
                        Op::And => TsQuery::And(Box::new(l), Box::new(r)),
                        Op::Or => TsQuery::Or(Box::new(l), Box::new(r)),
                        Op::Not => unreachable!("NOT is unary"),
                    };
                    if isphrase {
                        (Some(node), lladd, rradd)
                    } else {
                        (Some(node), 0, 0)
                    }
                }
            }
        }
    }
}

/// `websearch_to_tsquery('english', query)`; `None` is the empty tsquery
/// (Postgres: "doesn't contain lexemes", matches nothing).
pub fn websearch_to_tsquery(query: &str) -> Option<TsQuery> {
    let items = to_postfix(websearch_tokens(query), Op::Phrase(1));
    to_tree(items).and_then(|tree| clean(tree).0)
}

/// `plainto_tsquery('english', query)`.
pub fn plainto_tsquery(query: &str) -> Option<TsQuery> {
    let mut items = Vec::new();
    push_morph(query, Op::And, &mut items);
    to_tree(items).and_then(|tree| clean(tree).0)
}

/// The app's OR top-up query: every `plainto_tsquery` lexeme, ORed in order
/// (`replace(plainto_tsquery(...)::text, '&', '|')::tsquery`).
pub fn plainto_or_query(query: &str) -> Option<TsQuery> {
    let mut terms = Vec::new();
    if let Some(tree) = plainto_tsquery(query) {
        collect_terms(&tree, &mut terms);
    }
    let mut iter = terms.into_iter();
    let first = TsQuery::Term(iter.next()?);
    Some(iter.fold(first, |acc, term| TsQuery::Or(Box::new(acc), Box::new(TsQuery::Term(term)))))
}

fn collect_terms(node: &TsQuery, out: &mut Vec<String>) {
    match node {
        TsQuery::Term(t) => out.push(t.clone()),
        TsQuery::Not(c) => collect_terms(c, out),
        TsQuery::And(a, b) | TsQuery::Or(a, b) | TsQuery::Phrase(a, b, _) => {
            collect_terms(a, out);
            collect_terms(b, out);
        }
    }
}

impl TsQuery {
    fn priority(&self) -> i32 {
        match self {
            TsQuery::Term(_) => i32::MAX,
            TsQuery::Not(_) => 4,
            TsQuery::Phrase(..) => 3,
            TsQuery::And(..) => 2,
            TsQuery::Or(..) => 1,
        }
    }

    /// The `tsquery::text` form (Postgres `infix()`), for parity checks.
    pub fn to_pg_text(&self) -> String {
        self.infix(-1, false)
    }

    fn infix(&self, parent: i32, right_phrase: bool) -> String {
        match self {
            TsQuery::Term(t) => quote_lexeme(t),
            TsQuery::Not(child) => {
                let p = self.priority();
                let inner = format!("!{}", child.infix(p, false));
                if p < parent {
                    format!("( {inner} )")
                } else {
                    inner
                }
            }
            TsQuery::And(l, r) | TsQuery::Or(l, r) | TsQuery::Phrase(l, r, _) => {
                let p = self.priority();
                let is_phrase = matches!(self, TsQuery::Phrase(..));
                let right = r.infix(p, is_phrase);
                let left = l.infix(p, false);
                let op = match self {
                    TsQuery::And(..) => " & ".to_string(),
                    TsQuery::Or(..) => " | ".to_string(),
                    TsQuery::Phrase(_, _, 1) => " <-> ".to_string(),
                    TsQuery::Phrase(_, _, d) => format!(" <{d}> "),
                    _ => unreachable!(),
                };
                let body = format!("{left}{op}{right}");
                if p < parent || (is_phrase && right_phrase) {
                    format!("( {body} )")
                } else {
                    body
                }
            }
        }
    }

    /// Distinct lexemes, in first-seen order.
    pub fn lexemes(&self) -> Vec<String> {
        let mut all = Vec::new();
        collect_terms(self, &mut all);
        let mut seen = std::collections::HashSet::new();
        all.into_iter().filter(|t| seen.insert(t.clone())).collect()
    }
}

/// Text form of an optional query (`''` prints as the empty string).
pub fn pg_text(query: &Option<TsQuery>) -> String {
    query.as_ref().map(TsQuery::to_pg_text).unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn web(q: &str) -> String {
        pg_text(&websearch_to_tsquery(q))
    }

    #[test]
    fn quoted_words_become_a_phrase_with_stop_word_gaps() {
        assert_eq!(web("\"cost of revenue\""), "'cost' <2> 'revenu'");
    }

    #[test]
    fn or_binds_looser_than_the_implicit_and() {
        assert_eq!(web("sad cat or fat rat"), "'sad' & 'cat' | 'fat' & 'rat'");
    }

    #[test]
    fn a_leading_minus_negates_the_next_operand() {
        assert_eq!(web("tariffs -china"), "'tariff' & !'china'");
    }

    #[test]
    fn hyphenated_operands_become_phrases_of_the_whole_and_its_parts() {
        assert_eq!(web("year-over-year"), "'year-over-year' <-> 'year' <2> 'year'");
    }

    #[test]
    fn a_query_of_stop_words_is_empty() {
        assert_eq!(websearch_to_tsquery("\"the of\""), None);
        assert_eq!(plainto_or_query("it's"), None);
    }

    #[test]
    fn the_or_top_up_keeps_every_plainto_lexeme_in_order() {
        assert_eq!(
            pg_text(&plainto_or_query("tariffs or -china year-over-year")),
            "'tariff' | 'china' | 'year-over-year' | 'year' | 'year'"
        );
    }
}
