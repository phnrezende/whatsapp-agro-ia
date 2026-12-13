"""Busca nos materiais técnicos.

- BM25: por palavra (já reduzida à raiz). Acerta termo exato, como "V4" ou "ureia".
- Embeddings (opcional, com as 3 variáveis EMBED_*): por significado. Acerta sinônimo, como "adubo" e "ureia".
As duas listas são juntadas por Reciprocal Rank Fusion. Sem embeddings, ou com a API fora do ar, fica só o BM25.
"""
import logging
import math
import os
from collections import Counter
from pathlib import Path

import httpx

from app.core.api import post_json
from app.core.text import chunk, read_text, tokens

log = logging.getLogger("agro")
EMBED_VARS = ("EMBED_API_KEY", "EMBED_BASE_URL", "EMBED_MODEL")
FILE_TYPES = (".md", ".txt", ".pdf")


def embed(texts):
    """Vetores de significado pela rota /embeddings no formato da OpenAI (qualquer provedor que siga esse formato)."""
    data = post_json(os.environ["EMBED_BASE_URL"].rstrip("/") + "/embeddings", os.environ["EMBED_API_KEY"],
                     {"model": os.environ["EMBED_MODEL"], "input": texts}, timeout=30)
    return [d["embedding"] for d in data["data"]]


def cosine(a, b):
    """Quão parecidos são dois vetores: 1 = mesmo sentido, perto de 0 = nada a ver."""
    return sum(x * y for x, y in zip(a, b, strict=True)) / ((math.hypot(*a) * math.hypot(*b)) or 1)


def fuse(rankings, k, c=60):
    """Reciprocal Rank Fusion: cada lista dá 1/(c + posição) a cada item; quem vai bem nas duas sobe.
    Usa só a posição porque as notas do BM25 e do cosseno estão em escalas diferentes."""
    score = Counter()
    for ranking in rankings:
        for pos, i in enumerate(ranking):
            score[i] += 1 / (c + pos)
    return [i for i, _ in score.most_common(k)]


class Base:
    """Os materiais de uma pasta, cortados em pedaços (nome do arquivo, texto) e prontos para a busca."""

    def __init__(self, folder):
        self.chunks = [(p.name, c) for p in sorted(Path(folder).glob("*"))
                       if p.suffix.lower() in FILE_TYPES for c in chunk(read_text(p))]
        self.tf = [Counter(tokens(text)) for _, text in self.chunks]  # quantas vezes cada palavra, por pedaço
        self.avg = sum(sum(tf.values()) for tf in self.tf) / max(len(self.tf), 1)
        df = Counter(w for tf in self.tf for w in tf)  # em quantos pedaços cada palavra aparece
        n = len(self.tf)
        self.idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}  # palavra rara vale mais
        self.vecs = self._embed_chunks()

    def _embed_chunks(self):
        if not (self.chunks and all(os.environ.get(v) for v in EMBED_VARS)):
            return None
        try:
            return embed([text for _, text in self.chunks])
        except httpx.HTTPError:
            log.exception("embeddings indisponíveis; busca só por palavra")
            return None

    def search(self, query, k=3, semantic=True):
        """Os k pedaços mais relevantes. semantic=False força só a busca por palavra."""
        ranking = self.bm25(query)
        if semantic and self.vecs:
            meaning = self.by_meaning(query)
            if meaning:
                ranking = fuse([ranking, meaning[:k]], k)
        return [self.chunks[i] for i in ranking[:k]]

    def bm25(self, query, k1=1.5, b=0.75):
        """Índices dos pedaços com alguma palavra da pergunta, do mais ao menos relevante.
        k1: repetir a palavra satura (10 vezes não vale 10x). b: pedaço comprido é penalizado."""
        q = tokens(query)
        scored = []
        for i, tf in enumerate(self.tf):
            size = sum(tf.values())
            s = sum(self.idf[w] * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * size / self.avg))
                    for w in q if w in tf)
            if s > 0:
                scored.append((s, i))
        return [i for _, i in sorted(scored, reverse=True)]

    def by_meaning(self, query):
        """Índices de todos os pedaços, do mais ao menos parecido com a pergunta ([] se a API falhar).
        Sempre acha "o mais parecido", mesmo sem relação: quem decide se o trecho serve é a IA."""
        try:
            qv = embed([query])[0]
        except httpx.HTTPError:
            log.exception("embedding da pergunta falhou; busca só por palavra")
            return []
        return sorted(range(len(self.vecs)), key=lambda i: cosine(qv, self.vecs[i]), reverse=True)

    def topics(self):
        """Os assuntos da base, pelo nome dos arquivos: "adubacao-milho.md" vira "adubacao milho"."""
        return ", ".join(sorted({Path(name).stem.replace("-", " ") for name, _ in self.chunks})) or "nenhum"
