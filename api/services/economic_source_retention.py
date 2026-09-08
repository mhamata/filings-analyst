"""Retain already-read source inputs without refetching or changing readings."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Literal

from bs4 import BeautifulSoup

from api.economic_release_schemas import EconomicRelease
from api.economic_source_schemas import EconomicSourceView
from api.economic_source_status import EconomicSourcePreservation, required_original_sources
from api.services.economic_source_archive import EconomicSourceArchive


def economic_source_archive() -> EconomicSourceArchive:
    from fa.config import settings
    return EconomicSourceArchive(Path(settings.cache_dir) / "economic-originals-v1.sqlite3")


def _source_view(document, media_type: str) -> EconomicSourceView:
    if media_type == "pdf":
        return EconomicSourceView(kind="pdf_pages", pages=tuple(document.pages))
    text = getattr(document, "content", None)
    if text is None:
        text = document.text
    if media_type == "feed":
        # Preserve the complete decoded feed as literal markup. Its linked page
        # is a different source and has not been fetched by this operation.
        return EconomicSourceView(kind="text", pages=(text,))
    soup = BeautifulSoup(text, "html.parser")
    for node in soup(["script", "style", "template"]):
        node.decompose()
    # This is an inert text rendition, not a reconstructed original layout.
    return EconomicSourceView(kind="text", pages=(soup.get_text("\n", strip=True),))


def _capture_input(archive, release, document, requirement, *, owner, media_type, parser_id):
    original = getattr(document, "source_bytes", None)
    if not isinstance(original, bytes) or not original:
        raise ValueError("This source was read without original file bytes.")
    if (document.retrieved_at != release.retrieved_at or document.source_updated_at != release.source_updated_at
            or getattr(document, "url", release.source_url) != release.source_url):
        raise ValueError("The original input does not match the parsed source provenance.")
    fingerprint = getattr(document, "sha256", None)
    # Some older parsers retain the reader digest in their notes and leave the
    # optional structured field absent. Preserve that absence instead of either
    # manufacturing a field or rejecting their otherwise exact original bytes.
    if fingerprint is not None and (fingerprint != sha256(original).hexdigest()
            or release.source_sha256 is not None and fingerprint != release.source_sha256):
        raise ValueError("The original input fingerprint does not match its parsed source.")
    if media_type != "pdf":
        text = getattr(document, "content", None)
        if text is None:
            text = document.text
        decoded = (original.decode("utf-8-sig", errors="replace"),) if media_type == "feed" else (
            original.decode("utf-8"), original.decode("utf-8-sig"))
        if text not in decoded:
            raise ValueError("The parsed text does not correspond to the retained original bytes.")
    return archive.capture(family=owner.family, release_id=owner.id, role=requirement.role,
        bindings=requirement.bindings, source_url=requirement.source_url, source_bytes=original,
        source_content_type=getattr(document, "source_content_type", None), media_type=media_type,
        retrieved_at=document.retrieved_at, source_updated_at=document.source_updated_at,
        parser_id=parser_id, parsed_source_sha256=release.source_sha256, view=_source_view(document, media_type))


def retain_original_sources(release: EconomicRelease, document, *, media_type: Literal["pdf", "html", "feed"],
                            parser_id: str, comparison_documents: tuple[tuple[EconomicRelease, object], ...] = ()) -> EconomicRelease:
    """Archive failures only change original-file status, never publisher status."""
    requirements = required_original_sources(release)
    inputs = {release.source_url: (release, document)}
    for comparison, source in comparison_documents:
        if comparison.source_url in inputs or comparison.family != release.family:
            raise ValueError("Original comparison inputs require distinct matching-family sources.")
        inputs[comparison.source_url] = comparison, source
    captures, failures = [], []
    archive = None
    for requirement in requirements:
        source = inputs.get(requirement.source_url)
        if source is None or getattr(source[1], "source_bytes", None) is None:
            failures.append("The original file bytes were not captured for every source used by these readings.")
            continue
        try:
            if archive is None:
                archive = economic_source_archive()
            source_release, source_document = source
            # The manifest belongs to the displayed release. A comparison keeps
            # the prior input's URL, clock and parsed fingerprint separately.
            capture = _capture_input(archive, source_release, source_document, requirement,
                                     owner=release, media_type=media_type, parser_id=parser_id)
            captures.append(capture)
        except Exception:
            # Do not turn archive quota, disk, or integrity errors into source
            # outages or discard already verified financial observations.
            failures.append("The local original-source archive could not confirm every file. The verified readings remain available; retry exact archived files when available.")
    status = "retained" if len(captures) == len(requirements) else "partial" if captures else "unavailable"
    preservation = EconomicSourcePreservation(status=status, required=requirements, captures=tuple(captures),
        reason=" ".join(dict.fromkeys(failures)) or None)
    result = release.model_dump()
    result["original_sources"] = preservation.model_dump()
    return EconomicRelease.model_validate(result)
