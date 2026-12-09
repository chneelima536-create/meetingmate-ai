"""Supported languages, normalization, and script metadata for MeetMind AI."""

SUPPORTED_LANGUAGES: list[dict[str, object]] = [
    {"code": "en", "name": "English", "native_name": "English", "rtl": False, "ui_supported": True},
    {"code": "te", "name": "Telugu", "native_name": "తెలుగు", "rtl": False, "ui_supported": True},
    {"code": "hi", "name": "Hindi", "native_name": "हिन्दी", "rtl": False, "ui_supported": True},
    {"code": "ta", "name": "Tamil", "native_name": "தமிழ்", "rtl": False, "ui_supported": True},
    {"code": "kn", "name": "Kannada", "native_name": "ಕನ್ನಡ", "rtl": False, "ui_supported": False},
    {"code": "ml", "name": "Malayalam", "native_name": "മലയാളം", "rtl": False, "ui_supported": False},
    {"code": "bn", "name": "Bengali", "native_name": "বাংলা", "rtl": False, "ui_supported": False},
    {"code": "mr", "name": "Marathi", "native_name": "मराठी", "rtl": False, "ui_supported": False},
    {"code": "ur", "name": "Urdu", "native_name": "اردو", "rtl": True, "ui_supported": False},
    {"code": "es", "name": "Spanish", "native_name": "Español", "rtl": False, "ui_supported": False},
    {"code": "fr", "name": "French", "native_name": "Français", "rtl": False, "ui_supported": False},
    {"code": "de", "name": "German", "native_name": "Deutsch", "rtl": False, "ui_supported": False},
    {"code": "ja", "name": "Japanese", "native_name": "日本語", "rtl": False, "ui_supported": False},
    {"code": "zh", "name": "Chinese", "native_name": "中文", "rtl": False, "ui_supported": False},
    {"code": "ar", "name": "Arabic", "native_name": "العربية", "rtl": True, "ui_supported": False},
]

SUPPORTED_LANGUAGE_CODES: set[str] = {str(lang["code"]) for lang in SUPPORTED_LANGUAGES}

LANGUAGE_NAME_MAP: dict[str, str] = {
    str(lang["code"]): str(lang["name"]) for lang in SUPPORTED_LANGUAGES
}

LANGUAGE_ALIAS_MAP: dict[str, str] = {
    **{str(lang["code"]).lower(): str(lang["code"]) for lang in SUPPORTED_LANGUAGES},
    **{str(lang["name"]).lower(): str(lang["code"]) for lang in SUPPORTED_LANGUAGES},
    "mandarin": "zh",
    "zh-cn": "zh",
    "zh-tw": "zh",
    "zh-hans": "zh",
    "zh-hant": "zh",
    "bangla": "bn",
}


def normalize_language_code(value: str | None) -> str | None:
    """Normalize ISO codes or full Whisper language names (e.g. 'Telugu' -> 'te')."""
    if value is None:
        return None
    cleaned = value.strip().lower()
    if not cleaned:
        return None
    if cleaned in LANGUAGE_ALIAS_MAP:
        return LANGUAGE_ALIAS_MAP[cleaned]
    if "-" in cleaned:
        prefix = cleaned.split("-", 1)[0]
        if prefix in SUPPORTED_LANGUAGE_CODES:
            return prefix
    if "_" in cleaned:
        prefix = cleaned.split("_", 1)[0]
        if prefix in SUPPORTED_LANGUAGE_CODES:
            return prefix
    return cleaned


def validate_supported_language(value: str | None, allow_auto: bool = False) -> str | None:
    """Validate and normalize a language string, raising a helpful ValueError if unsupported."""
    if value is None:
        return None
    cleaned = value.strip().lower()
    if not cleaned:
        return None
    if allow_auto and cleaned == "auto":
        return "auto"
    normalized = normalize_language_code(cleaned)
    if normalized not in SUPPORTED_LANGUAGE_CODES:
        supported_list = ", ".join(f"{l['code']} ({l['name']})" for l in SUPPORTED_LANGUAGES)
        raise ValueError(
            f"Unsupported language '{value}'. Supported languages: {supported_list}."
        )
    return normalized
