import importlib
import logging
from core.config import settings

logger = logging.getLogger(__name__)

ALLOWED_LOCALES = {"ru", "en"}

_NAMESPACE_TO_BUNDLE = {
    "ansible": "infra",
    "nodes": "infra",
    "proxmox": "infra",
    "resources": "infra",
    "auth": "security",
    "ban_center": "security",
    "threats": "security",
    "traffic": "security",
    "history": "ui",
    "keyboards": "ui",
    "proxy": "network",
    "router": "network",
    "whitelist": "network",
    "logs": "logs",
    "spectre": "spectre",
}

# Pre-registered static module dictionary to prevent dynamic import code injection
_STATIC_LOCALE_MODULES = {}


def _get_locale_dict(lang: str, namespace: str) -> dict:
    key = (lang, namespace)
    if key in _STATIC_LOCALE_MODULES:
        return _STATIC_LOCALE_MODULES[key]

    trans = {}
    bundle = _NAMESPACE_TO_BUNDLE.get(namespace)
    if lang in ALLOWED_LOCALES and bundle:
        try:
            mod = importlib.import_module(f"core.messages.locales.{lang}.{bundle}")
            if hasattr(mod, "translations"):
                trans = mod.translations.get(namespace, {})
            else:
                trans = getattr(mod, "translation", {})
        except Exception as e:
            logger.debug(f"Could not load locale {lang}.{namespace}: {e}")

    _STATIC_LOCALE_MODULES[key] = trans
    return trans

class Translator:
    def __init__(self, lang: str = None):
        self._fixed_lang = self._normalize_lang(lang) if lang is not None else None
        self._explicit_lang = None
        self._cache = _STATIC_LOCALE_MODULES

    @staticmethod
    def _normalize_lang(lang: str) -> str:
        clean_lang = (lang or "ru").lower().strip()
        return clean_lang if clean_lang in ALLOWED_LOCALES else "ru"

    def get_lang(self) -> str:
        if self._fixed_lang is not None:
            return self._fixed_lang
        if self._explicit_lang is not None:
            return self._explicit_lang
        return self._normalize_lang(getattr(settings, "bot_language", "ru"))

    def set_lang(self, lang: str) -> str:
        normalized = self._normalize_lang(lang)
        if self._fixed_lang is not None:
            self._fixed_lang = normalized
            return normalized
        settings_lang = self._normalize_lang(getattr(settings, "bot_language", "ru"))
        self._explicit_lang = None if normalized == settings_lang else normalized
        return self.get_lang()

    def clear_cache(self) -> None:
        self._cache.clear()

    def get(self, namespace: str, key: str, default: str = None, **kwargs) -> str:
        if not namespace or not namespace.isidentifier():
            return default if default is not None else f"{namespace}:{key}"

        active_lang = self.get_lang()
        trans_dict = _get_locale_dict(active_lang, namespace)
        val = trans_dict.get(key)
        if val is None and active_lang != "en":
            val = _get_locale_dict("en", namespace).get(key)

        if val is None:
            return default if default is not None else f"{namespace}:{key}"

        if kwargs:
            try:
                # Format string with keyword arguments
                return val.format(**kwargs)
            except Exception as e:
                logger.warning(f"Error formatting string for {namespace}:{key}: {e}")
                return val
        return val

# Instantiate global translator dynamically linked to settings.bot_language
translator = Translator()

def set_current_locale(lang: str):
    translator.set_lang(lang)

def get_current_locale() -> str:
    return translator.get_lang()

def _(namespace: str, key: str, default: str = None, **kwargs) -> str:
    return translator.get(namespace, key, default, **kwargs)


def get_all_locale_values(namespace: str, key: str) -> set[str]:
    """Returns all localized variants of (namespace, key) across all supported locales."""
    values: set[str] = set()
    for lang in ALLOWED_LOCALES:
        val = _get_locale_dict(lang, namespace).get(key)
        if isinstance(val, str) and val:
            values.add(val)
    return values
