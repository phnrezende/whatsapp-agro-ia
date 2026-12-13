"""Versão de produção: o assistente agrícola no WhatsApp, com assinatura pelo Asaas.

Rotas:
- GET/POST /webhooks/whatsapp  verificação e mensagens da WhatsApp Cloud API (assinatura X-Hub-Signature-256)
- POST /webhooks/asaas          eventos de cobrança do Asaas (header asaas-access-token)
- POST /ask                     só com DEMO=1: a mesma resposta que iria pelo WhatsApp, para testar sem a Meta
"""
import hashlib
import hmac
import logging
import os
from datetime import date, timedelta
from secrets import compare_digest

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from app.core import rag
from app.core.api import post_json
from app.core.search import Base
from app.core.store import Store

log = logging.getLogger("agro")

PAYWALL = ("Olá! Eu sou o assistente agrícola. Para tirar suas dúvidas sobre a lavoura, ative sua assinatura "
           "mensal neste link: {link}\nAssim que o pagamento for confirmado, eu te aviso por aqui.")
WELCOME = "Pagamento confirmado! Sua assinatura está ativa até {until}. Pode mandar sua pergunta."
OVERDUE = "Sua assinatura está com pagamento em atraso, então pausei as respostas. Regularize aqui: {link}"
CANCELLED = "Sua assinatura foi cancelada. Se quiser voltar, é só assinar de novo: {link}"
ONLY_TEXT = "Por enquanto eu só entendo mensagens de texto. Pode escrever sua pergunta?"
ERROR = "Tive um problema para responder agora. Tente de novo em alguns minutos."

PAID = ("PAYMENT_CONFIRMED", "PAYMENT_RECEIVED")
ENDED = ("SUBSCRIPTION_DELETED", "SUBSCRIPTION_INACTIVATED")
PLAN_DAYS = 31


class UTF8JSONResponse(JSONResponse):
    media_type = "application/json; charset=utf-8"  # sem o charset, o PowerShell 5.1 lê os acentos errado


def send_whatsapp(to, text):
    token, number_id = os.environ.get("WHATSAPP_TOKEN"), os.environ.get("WHATSAPP_PHONE_NUMBER_ID")
    if not (token and number_id):
        print(f"\n[WhatsApp não configurado: mensagem que iria para {to}]\n{text}\n", flush=True)
        return
    post_json(f"https://graph.facebook.com/v21.0/{number_id}/messages", token,
              {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}}, timeout=30)


def matches_secret(given, env_var):
    """Compara com o segredo da variável em tempo constante (contra timing attack). Sem segredo, nada passa."""
    expected = os.environ.get(env_var, "")
    return bool(expected) and compare_digest(given, expected)


def is_from_meta(body, signature):
    """A Meta assina o corpo bruto com HMAC-SHA256 e o app secret; recalcula e compara."""
    secret = os.environ.get("WHATSAPP_APP_SECRET", "")
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return bool(secret) and compare_digest(signature, expected)


def incoming_messages(payload):
    """As mensagens dentro do JSON da Meta (entry → changes → value → messages). Avisos de entrega ficam de fora."""
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            yield from change.get("value", {}).get("messages", [])


def create_app(base_dir="base", db_path="agro.db", send=send_whatsapp):
    """send é injetável: os testes passam uma função que só guarda a mensagem."""
    app = FastAPI(title="Assistente agrícola no WhatsApp", default_response_class=UTF8JSONResponse)
    base, store = Base(base_dir), Store(db_path)
    app.state.base = base  # a versão web reaproveita a mesma base

    def link():  # lido na hora de usar: os testes mudam a variável depois de criar o app
        return os.environ.get("PAYMENT_LINK", "(link de pagamento do Asaas)")

    def reply_text(phone, question):
        if not store.has_access(phone):
            return PAYWALL.format(link=link())
        try:
            return rag.answer(base, question, phone)
        except Exception:
            log.exception("falha ao responder %s", phone)
            return ERROR

    def reply(msg):
        phone = msg["from"]
        send(phone, reply_text(phone, msg["text"]["body"]) if msg.get("type") == "text" else ONLY_TEXT)

    def apply_payment_event(kind, obj):
        phone = obj.get("externalReference")  # o telefone vai no externalReference ao criar a assinatura
        if not phone:
            return
        if kind in PAID:
            # pago em atraso conta a partir de hoje, para o produtor não perder dias de acesso
            start = max(date.fromisoformat(obj.get("dueDate", date.today().isoformat())), date.today())
            until = start + timedelta(days=PLAN_DAYS)
            store.set_status(phone, "active", until)
            send(phone, WELCOME.format(until=until.strftime("%d/%m/%Y")))
        elif kind == "PAYMENT_OVERDUE":
            store.set_status(phone, "blocked")
            send(phone, OVERDUE.format(link=link()))
        elif kind in ENDED:
            store.set_status(phone, "cancelled")
            send(phone, CANCELLED.format(link=link()))

    @app.get("/webhooks/whatsapp")
    def verify(request: Request):
        p = request.query_params
        if p.get("hub.mode") == "subscribe" and matches_secret(p.get("hub.verify_token", ""), "WHATSAPP_VERIFY_TOKEN"):
            return PlainTextResponse(p.get("hub.challenge", ""))
        raise HTTPException(403)

    @app.post("/webhooks/whatsapp")
    async def whatsapp(request: Request, tasks: BackgroundTasks):
        if not is_from_meta(await request.body(), request.headers.get("x-hub-signature-256", "")):
            raise HTTPException(401)
        for msg in incoming_messages(await request.json()):
            if store.claim(msg["id"]):  # a Meta reenvia quando demora: cada mensagem é respondida uma vez
                tasks.add_task(reply, msg)
        return {"ok": True}  # responder rápido; a resposta vai em segundo plano

    @app.post("/webhooks/asaas")
    async def asaas(request: Request):
        if not matches_secret(request.headers.get("asaas-access-token", ""), "ASAAS_WEBHOOK_TOKEN"):
            raise HTTPException(401)
        ev = await request.json()
        ev_id = ev.get("id")
        if ev_id and store.seen(ev_id):  # o Asaas reenvia eventos: cada um vale uma vez
            return {"ok": True, "duplicate": True}
        apply_payment_event(ev.get("event", ""), ev.get("payment") or ev.get("subscription") or {})
        if ev_id:
            store.claim(ev_id)  # marca só depois de processar: se der erro no meio, o reenvio do Asaas tenta de novo
        return {"ok": True}

    @app.post("/ask")
    async def ask(request: Request):
        if os.environ.get("DEMO") != "1":
            raise HTTPException(404)
        data = await request.json()
        return {"answer": reply_text(data["phone"], data["question"])}

    return app
