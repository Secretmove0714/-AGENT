"""轻量本地 RAG 知识库。

知识文档会被解析、分块并建立 BM25 索引。查询返回带来源的检索片段，
上层知识 Agent 使用这些片段生成可追溯的回答。
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass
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


class KnowledgeBase:
    def __init__(self, directory: str | Path, *, chunk_size: int = 520,
                 overlap: int = 80):
        self.directory = Path(directory)
        self.chunk_size = chunk_size
        self.overlap = overlap
        self._lock = threading.RLock()
        self._chunks: list[KnowledgeChunk] = []
        self._documents = 0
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
            return {
                "enabled": bool(self._chunks),
                "directory": str(self.directory),
                "documents": self._documents,
                "chunks": len(self._chunks),
                "sources": sources,
                "retrieval": "local_bm25",
            }

    def reload(self) -> dict:
        files = []
        if self.directory.exists():
            files = sorted(
                path for path in self.directory.iterdir()
                if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
            )
        chunks: list[KnowledgeChunk] = []
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            chunks.extend(self._chunk_document(path, text))

        with self._lock:
            self._chunks = chunks
            self._documents = len(files)
            self._avgdl = (
                sum(len(chunk.terms) for chunk in chunks) / len(chunks)
                if chunks else 1.0
            )
            self._idf = self._build_idf(chunks)
        return self.status()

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
                score += coverage * 1.5
                scored.append((score, chunk))

        scored.sort(key=lambda item: (-item[0], item[1].chunk_id))
        result = []
        for score, chunk in scored[:max(1, min(int(top_k), 10))]:
            result.append({
                "chunk_id": chunk.chunk_id,
                "title": chunk.title,
                "section": chunk.section,
                "source": chunk.source,
                "score": round(score, 4),
                "text": chunk.text.strip(),
            })
        return result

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
        normalized = cls._normalize(text)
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
