"""Responde a mensagem do produtor só com base nos materiais técnicos, pelo primeiro caminho configurado:

1. Dify (DIFY_API_KEY): o agente que o cliente já tem; a busca e a base ficam no Dify.
2. Modelo no formato da OpenAI (OPENAI_API_KEY): a busca daqui acha os trechos e o modelo escreve só com eles.
   Com OPENAI_BASE_URL=https://api.groq.com/openai/v1 e uma chave do Groq, usa um modelo grátis.
3. Nenhum, ou o modelo fora do ar: devolve o melhor trecho, com a fonte.
"""
import logging
import os

import httpx

from app.core import llm
from app.core.text import is_greeting

log = logging.getLogger("agro")

NOT_FOUND = ("Não encontrei isso nos materiais técnicos que eu tenho. Para não te passar uma informação errada, "
             "procure um agrônomo ou a assistência técnica da sua região.")
GREETING = ("Olá! Sou o assistente agrícola. Pode me perguntar sobre o manejo da sua lavoura, como calagem, "
            "adubação e pragas, que eu respondo com base nos materiais técnicos.")


def answer(base, question, user, on_llm_error=None):
    """on_llm_error é chamado quando o modelo cai e a resposta vira o trecho (a demo web avisa a pessoa)."""
    if os.environ.get("DIFY_API_KEY"):
        return llm.ask_dify(question, user)
    if is_greeting(question):  # no Dify o agente cumprimenta; aqui a busca não teria o que achar
        return GREETING
    if os.environ.get("OPENAI_API_KEY"):
        try:
            # o modelo recebe a pergunta mesmo sem trechos: sabe conversar e recusar fuga de assunto
            return llm.ask_llm(question, base.search(question), base.topics())
        except httpx.HTTPError:  # cota grátis acabou ou modelo fora do ar: os trechos ainda respondem
            log.exception("falha no modelo; respondendo com os trechos")
            if on_llm_error:
                on_llm_error()
    return best_excerpt(base, question)


def best_excerpt(base, question):
    """Sem modelo para julgar, só devolve trecho quando a palavra bate: o "mais parecido" pode não ter nada a ver."""
    found = base.search(question, semantic=False)
    if not found:
        return NOT_FOUND
    name, text = found[0]
    return f"Pelos materiais técnicos ({name}):\n\n{text}"
