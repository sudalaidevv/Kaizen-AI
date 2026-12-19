"""Small language hints used to keep KAIZEN replies concise and in the user's language."""

import re


TANGLISH_MARKERS = {
    "enna", "ennaku", "enaku", "peru", "peyar", "epdi", "epadi", "eppadi", "ipo", "ippa",
    "iruka", "iruku", "irukkum", "irukku", "illa", "illai", "pannu",
    "pannunga", "pannanum", "venum", "vendum", "kudu", "kudunga", "thaa",
    "solru", "sollu", "sollunga", "panra", "pandra", "panren", "pannura",
    "pesura", "padikira", "padikkira", "seira", "seyyura", "athu", "adhu", "ithu", "idhu", "inga",
    "anga", "na", "naan", "nee", "neenga", "ungal", "ungaluku", "enoda",
    "unoda", "puriyala", "theriyuma", "therila", "pesu", "pesuna", "pesunga",
    "pathi", "ku", "kku", "oda", "la", "le", "um", "ah", "ya", "please",
}


TAMIL_SCRIPT = r"[\u0B80-\u0BFF]"


def response_language_hint(text: str) -> str:
    """Return a strict response-language instruction for the current message."""
    if re.search(TAMIL_SCRIPT, text):
        return (
            "The user wrote in Tamil script. Reply directly in clear Tamil script with no unnecessary chatter. "
            "Keep technical names or code in English when needed."
        )

    words = set(re.findall(r"[a-zA-Z]+", text.lower()))
    tanglish_matches = words & TANGLISH_MARKERS
    tanglish_phrases = ("en peru", "en peyar", "enaku", "ennaku", "naan ", "neenga ")
    if len(tanglish_matches) >= 2 or (len(words) == 1 and tanglish_matches) or any(phrase in text.lower() for phrase in tanglish_phrases):
        return (
            "The user wrote in Tanglish (Tamil in English letters). Understand the Tamil meaning accurately "
            "(for example: 'na enna' = 'what is', 'eppadi' = 'how', 'en' = 'my', 'enna' = 'what') and reply "
            "with the exact, direct answer in very simple, clear English unless they explicitly ask for Tamil."
        )

    return "Reply in clear, direct English. Give only the exact answer without filler or small talk."


def contains_memory_intent(text: str) -> bool:
    """Return True when the user is explicitly sharing a lasting personal fact."""
    normalized = text.lower().strip()
    markers = (
        "remember that", "my name is", "call me ", "i am learning", "i'm learning",
        "i work as", "i live in", "my goal is", "i prefer", "my favorite",
        "my project is", "i am building", "i'm building", "always answer",
        "always reply", "en peru", "en peyar", "enaku pudikkum",
        "enakku pidikkum", "naan padikkiren", "naan velai seiren",
        "en goal", "nyabagam vachuko", "nyabagam vechuko", "ஞாபகம் வைத்துக்கோ",
        "என் பெயர்", "எனக்கு பிடிக்கும்", "நான் படிக்கிறேன்", "நான் வேலை செய்கிறேன்",
    )
    return any(marker in normalized for marker in markers)


TANGLISH_NORMALIZATIONS = {
    "epidi": "eppadi", "epdi": "eppadi", "epady": "eppadi",
    "aguthu": "aaguthu", "aaguthu": "aaguthu", "iruku": "irukku",
    "irukku": "irukku", "puriyutha": "puriyutha", "puriutha": "puriyutha",
    "ena": "enna", "ennanu": "enna nu", "wrk": "work",
    "wok": "work", "explainu": "explain",
}

TANGLISH_TO_ENGLISH_WORDS = {
    "na": "is",
    "enna": "what is",
    "eppadi": "how",
    "epdi": "how",
    "yaru": "who",
    "yaaru": "who",
    "yen": "why",
    "la": "in",
    "le": "in",
    "ku": "for",
    "kku": "for",
    "sollu": "explain",
    "sollunga": "explain",
    "pannu": "do",
    "pannunga": "do",
    "pathi": "about",
    "irukku": "is there",
    "illa": "not",
    "venum": "want",
    "enaku": "to me",
    "ennaku": "to me",
    "oru": "a",
}


def normalize_user_question(text: str) -> str:
    """Normalize common Tanglish spellings and provide clear English meaning for small models."""
    normalized = re.sub(
        r"\b[a-zA-Z]+\b",
        lambda match: TANGLISH_NORMALIZATIONS.get(match.group(0).lower(), match.group(0)),
        text,
    )
    words = set(re.findall(r"[a-zA-Z]+", normalized.lower()))
    if len(words & TANGLISH_MARKERS) >= 2 or re.search(r"\b(?:na\s+enna|la\s+\w+)\b", normalized.lower()):
        translated = re.sub(
            r"\b[a-zA-Z]+\b",
            lambda match: TANGLISH_TO_ENGLISH_WORDS.get(match.group(0).lower(), match.group(0)),
            normalized,
        )
        return translated
    return normalized
