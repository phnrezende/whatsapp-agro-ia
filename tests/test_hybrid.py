"""Busca híbrida: BM25 (palavra exata) + embeddings (significado), fundidos por RRF."""
import httpx
import pytest

from app.core import rag, search
from app.core.search import Base

# vetor falso de 3 "sentidos": praga, calcário, adubo. Plural e sinônimo caem no mesmo sentido, como num embedding real
SENSES = (("lagart", "praga"), ("calc", "acidez"), ("adub", "ureia", "nitrog"))


def fake_embed(texts):
    return [[float(sum(t.lower().count(w) for w in sense)) for sense in SENSES] for t in texts]


@pytest.fixture
def hybrid(monkeypatch):
    for var in search.EMBED_VARS:
        monkeypatch.setenv(var, "x")
    monkeypatch.setattr(search, "embed", fake_embed)
    return Base("base")


def test_stemming_handles_plural_without_embeddings():
    assert Base("base").search("como combater lagartas?")[0][0] == "lagarta-do-cartucho.md"  # "lagart"


def test_short_codes_count_and_nao_does_not():
    base = Base("base")
    assert base.search("V4")[0][0] == "adubacao-milho.md"  # estádio do milho: 2 letras, mas tem número
    assert base.search("não") == []  # antes, "não" sozinho devolvia o texto da calagem


def test_word_search_misses_synonym_and_meaning_finds_it(hybrid):
    # o texto fala em ureia e nitrogênio, nunca em "adubo": stemming não resolve sinônimo
    assert hybrid.search("quanto adubo eu ponho?", semantic=False) == []
    assert hybrid.search("quanto adubo eu ponho?")[0][0] == "adubacao-milho.md"


def test_exact_word_still_wins(hybrid):
    assert hybrid.search("quando aplicar calcário antes do plantio")[0][0] == "calagem.md"
    assert hybrid.search("ureia em cobertura V4")[0][0] == "adubacao-milho.md"


def test_fuse_rewards_agreement():
    assert search.fuse([[1, 2, 3], [3, 1]], k=3) == [1, 3, 2]


def test_embedding_outage_falls_back_to_words(hybrid, monkeypatch):
    def boom(texts):
        raise httpx.ConnectError("fora do ar")
    monkeypatch.setattr(search, "embed", boom)
    assert hybrid.search("quando aplicar calcário?")[0][0] == "calagem.md"
    assert hybrid.search("quanto adubo eu ponho?") == []


def test_without_llm_unrelated_question_is_still_not_found(hybrid, monkeypatch):
    monkeypatch.delenv("DIFY_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    # o significado sempre acha "o mais parecido"; sem IA para julgar, isso não pode virar resposta
    assert rag.answer(hybrid, "qual o preço do boi gordo", "5527999990000") == rag.NOT_FOUND
