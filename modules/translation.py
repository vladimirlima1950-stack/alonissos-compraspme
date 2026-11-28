import json
import os
from functools import lru_cache
from typing import Any, Dict


DEFAULT_LANG = "pt"
SUPPORTED_LANGS = ("pt", "en")


def normalize_lang(lang: str | None) -> str:
    """Normaliza o código de idioma ('pt' ou 'en'), aplicando fallback para 'pt'."""
    if not lang:
        return DEFAULT_LANG
    cleaned = str(lang).strip().lower()
    if cleaned.startswith("en"):
        return "en"
    if cleaned.startswith("pt"):
        return "pt"
    return DEFAULT_LANG


@lru_cache(maxsize=1)
def _load_translations_dict() -> Dict[str, Dict[str, str]]:
    """Carrega e mantém em cache o arquivo translations.json localizado no mesmo diretório."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    json_path = os.path.join(base_dir, "translations.json")
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)


def get_translations(lang: str | None = DEFAULT_LANG) -> Dict[str, str]:
    """Retorna o dicionário completo de chaves traduzidas para o idioma solicitado."""
    normalized = normalize_lang(lang)
    all_translations = _load_translations_dict()
    return all_translations.get(normalized, all_translations[DEFAULT_LANG])


def t(key: str, lang: str | None = DEFAULT_LANG, **kwargs: Any) -> str:
    """
    Traduz uma chave para o idioma solicitado ('pt' ou 'en').
    Suporta interpolação via .format(**kwargs) e fallback automático para 'pt' ou para a própria chave.
    """
    normalized = normalize_lang(lang)
    all_translations = _load_translations_dict()

    lang_dict = all_translations.get(normalized, {})
    pt_dict = all_translations.get(DEFAULT_LANG, {})

    text = lang_dict.get(key)
    if text is None:
        text = pt_dict.get(key, key)

    if kwargs:
        try:
            return text.format(**kwargs)
        except KeyError:
            return text
    return text