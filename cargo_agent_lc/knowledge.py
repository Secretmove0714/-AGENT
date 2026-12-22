"""轻量本地 RAG 知识库。

知识文档会被解析、分块并建立 BM25 索引。查询返回带来源的检索片段，
上层知识 Agent 使用这些片段生成可追溯的回答。
"""
from __future__ import annotations

import math
import json
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable


SUPPORTED_SUFFIXES = {".md", ".txt"}
SYNONYMS = {
    "调货": "调拨",
    "移库": "调拨",
    "转运": "调拨",
    "出货": "出库",
    "发货": "出库",
    "进货": "入库",
    "收货": "入库",
    "安全线": "安全库存",
    "审核": "审批",
}


@dataclass(frozen=True)
class KnowledgeChunk:
    chunk_id: str
    title: str
    source: str
    section: str
    text: str
    terms: Counter


@dataclass(frozen=True)
class KnowledgeDocument:
    source: str
    title: str
    version: str
    owner: str
    effective_from: str | None
    expires_at: str | None
    status: str
    chunks: int
    indexed: bool

    def as_dict(self) -> dict:
        return {
            "source": self.source,
            "title": self.title,
            "version": self.version,
            "owner": self.owner,
            "effective_from": self.effective_from,
            "expires_at": self.expires_at,
            "status": self.status,
            "chunks": self.chunks,
            "indexed": self.indexed,
        }


class KnowledgeBase:
    def __init__(self, directory: str | Path, *, chunk_size: int = 520,
                 overlap: int = 80, today: date | None = None,
                 eval_path: str | Path | None = None):
        self.directory = Path(directory)
        self.chunk_size = chunk_size
        self.overlap = overlap
        self._lock = threading.RLock()
        self._chunks: list[KnowledgeChunk] = []
        self._documents = 0
        self._document_metadata: dict[str, KnowledgeDocument] = {}
        self._today = today
        self._eval_path = (
            Path(eval_path) if eval_path else self.directory / "eval_set.json"
        )
        self._last_evaluation: dict | None = None
        self._idf: dict[str, float] = {}
        self._avgdl = 1.0
        self.reload()

    @property
    def document_count(self) -> int:
        with self._lock:
            return self._documents

    @property
    def chunk_count(self) -> int:
        with self._lock:
            return len(self._chunks)

    def status(self) -> dict:
        with self._lock:
            sources = sorted({
                chunk.source for chunk in self._chunks
            })
            metadata = [
                self._document_metadata[source].as_dict()
                for source in sorted(self._document_metadata)
            ]
            return {
                "enabled": bool(self._chunks),
                "directory": str(self.directory),
                "documents": self._documents,
                "indexed_documents": sum(
                    1 for item in self._document_metadata.values() if item.indexed
                ),
                "document_metadata": metadata,
                "chunks": len(self._chunks),
                "sources": sources,
                "retrieval": "local_bm25",
                "evaluation": self._last_evaluation,
            }

    def reload(self) -> dict:
        files = []
        if self.directory.exists():
            files = sorted(
                path for path in self.directory.iterdir()
                if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
            )
        chunks: list[KnowledgeChunk] = []
        metadata: dict[str, KnowledgeDocument] = {}
        today = self._today or date.today()
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            headers, body = self._parse_frontmatter(text)
            status = str(headers.get("status") or "active").strip().lower()
            effective_from = str(headers.get("effective_from") or "").strip() or None
            expires_at = str(headers.get("expires_at") or "").strip() or None
            indexed = self._document_is_active(
                status, effective_from, expires_at, today
            )
            document_chunks = self._chunk_document(path, body) if indexed else []
            chunks.extend(document_chunks)
            first_heading = next(
                (line[2:].strip() for line in body.splitlines()
                 if line.startswith("# ")),
                path.stem,
            )
            metadata[path.name] = KnowledgeDocument(
                source=path.name,
                title=first_heading,
                version=str(headers.get("version") or "1.0"),
                owner=str(headers.get("owner") or "未指定"),
                effective_from=effective_from,
                expires_at=expires_at,
                status=status,
                chunks=len(document_chunks),
                indexed=indexed,
            )

        with self._lock:
            self._chunks = chunks
            self._documents = len(files)
            self._document_metadata = metadata
            self._avgdl = (
                sum(len(chunk.terms) for chunk in chunks) / len(chunks)
                if chunks else 1.0
            )
            self._idf = self._build_idf(chunks)
            self._last_evaluation = None
        return self.status()

    @staticmethod
    def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
        normalized = text.lstrip("\ufeff")
        if not normalized.startswith("---"):
            return {}, normalized
        lines = normalized.splitlines()
        if not lines or lines[0].strip() != "---":
            return {}, normalized
        headers: dict[str, str] = {}
        end_index = None
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                end_index = index
                break
            if ":" not in lines[index]:
                continue
            key, value = lines[index].split(":", 1)
            headers[key.strip()] = value.strip().strip('"').strip("'")
        if end_index is None:
            return {}, normalized
        return headers, "\n".join(lines[end_index + 1:]).lstrip("\n")

    @staticmethod
    def _document_is_active(
        status: str,
        effective_from: str | None,
        expires_at: str | None,
        today: date,
    ) -> bool:
        if status not in {"active", "published"}:
            return False
        try:
            if effective_from and date.fromisoformat(effective_from) > today:
                return False
            if expires_at and date.fromisoformat(expires_at) < today:
                return False
        except ValueError:
            return False
        return True

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        query = (query or "").strip()
        if not query:
            return []
        query_terms = set(self._tokenize(query))
        if not query_terms:
            return []

        with self._lock:
            chunks = list(self._chunks)
            idf = dict(self._idf)
            avgdl = self._avgdl
            metadata = dict(self._document_metadata)

        scored: list[tuple[float, KnowledgeChunk]] = []
        for chunk in chunks:
            score = 0.0
            length = max(1, len(chunk.terms))
            for term in query_terms:
                frequency = chunk.terms.get(term, 0)
                if frequency <= 0:
                    continue
                inverse = idf.get(term, 0.0)
                denominator = frequency + 1.5 * (
                    1 - 0.75 + 0.75 * length / max(avgdl, 1)
                )
                score += inverse * frequency * 2.5 / denominator
            if score:
                title_terms = set(self._tokenize(chunk.title + " " + chunk.section))
                score += 1.8 * len(query_terms & title_terms)
                normalized_query = self._normalize(query)
                if normalized_query and normalized_query in self._normalize(chunk.text):
                    score += 3.0
                coverage = len(query_terms & set(chunk.terms)) / len(query_terms)
                # A single common bigram in a long question is weak evidence.
                if coverage < 0.2 and not (query_terms & title_terms):
                    continue
                score += coverage * 1.5
                scored.append((score, chunk))

        scored.sort(key=lambda item: (-item[0], item[1].chunk_id))
        result = []
        for score, chunk in scored[:max(1, min(int(top_k), 10))]:
            document = metadata.get(chunk.source)
            result.append({
                "chunk_id": chunk.chunk_id,
                "title": chunk.title,
                "section": chunk.section,
                "source": chunk.source,
                "score": round(score, 4),
                "text": chunk.text.strip(),
                "version": document.version if document else "1.0",
                "owner": document.owner if document else "未指定",
                "effective_from": document.effective_from if document else None,
                "expires_at": document.expires_at if document else None,
                "status": document.status if document else "active",
            })
        return result

    def evaluate(
        self,
        eval_path: str | Path | None = None,
        *,
        top_k: int = 3,
    ) -> dict:
        """运行本地评测集，统计 Recall@K、MRR、来源正确率与无答案拒答率。"""
        target = Path(eval_path) if eval_path else self._eval_path
        if not target.is_file():
            return {
                "available": False,
                "path": str(target),
                "metrics": {},
                "cases": [],
            }
        cases = json.loads(target.read_text(encoding="utf-8"))
        results = []
        answerable_count = 0
        recall_sum = 0.0
        reciprocal_rank_sum = 0.0
        source_correct = 0
        no_answer_count = 0
        no_answer_refused = 0
        for case in cases:
            query = str(case.get("query") or "")
            answerable = bool(case.get("answerable", True))
            expected_sources = list(case.get("expected_sources") or [])
            expected_terms = [
                str(term).lower() for term in (case.get("expected_terms") or [])
            ]
            hits = self.search(query, top_k)
            sources = [hit["source"] for hit in hits]
            if answerable:
                answerable_count += 1
                covered = sum(
                    1 for source in set(expected_sources) if source in sources
                )
                recall = (
                    covered / len(set(expected_sources))
                    if expected_sources else (1.0 if hits else 0.0)
                )
                recall_sum += recall
                rank = next(
                    (
                        index for index, hit in enumerate(hits, 1)
                        if hit["source"] in expected_sources
                    ),
                    None,
                )
                reciprocal_rank_sum += 1.0 / rank if rank else 0.0
                top_hit = hits[0] if hits else None
                terms_ok = not expected_terms or (
                    top_hit is not None
                    and any(
                        term in (
                            top_hit["title"] + " " + top_hit["section"] + " " + top_hit["text"]
                        ).lower()
                        for term in expected_terms
                    )
                )
                correct = bool(
                    top_hit
                    and top_hit["source"] in expected_sources
                    and terms_ok
                )
                source_correct += int(correct)
                results.append({
                    "id": case.get("id"),
                    "answerable": True,
                    "recall_at_k": round(recall, 4),
                    "reciprocal_rank": round(1.0 / rank, 4) if rank else 0.0,
                    "source_correct": correct,
                    "returned_sources": sources,
                    "refused": not bool(hits),
                })
            else:
                no_answer_count += 1
                refused = not hits
                no_answer_refused += int(refused)
                results.append({
                    "id": case.get("id"),
                    "answerable": False,
                    "refused": refused,
                    "returned_sources": sources,
                })
        evaluation = {
            "available": True,
            "path": str(target),
            "k": max(1, min(int(top_k), 10)),
            "cases": results,
            "metrics": {
                "recall_at_k": round(
                    recall_sum / answerable_count, 4
                ) if answerable_count else 0.0,
                "mrr": round(
                    reciprocal_rank_sum / answerable_count, 4
                ) if answerable_count else 0.0,
                "source_accuracy": round(
                    source_correct / answerable_count, 4
                ) if answerable_count else 0.0,
                "no_answer_refusal_rate": round(
                    no_answer_refused / no_answer_count, 4
                ) if no_answer_count else 0.0,
                "answerable_cases": answerable_count,
                "no_answer_cases": no_answer_count,
            },
        }
        with self._lock:
            self._last_evaluation = evaluation
        return evaluation

    def retrieval_payload(self, query: str, top_k: int = 3) -> dict:
        hits = self.search(query, top_k)
        sources = []
        for hit in hits:
            if hit["source"] not in sources:
                sources.append(hit["source"])
        if hits:
            answer = (
                "根据知识库检索结果：\n\n"
                + "\n\n".join(
                    f"【{hit['title']} · {hit['section']}】\n{hit['text']}"
                    for hit in hits[:2]
                )
            )
            status = "done"
            message = ""
        else:
            answer = "知识库中没有检索到足够相关的内容。"
            status = "done"
            message = answer
        return {
            "tool": "search_knowledge",
            "intent": "knowledge",
            "status": status,
            "query": query,
            "data": {
                "answer": answer,
                "results": hits,
                "sources": sources,
                "retrieval": "local_bm25",
            },
            "message": message,
        }

    def _chunk_document(self, path: Path, text: str) -> list[KnowledgeChunk]:
        raw_sections = re.split(r"(?m)^(#{1,6})\s+(.+?)\s*$", text)
        sections: list[tuple[str, str]] = []
        document_title = path.stem
        if raw_sections and raw_sections[0].strip():
            sections.append(("概述", raw_sections[0].strip()))
        for index in range(1, len(raw_sections), 3):
            heading = raw_sections[index + 1].strip()
            body = raw_sections[index + 2].strip()
            if index == 1 and not sections:
                document_title = heading
            if body:
                sections.append((heading, body))

        chunks: list[KnowledgeChunk] = []
        for section_name, body in sections:
            paragraphs = [
                paragraph.strip()
                for paragraph in re.split(r"\n\s*\n|(?<=。)\s*\n", body)
                if paragraph.strip()
            ]
            buffer = ""
            for paragraph in paragraphs:
                if len(buffer) + len(paragraph) + 2 <= self.chunk_size:
                    buffer = f"{buffer}\n\n{paragraph}".strip()
                    continue
                if buffer:
                    chunks.append(self._make_chunk(
                        path, document_title, section_name, buffer, len(chunks)
                    ))
                while len(paragraph) > self.chunk_size:
                    cut = max(
                        paragraph.rfind("。", 0, self.chunk_size),
                        paragraph.rfind("\n", 0, self.chunk_size),
                        self.chunk_size,
                    )
                    piece = paragraph[:cut].strip()
                    paragraph = paragraph[cut:].strip()
                    if piece:
                        chunks.append(self._make_chunk(
                            path, document_title, section_name, piece, len(chunks)
                        ))
                buffer = paragraph
            if buffer:
                chunks.append(self._make_chunk(
                    path, document_title, section_name, buffer, len(chunks)
                ))
        return chunks

    def _make_chunk(self, path: Path, title: str, section: str,
                    text: str, index: int) -> KnowledgeChunk:
        return KnowledgeChunk(
            chunk_id=f"{path.stem}:{section}:{index}",
            title=title,
            source=path.name,
            section=section,
            text=text,
            terms=Counter(self._tokenize(f"{title} {section} {text}")),
        )

    @classmethod
    def _build_idf(cls, chunks: Iterable[KnowledgeChunk]) -> dict[str, float]:
        chunks = list(chunks)
        document_frequency: dict[str, int] = defaultdict(int)
        for chunk in chunks:
            document_frequency.update({term: 1 for term in chunk.terms})
        count = max(len(chunks), 1)
        return {
            term: math.log((count + 1) / (frequency + 1)) + 1
            for term, frequency in document_frequency.items()
        }

    @staticmethod
    def _normalize(text: str) -> str:
        normalized = text.lower()
        for source, target in SYNONYMS.items():
            normalized = normalized.replace(source, target)
        return re.sub(r"\s+", "", normalized)

    @classmethod
    def _tokenize(cls, text: str) -> list[str]:
        normalized = re.sub(r"(?<=[a-zA-Z])\s+(?=[a-zA-Z])", "/", text)
        normalized = cls._normalize(normalized)
        tokens: list[str] = []
        for part in re.findall(r"[a-z0-9][a-z0-9_-]*|[\u4e00-\u9fff]+", normalized):
            if re.fullmatch(r"[a-z0-9][a-z0-9_-]*", part):
                if len(part) > 1:
                    tokens.append(part)
                continue
            if len(part) == 1:
                tokens.append(part)
            else:
                tokens.extend(part[index:index + 2]
                              for index in range(len(part) - 1))
        return [token for token in tokens if token.strip()]
