"""Versão web (só para demonstração): o mesmo app do WhatsApp mais um chat no navegador.

Rotas a mais:
- GET /       a página do chat (index.html), com os avisos de demo e de cota grátis
- POST /chat  responde sem assinatura, com limite de perguntas por dia; "fallback": true quando a IA caiu
"""
import logging
import os
from collections import Counter
from datetime import date
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse

from app.core import rag
from app.whatsapp.main import ERROR
from app.whatsapp.main import create_app as create_whatsapp_app

log = logging.getLogger("agro")
PAGE = Path(__file__).with_name("index.html")
MAX_QUESTION = 500


async def read_question(request):
    """A pergunta do corpo JSON, limpa e cortada. Qualquer coisa que não seja texto é erro 400."""
    try:
        data = await request.json()
    except ValueError:  # JSON inválido ou texto fora de UTF-8: erro do cliente, não do servidor
        raise HTTPException(400, "Mensagem inválida.") from None
    question = data.get("question") if isinstance(data, dict) else None
    question = question.strip()[:MAX_QUESTION] if isinstance(question, str) else ""
    if not question:
        raise HTTPException(400, "Escreva uma pergunta.")
    return question


def client_ip(request):
    """Atrás do proxy (Vercel) o IP real é o primeiro do X-Forwarded-For."""
    fallback = request.client.host if request.client else ""
    return request.headers.get("x-forwarded-for", fallback).split(",")[0].strip()


def create_app(base_dir="base", db_path="agro.db", **kwargs):
    app = create_whatsapp_app(base_dir, db_path, **kwargs)
    base = app.state.base
    daily_limit = int(os.environ.get("CHAT_DAILY_LIMIT", "20"))
    # shortcut: contagem em memória, zera ao reiniciar e é por instância; serve para uma demo, não para cobrar
    usage = {"day": None, "by_ip": Counter()}

    def take_one(ip):
        """Gasta uma pergunta do IP hoje e devolve quantas sobram (erro 429 se acabou)."""
        if usage["day"] != date.today():  # dia novo: zera, e a contagem de ontem não fica ocupando memória
            usage["day"], usage["by_ip"] = date.today(), Counter()
        if usage["by_ip"][ip] >= daily_limit:
            raise HTTPException(429, f"Limite de {daily_limit} perguntas por dia nesta demo. Volte amanhã!")
        usage["by_ip"][ip] += 1
        return daily_limit - usage["by_ip"][ip]

    @app.get("/", response_class=HTMLResponse)
    def page():
        return HTMLResponse(PAGE.read_text(encoding="utf-8"))

    @app.post("/chat")
    async def chat(request: Request):
        question = await read_question(request)
        left = take_one(client_ip(request))
        failed = []  # a página mostra o aviso de "acabaram os tokens" quando a IA cai para os trechos
        try:
            text = rag.answer(base, question, "web", on_llm_error=lambda: failed.append(True))
            return {"answer": text, "left": left, "fallback": bool(failed)}
        except Exception:
            log.exception("falha no chat web")
            return {"answer": ERROR, "left": left}

    return app
