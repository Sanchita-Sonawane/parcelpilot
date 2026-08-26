"""
Loads the two data sources supplied in the candidate pack:
  1. ParcelPilot_Assessment_Data.xlsx -> accounts / orders / tickets (structured data layer)
  2. The six PDFs -> chunked + indexed for retrieval (document layer)

This module owns "loading and reasoning over the supplied data" -- nothing here is
hard-coded to specific IDs; any account/order/ticket in the workbook is handled generically.
"""
import os
import re
from dataclasses import dataclass, field
from typing import Optional

import openpyxl
from pypdf import PdfReader
from rank_bm25 import BM25Okapi

from . import config


# ---------------------------------------------------------------------------
# Structured data (accounts / orders / tickets)
# ---------------------------------------------------------------------------

def _sheet_to_dicts(ws):
    rows = list(ws.iter_rows(values_only=True))
    headers = rows[0]
    out = []
    for r in rows[1:]:
        if all(v is None for v in r):
            continue
        out.append({headers[i]: r[i] for i in range(len(headers))})
    return out


class StructuredStore:
    def __init__(self, xlsx_path: str):
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
        self.accounts = {a["account_id"]: a for a in _sheet_to_dicts(wb["accounts"])}
        self.orders = {o["order_id"]: o for o in _sheet_to_dicts(wb["orders"])}
        self.tickets = {t["ticket_id"]: t for t in _sheet_to_dicts(wb["tickets"])}

    def get_account(self, account_id: str) -> Optional[dict]:
        return self.accounts.get(account_id)

    def orders_for_account(self, account_id: str) -> list:
        return [o for o in self.orders.values() if o["account_id"] == account_id]

    def tickets_for_account(self, account_id: str) -> list:
        return [t for t in self.tickets.values() if t["account_id"] == account_id]

    def all_accounts(self) -> list:
        return list(self.accounts.values())

    def all_orders(self) -> list:
        return list(self.orders.values())

    def all_tickets(self) -> list:
        return list(self.tickets.values())


# ---------------------------------------------------------------------------
# Document layer: extract, chunk, index
# ---------------------------------------------------------------------------

@dataclass
class Chunk:
    chunk_id: str
    source_file: str
    title: str
    doc_type: str
    status: str
    authority_rank: int
    scope: str
    effective_date: str
    text: str
    section: str = ""


def _extract_pdf_text(path: str) -> str:
    reader = PdfReader(path)
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _chunk_text(text: str) -> list:
    """Split on blank lines / numbered section headers into reasonably sized chunks."""
    # normalize
    text = re.sub(r"\r\n", "\n", text)
    # split on lines that look like "1. Something" / "2 Something" as section boundaries,
    # else fall back to paragraph splitting.
    parts = re.split(r"\n(?=\d+\.\s)", text)
    chunks = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        # further split very long parts by double newline / bullet groups
        if len(p) > 900:
            sub = re.split(r"\n{2,}", p)
            buf = ""
            for s in sub:
                if len(buf) + len(s) < 900:
                    buf += ("\n" + s if buf else s)
                else:
                    if buf:
                        chunks.append(buf)
                    buf = s
            if buf:
                chunks.append(buf)
        else:
            chunks.append(p)
    return chunks if chunks else [text.strip()]


def _tokenize(s: str) -> list:
    return re.findall(r"[a-z0-9]+", s.lower())


class DocumentStore:
    def __init__(self, docs_dir: str, metadata: dict):
        self.chunks: list = []
        for fname, meta in metadata.items():
            path = os.path.join(docs_dir, fname)
            if not os.path.exists(path):
                continue
            raw_text = _extract_pdf_text(path)
            pieces = _chunk_text(raw_text)
            for i, piece in enumerate(pieces):
                section_match = re.match(r"^(\d+\.\s*[^\n]{0,60})", piece)
                section = section_match.group(1).strip() if section_match else ""
                self.chunks.append(Chunk(
                    chunk_id=f"{fname}::{i}",
                    source_file=fname,
                    title=meta["title"],
                    doc_type=meta["doc_type"],
                    status=meta["status"],
                    authority_rank=meta["authority_rank"],
                    scope=meta["scope"],
                    effective_date=meta["effective_date"],
                    text=piece,
                    section=section,
                ))
        self._corpus_tokens = [_tokenize(c.text) for c in self.chunks]
        self._bm25 = BM25Okapi(self._corpus_tokens) if self._corpus_tokens else None

    def search(self, query: str, top_k: int = 5, allowed_scopes: Optional[set] = None) -> list:
        """
        allowed_scopes: set of scopes the caller may see, e.g. {"global", "ACCT-001"}.
        If None, all scopes are visible (internal/unscoped use only).
        """
        if not self._bm25:
            return []
        scores = self._bm25.get_scores(_tokenize(query))
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        results = []
        for i in ranked:
            chunk = self.chunks[i]
            if allowed_scopes is not None and chunk.scope not in allowed_scopes:
                continue
            if scores[i] <= 0:
                continue
            results.append((chunk, float(scores[i])))
            if len(results) >= top_k:
                break
        return results


# Singletons, loaded once at process start
structured_store = StructuredStore(config.XLSX_PATH)
document_store = DocumentStore(config.DOCS_DIR, config.DOCUMENT_METADATA)
