"""A chamada HTTP que todo serviço externo usa aqui (Meta, OpenAI/Groq, Dify, embeddings)."""
import httpx


def post_json(url, token, payload, timeout=60):
    """POST com JSON e a chave no cabeçalho Bearer. Resposta 4xx/5xx vira httpx.HTTPStatusError."""
    r = httpx.post(url, json=payload, timeout=timeout, headers={"Authorization": "Bearer " + token})
    r.raise_for_status()
    return r.json()
