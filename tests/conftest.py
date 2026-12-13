import pytest


@pytest.fixture(autouse=True)
def no_real_embeddings(monkeypatch):
    """Os testes nunca chamam a API de embeddings de verdade, mesmo com a chave no ambiente de quem roda."""
    for var in ("EMBED_API_KEY", "EMBED_BASE_URL", "EMBED_MODEL"):
        monkeypatch.delenv(var, raising=False)
