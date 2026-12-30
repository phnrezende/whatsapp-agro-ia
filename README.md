# WhatsApp assistant for farmers

A WhatsApp assistant that answers crop questions from a set of technical documents. Access is a monthly subscription: a payment webhook turns it on and off.

**[Try the live demo](https://whatsapp-agro-ia.vercel.app)** (in Portuguese, no WhatsApp or sign-up needed)

![Web demo: it answers a question about armyworm in corn, then declines to give today's soy price](docs/demo-web.jpg)

> This is a demo project with no real customers. The documents in `base/` are samples written for the demo, not agronomic advice.

## Why

A farmer in the field already has WhatsApp open, but a general chatbot can invent a dose or a product. This assistant searches the documents first and tells the model to use only what it finds. When the documents don't cover the question, it says so and suggests an agronomist.

## How it works

```mermaid
flowchart TD
    W["WhatsApp message<br>check signature, skip duplicates"] --> S{Active subscription?}
    A["Asaas payment event<br>check token, skip duplicates"] -- "saved in SQLite" --> S
    S -- no --> P[Send payment link]
    S -- yes --> R["Search the documents<br>BM25 + optional embeddings"]
    R --> L["LLM answers from the excerpts<br>if the API fails: best excerpt"]
```

[Asaas](https://www.asaas.com) is a Brazilian payment platform. The model can be any API in the OpenAI format. If `DIFY_API_KEY` is set, a [Dify](https://dify.ai) agent handles both the search and the answer.

The web demo adds a chat page on top of the same app. It uses a free model on Groq and allows 20 questions a day per IP.

## Design decisions

- **Fake webhooks are rejected.** WhatsApp requests must carry a valid HMAC-SHA256 signature of the raw body, and Asaas requests must carry the secret token. Both are compared in constant time. If a secret is not configured, nothing gets through.
- **Each event counts once.** Meta and Asaas resend events. Event ids are stored in SQLite, and WhatsApp messages are claimed with a single `INSERT OR IGNORE`, so two copies arriving together get one reply.
- **Failed payment events can be retried.** A payment event is marked as done only after it is processed. If something breaks halfway, the resend from Asaas is processed again.
- **Fast webhook response.** The WhatsApp route returns right away and answers in the background, because Meta resends messages when the server is slow.
- **Late payments don't lose days.** The 31 days start on the due date or on the payment day, whichever is later.
- **Search made for Portuguese.** BM25 is written in plain Python with stemming, so "lagartas" finds "lagarta". Embeddings are optional and help with synonyms. The two rankings are merged with Reciprocal Rank Fusion, which uses positions because the scores are on different scales.
- **It still works without the model.** If the model API fails, the user gets the best matching excerpt. With no word match, the answer is "not found".

## Run it

You need Python 3 and no API keys.

```bash
git clone https://github.com/phnrezende/whatsapp-agro-ia.git
cd whatsapp-agro-ia
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**Web chat**, then open http://localhost:8000:

```bash
uvicorn app.web.main:create_app --factory
```

**WhatsApp version.** With `DEMO=1`, the `/ask` route returns the same answer that would go to WhatsApp:

```bash
DEMO=1 ASAAS_WEBHOOK_TOKEN=test uvicorn app.whatsapp.main:create_app --factory
```

On Windows PowerShell, set the variables first: `$env:DEMO="1"; $env:ASAAS_WEBHOOK_TOKEN="test"`.

In another terminal (bash), go through the whole subscription flow:

```bash
# 1. No subscription: returns the payment link message
curl -X POST localhost:8000/ask -H "content-type: application/json" \
  -d '{"phone": "5511900000000", "question": "quando aplicar calcario?"}'

# 2. Asaas confirms the payment
curl -X POST localhost:8000/webhooks/asaas -H "asaas-access-token: test" -H "content-type: application/json" \
  -d '{"id": "evt_1", "event": "PAYMENT_CONFIRMED", "payment": {"externalReference": "5511900000000"}}'

# 3. Same question as step 1: now it answers from the documents
curl -X POST localhost:8000/ask -H "content-type: application/json" \
  -d '{"phone": "5511900000000", "question": "quando aplicar calcario?"}'
```

## Tests

```bash
pytest
```

26 tests cover signatures and tokens, duplicate events, the payment cycle, search, model failures and the web chat limit. They run offline, with external services replaced by fakes.

## Connect the real services

Copy the names from [`.env.example`](.env.example) into your host's environment variables and leave `DEMO` empty.

- **WhatsApp Cloud API:** point the webhook to `/webhooks/whatsapp`, verify it with `WHATSAPP_VERIFY_TOKEN` and subscribe to `messages`.
- **Asaas:** create each subscription with `externalReference` set to the farmer's phone, with country and area code. Point the webhook to `/webhooks/asaas` with the same token as `ASAAS_WEBHOOK_TOKEN`.
- **Model:** set `OPENAI_API_KEY`. For another provider, such as Groq, also set `OPENAI_BASE_URL` and `OPENAI_MODEL`.
- **Your documents:** put `.md`, `.txt` or `.pdf` files in `base/`.

## Project layout

```
app/core/       search, model calls and SQLite storage, with no web code
app/whatsapp/   WhatsApp and Asaas webhooks
app/web/        browser chat for the demo
base/           sample documents
tests/          pytest suite
```

## Limitations

- "Use only the excerpts" is an instruction to the model, not a guarantee. A real service would need to review its answers.
- Without a model, one shared word is enough to return an excerpt. Asking for today's soy price brings back a text about liming that mentions soy.
- Each message is answered on its own. The assistant does not remember the conversation.
- WhatsApp replies run in the same process, so a crash can lose a reply. A job queue would fix that.
- SQLite fits a single server. More than one would need a shared database.
- It only understands text messages, not audio or photos.

## License

[MIT](LICENSE)
