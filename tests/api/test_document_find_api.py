"""Whole-Item Find keeps the reader's source identities and page boundaries."""
import hashlib
import json

import pytest

from api.services import documents
from test_documents_api import live_source, workspace_client  # noqa: F401


def find(client, source, **params):
    return client.get(f"/api/documents/AAPL/{source.filing['accession']}/find", params={
        "document_id": 77, "item": "1A", "q": "needle", **params})


def cached_paragraphs(source, count=240):
    paragraphs = [f"Paragraph {index}. " + ("Needle needle." if index in (5, 205) else "Ordinary source wording.") for index in range(count)]
    html = ("<html><body><h2>Item 1A. Risk Factors</h2>" + "".join(f"<p>{text}</p>" for text in paragraphs) + "</body></html>").encode()
    source.cache.write_bytes(html)
    source.document["content_sha256"] = hashlib.sha256(html).hexdigest()
    source.metadata.write_text(json.dumps({"url": source.document["url"], "status": 200, "sha256": source.document["content_sha256"]}))


def test_finds_a_block_beyond_the_first_page_at_its_original_reader_anchor(workspace_client, live_source):
    cached_paragraphs(live_source)
    result = find(workspace_client, live_source, match=1).json()
    match = result["match"]
    page = workspace_client.get(f"/api/documents/AAPL/{live_source.filing['accession']}", params={
        "document_id": 77, "item": "1A", "offset": match["page_offset"], "limit": 100}).json()
    assert (match["page_offset"], page["blocks"][match["block_offset"] - page["offset"]]["id"], result["coverage"]["kind"]) == (200, match["block_id"], "full_source")


def test_counts_matching_blocks_instead_of_each_occurrence(workspace_client, live_source):
    cached_paragraphs(live_source)
    result = find(workspace_client, live_source).json()
    assert (result["total_matches"], result["searched_blocks"], result["total_blocks"], len(result["match"]["excerpt"]) < 500) == (2, 241, 241, True)


def test_returns_only_one_destination_without_sending_the_complete_item(workspace_client, live_source):
    cached_paragraphs(live_source)
    result = find(workspace_client, live_source, match=1).json()
    assert (result["match"]["index"], "blocks" in result, "matches" in result, len(json.dumps(result)) < 3000) == (1, False, False, True)


def test_partial_indexed_search_includes_later_passages_and_discloses_missing_source(workspace_client, live_source):
    live_source.cache.unlink()
    live_source.chunks[:] = [dict(id=1000 + index, ordinal=index, section_label="1A", section_title="Risk Factors",
        content=f"Block {index}: " + ("needle" if index == 220 else "ordinary wording")) for index in range(230)]
    result = find(workspace_client, live_source).json()
    page = documents.document_view("AAPL", live_source.filing["accession"], document_id=77, item="1A", offset=200)
    assert (result["coverage"]["kind"], result["availability"], result["total_matches"], result["match"]["block_id"]) == ("indexed_passages", "degraded", 1, page.blocks[20].id)


def test_find_keeps_partial_inventory_cap_visible(workspace_client, live_source, monkeypatch):
    live_source.cache.unlink()
    live_source.chunks[:] = [dict(id=index + 1, ordinal=index, section_label="1A", section_title="Risk Factors", content="needle") for index in range(5)]
    monkeypatch.setattr(documents, "MAX_INDEXED_CHUNKS", 3)
    result = find(workspace_client, live_source).json()
    assert (result["total_matches"], "capped" in result["message"], result["coverage"]["source_verified"]) == (3, True, False)


@pytest.mark.parametrize("params", [{"item": "7"}, {"document_id": 99}])
def test_rejects_a_different_document_or_item_without_falling_back(workspace_client, live_source, params):
    assert find(workspace_client, live_source, **params).status_code == 404


def test_rejects_another_company_without_substituting_its_latest_filing(workspace_client, live_source):
    assert workspace_client.get(f"/api/documents/MSFT/{live_source.filing['accession']}/find", params={"document_id": 77, "item": "1A", "q": "needle"}).status_code == 404


@pytest.mark.parametrize("params", [{"q": "x" * 301}, {"match": -1}, {"match": 100101}, {"document_id": 0}, {"item": "1A%"}, {"q": ""}])
def test_rejects_unbounded_find_arguments(workspace_client, live_source, params):
    assert find(workspace_client, live_source, **params).status_code == 422


def test_matches_literal_punctuation_instead_of_interpreting_regular_expressions(workspace_client, live_source):
    live_source.cache.unlink()
    live_source.chunks[0]["content"] = "Growth [A+B] reached 5%."
    assert find(workspace_client, live_source, q="[a+b]").json()["total_matches"] == 1


def test_an_out_of_range_match_does_not_wrap_to_a_different_destination(workspace_client, live_source):
    cached_paragraphs(live_source)
    result = find(workspace_client, live_source, match=5).json()
    assert (result["total_matches"], result["requested_match"], result["match"]) == (2, 5, None)


def test_searches_table_text_with_original_table_identity(workspace_client, live_source):
    result = find(workspace_client, live_source, q="Revenue").json()
    page = documents.document_view("AAPL", live_source.filing["accession"], item="1A")
    assert next(block for block in page.blocks if block.id == result["match"]["block_id"]).kind == "table"


def test_demo_search_has_exact_synthetic_identity_and_no_sec_url(workspace_client):
    page = workspace_client.get("/api/documents/AAPL/demo-AAPL-10-K-2024", params={"item": "1A"}).json()
    result = workspace_client.get("/api/documents/AAPL/demo-AAPL-10-K-2024/find", params={"item": "1A", "document_id": page["filing"]["document_id"], "q": "tariffs"}).json()
    assert (result["filing"]["accession"], result["is_synthetic"], result["filing"]["source_url"], result["coverage"]["kind"]) == ("demo-AAPL-10-K-2024", True, None, "synthetic")


def test_search_reports_the_existing_reader_offset_bound_instead_of_hiding_truncation(workspace_client, monkeypatch):
    material = documents._document_material("AAPL", "demo-AAPL-10-K-2024", item="1A")
    block = material["blocks"][0].model_copy(update={"text": "needle"})
    material["blocks"] = [block] * 100101
    monkeypatch.setattr(documents, "_document_material", lambda *args, **kwargs: material)
    result = documents.document_find("AAPL", "demo-AAPL-10-K-2024", document_id=material["filing"].document_id, item="1A", query="needle", match_index=100099)
    assert (result.search_truncated, result.searched_blocks, result.total_blocks, result.match.page_offset, result.availability.value) == (True, 100100, 100101, 100000, "degraded")
