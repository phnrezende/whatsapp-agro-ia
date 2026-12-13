"""Tratamento de texto: ler os materiais, cortar em pedaços e reduzir as palavras ao que importa na busca."""
import re
import unicodedata

import snowballstemmer

STOPWORDS = set("""a o as os de da do das dos e em no na nos nas um uma uns umas para por com sem que se ao aos
como mais menos ou mas sobre entre ate apos antes depois quando qual quais isso isto esse essa este esta pelo pela
pelos pelas sao ser ter tem foi muito muita pode deve meu minha seu sua nao the and""".split())
GREETING_WORDS = set("oi ola opa salve eae eai e ai bom boa dia tarde noite tudo bem beleza".split())
_STEM = snowballstemmer.stemmer("portuguese")


def plain(text):
    """Tira os acentos: "calcário" vira "calcario"."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def words(text):
    """Minúsculas, sem acento e sem pontuação: "Olá, Bom DIA!" vira ["ola", "bom", "dia"]."""
    return re.findall(r"[a-z0-9]+", plain(text.lower()))


def _counts(word):
    """Palavra vazia de sentido ("para", "quando") não conta; de 2 letras, só com número ("V4", "60")."""
    p = plain(word)
    return p not in STOPWORDS and (len(p) > 2 or (len(word) == 2 and any(c.isdigit() for c in word)))


def tokens(text):
    """As palavras que contam na busca, reduzidas à raiz: "lagartas" e "lagarta" viram "lagart".
    A raiz sai antes de tirar o acento: o stemmer do português conhece "adubação", não "adubacao"."""
    return [plain(_STEM.stemWord(w)) for w in re.findall(r"\w+", text.lower()) if _counts(w)]


def is_greeting(text):
    """Só cumprimento, sem pergunta junto: "oi, tudo bem?" sim; "bom dia, quando aplico calcário?" não."""
    ws = words(text)
    return bool(ws) and all(w in GREETING_WORDS for w in ws)


def read_text(path):
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader  # só carrega a biblioteca de PDF quando existe PDF na base
        return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    return path.read_text(encoding="utf-8")


def chunk(text, size=120):
    """Pedaços de ~size palavras, cortados em parágrafos para não partir uma frase ao meio."""
    out, cur = [], []
    for para in re.split(r"\n\s*\n", text):
        if para.lstrip().startswith(("#", ">")):  # títulos e notas do arquivo não são resposta
            continue
        para_words = para.split()
        if cur and len(cur) + len(para_words) > size:
            out.append(" ".join(cur))
            cur = []
        cur += para_words
    if cur:
        out.append(" ".join(cur))
    return out
