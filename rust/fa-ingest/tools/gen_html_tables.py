#!/usr/bin/env python3
"""Generate rust/fa-ingest/src/html_tables.rs from the running lxml / libxml2.

`fa.parse.html_to_text` parses with BeautifulSoup(html, "lxml"): libxml2's
HTML parser drives lxml's parser-target events, and BeautifulSoup builds its
tree from those events. libxml2 2.14 tokenizes per HTML5 (html5ever does the
same) but still builds the tree with its legacy rules: a start tag closes the
current element when a fixed (new, old) pair says so, an end tag closes the
elements above its match unless one of them has a higher end priority, some
elements are void, and some switch the tokenizer to raw text.

Rather than transcribe those rules from memory, this script measures them on
the interpreter's own libxml2 by parsing small probes through a recording
target, asserts that the end-tag behaviour is explained by a priority table,
and prints the Rust tables. Run with the golden interpreter (CPython 3.14.6,
lxml 6.1.2, libxml2 2.14.6):

    .venv/bin/python rust/fa-ingest/tools/gen_html_tables.py > rust/fa-ingest/src/html_tables.rs
"""
import sys

from lxml import etree

# Every element libxml2 2.14 knows (its HTML 4 table) plus HTML5 and unknown
# names, so a name that is absent from a generated table is measured to have
# no rule, not merely untested.
HTML4 = ("a abbr acronym address applet area b base basefont bdo big blockquote body br button caption center "
         "cite code col colgroup dd del dfn dir div dl dt em embed fieldset font form frame frameset h1 h2 h3 h4 "
         "h5 h6 head hr html i iframe img input ins isindex kbd label legend li link map menu meta noframes "
         "noscript object ol optgroup option p param pre q s samp script select small span strike strong style "
         "sub sup table tbody td textarea tfoot th thead title tr tt u ul var").split()
OTHER = ("article aside audio bdi canvas data datalist details dialog figcaption figure footer header hgroup keygen "
         "main mark menuitem meter nav output picture progress rb rp rt rtc ruby search section slot source summary "
         "template time track video wbr image listing nobr noembed plaintext xmp marquee math svg foo ix:header "
         "ix:nonnumeric").split()
NAMES = HTML4 + [name for name in OTHER if name not in HTML4]
SPECIAL = {"html", "head", "body"}


class Recorder:
    def __init__(self):
        self.events = []

    def start(self, tag, attrib, nsmap=None):
        self.events.append(("S", tag))

    def end(self, tag):
        self.events.append(("E", tag))

    def data(self, text):
        if self.events and self.events[-1][0] == "D":
            self.events[-1] = ("D", self.events[-1][1] + text)
        else:
            self.events.append(("D", text))

    def comment(self, text):
        self.events.append(("C", text))

    def doctype(self, *args):
        self.events.append(("T",))

    def close(self):
        return self.events


def events(html):
    parser = etree.HTMLParser(target=Recorder(), recover=True)
    parser.feed(html)
    return parser.close()


def first(evs, kind, name, after=-1):
    return next(i for i, event in enumerate(evs) if i > after and event[0] == kind and event[1] == name)


def closed_between(evs, name, lo, hi):
    return ("E", name) in evs[lo:hi]


def measure():
    void, raw = [], {}
    for name in NAMES:
        if name in SPECIAL:
            continue
        evs = events(f"<div><{name}>a<b>c</b>&amp;</{name}></div>")
        at = first(evs, "S", name)
        if evs[at + 1] == ("E", name):
            void.append(name)
            continue
        if evs[at + 1][0] == "D" and "<b>" in evs[at + 1][1]:
            kind = "Rawtext" if "&amp;" in evs[at + 1][1] else "Rcdata"
            if kind == "Rawtext":
                # PLAINTEXT never ends: its own end tag is text too.
                evs = events(f"<div><{name}>x</{name}>tail</div>")
                text = evs[first(evs, "S", name) + 1]
                if text[0] == "D" and text[1].endswith("tail</div>"):
                    raw[name] = "Plaintext"
                    continue
                # Script data keeps an escaped "<!--<x>...</x>" run open across its first end tag.
                evs = events(f"<div><{name}><!--<{name}>x</{name}>y</{name}>z</div>")
                text = evs[first(evs, "S", name) + 1]
                if text[0] == "D" and text[1].endswith("y"):
                    kind = "ScriptData"
            raw[name] = kind
    for name in raw:  # a self-closed raw element neither holds text nor switches the tokenizer
        evs = events(f"<div><{name}/>a<b>c</b></div>")
        assert evs[first(evs, "S", name) + 1] == ("E", name) and ("S", "b") in evs, name
    plain = [name for name in NAMES if name not in SPECIAL and name not in void and name not in raw]

    closes = {}
    for new in [name for name in NAMES if name not in SPECIAL] + ["head", "body"]:
        olds = []
        for old in plain:
            prefix = "<html><head>" if new == "body" else "<div>"
            evs = events(f"{prefix}<{old}>a<{new}>b")
            lo = first(evs, "S", old)
            hi = next(i for i, event in enumerate(evs) if event[0] == "D" and "b" in event[1])
            if closed_between(evs, old, lo, hi):
                olds.append(old)
        if new not in SPECIAL:  # does the new tag close an open <head>?
            evs = events(f"<html><head><{new}>")
            if closed_between(evs, "head", 0, first(evs, "S", new)):
                olds.append("head")
        if new == "body":
            evs = events("<html><head><body>")
            assert closed_between(evs, "head", 0, first(evs, "S", "body"))
            olds.append("head")
        evs = events(f"<html><body><div><{new}>")  # nothing closes <body> or <html>
        assert ("E", "body") not in evs[:-2] and ("E", "html") not in evs[:-1], new
        if olds:
            closes[new] = sorted(set(olds))

    # End tags: </A> with B open inside A is ignored when B's priority is higher.
    priority = {"div": 150, "td": 160, "th": 160, "tr": 170, "thead": 180, "tbody": 180, "tfoot": 180,
                "table": 190, "head": 200, "body": 200, "html": 220}
    checked = 0
    for a in plain:
        for b in plain:
            if a in closes.get(b, ()):
                continue
            evs = events(f"<div><{a}><{b}>x</{a}><!--m-->y</div>")
            marker = evs.index(("C", "m"))
            closed = ("E", b) in evs[:marker]
            assert closed == (priority.get(b, 100) <= priority.get(a, 100)), (a, b, closed)
            checked += 1
    return void, raw, closes, priority, checked


def main():
    void, raw, closes, priority, checked = measure()
    out = sys.stdout
    out.write("// @generated by tools/gen_html_tables.py from lxml %s / libxml2 %s. Do not edit.\n"
              % (".".join(map(str, etree.LXML_VERSION[:3])), ".".join(map(str, etree.LIBXML_VERSION))))
    out.write(f"// {len(NAMES)} element names probed; {checked} end-tag pairs checked against the priority table.\n\n")
    out.write("use super::Raw;\n\n")
    out.write("/// Elements libxml2 closes as soon as they open.\n")
    out.write("pub(crate) fn is_void(name: &str) -> bool {\n    matches!(name, %s)\n}\n\n"
              % " | ".join(f'"{name}"' for name in void))
    out.write("/// Elements whose content libxml2 tokenizes as raw text (unless the tag is self-closed).\n")
    out.write("pub(crate) fn raw_kind(name: &str) -> Option<Raw> {\n    match name {\n")
    for kind in ("ScriptData", "Rawtext", "Rcdata", "Plaintext"):
        names = [name for name, value in raw.items() if value == kind]
        if names:
            out.write("        %s => Some(Raw::%s),\n" % (" | ".join(f'"{name}"' for name in names), kind))
    out.write("        _ => None,\n    }\n}\n\n")
    out.write("/// Does a start tag `new` close the current element `old` (libxml2's start-close pairs)?\n")
    out.write("pub(crate) fn closes(new: &str, old: &str) -> bool {\n    match new {\n")
    for new, olds in closes.items():
        out.write("        \"%s\" => matches!(old, %s),\n" % (new, " | ".join(f'"{old}"' for old in olds)))
    out.write("        _ => false,\n    }\n}\n\n")
    out.write("/// End-tag priority: an end tag never closes an element of higher priority.\n")
    out.write("pub(crate) fn end_priority(name: &str) -> u8 {\n    match name {\n")
    for value in sorted(set(priority.values())):
        names = [name for name, prio in priority.items() if prio == value]
        out.write("        %s => %d,\n" % (" | ".join(f'"{name}"' for name in names), value))
    out.write("        _ => 100,\n    }\n}\n")


if __name__ == "__main__":
    main()
