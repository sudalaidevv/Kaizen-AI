"""Task detection and agentic routing for KAIZEN messages."""

import re
import time

from app.services.agent_service import (
    detect_agentic_action,
    enrich_search_results,
    plan_agent_context,
)
from app.services.search_service import should_search_web
from app.services.chat_service import (
    ask_kaizen,
    cache_chat_answer,
    stream_kaizen,
    synthesize_search_answer,
)
from app.services.memory_service import get_memories
from app.tools.utility_tools import calculator_tool, datetime_tool, system_info


COMMON_TYPOS = {
    "tiem": "time", "tme": "time", "whatt": "what", "wht": "what",
    "todays": "today's", "daet": "date", "dat": "date",
    "calcluate": "calculate", "calculte": "calculate", "claculate": "calculate",
    "serach": "search", "seach": "search", "interent": "internet",
    "infomation": "information", "infromation": "information",
}

TIME_QUERY_PATTERNS = (
    r"^(?:what(?:'s| is)?\s+(?:the\s+)?(?:current\s+)?time(?:\s+now|\s+today)?|tell\s+me\s+the\s+time|time\s+now|now\s+time|current\s+time|time\s+enna|ipo\s+time)\??$",
    r"^(?:இப்போ\s+நேரம்|நேரம்\s+என்ன|இப்போது\s+நேரம்)\??$",
)

DATE_QUERY_PATTERNS = (
    r"^(?:what(?:'s| is)?\s+(?:today'?s|the\s+current|the)?\s*date(?:\s+today)?|today'?s?\s+date|date\s+today|what\s+day\s+is\s+(?:it\s+)?today)\??$",
)

SEARCH_TRIGGER_PATTERNS = (
    r"^(?:search\s+(?:web|online|internet|net|for)|find\s+online|google\s+this|net\s+la\s+search|online\s+la\s+paaru|internet\s+la\s+paaru)\b",
    r"\b(?:latest\s+news|latest\s+update|current\s+chief\s+minister|cm\s+yaru)\b",
    r"(?:இணையத்தில்\s+தேடு|வலைத்தளத்தில்\s+தேடு|சமீபத்திய\s+செய்தி|முதலமைச்சர்\s+யார்)",
    r"^(?:what|who|when|where)\s+(?:is|are|was|were)\b",
    r"\b(?:latest|current|today|this week|this month|now)\b",
)

SYSTEM_QUERY_PATTERNS = (
    r"\b(?:system\s+information|computer\s+information|pc\s+information|ram\s+usage|cpu\s+usage|computer\s+status|system\s+specs)\b",
)


def _correct_common_typos(message):
    """Normalize frequent typos for deterministic tool routing only."""
    return re.sub(
        r"\b[\w']+\b",
        lambda match: COMMON_TYPOS.get(match.group(0).lower(), match.group(0)),
        message,
        flags=re.IGNORECASE,
    )


def detect_task(message):
    text = _correct_common_typos(message).lower().strip()
    if text in {"time", "the time", "நேரம்", "date", "today's date"}:
        return "datetime"
    if any(re.match(pattern, text) for pattern in TIME_QUERY_PATTERNS + DATE_QUERY_PATTERNS):
        return "datetime"
    if any(re.search(pattern, text) for pattern in SYSTEM_QUERY_PATTERNS):
        return "system"
    if re.match(r"^(calculate|calc|solve)\s+", text):
        return "calculator"
    if any(re.search(pattern, text) for pattern in SEARCH_TRIGGER_PATTERNS):
        return "search"
    if should_search_web(text):
        return "search"
    return "chat"


def _identity_answer(question, owner_id=None):
    """Answer explicit user/assistant identity questions reliably without confusion."""
    text = question.lower().strip()

    assistant_phrases = (
        "what is your name", "what's your name", "who are you",
        "un peru enna", "un peyar enna", "unga peru enna",
        "உன் பெயர் என்ன", "நீ யார்",
    )
    if any(phrase in text for phrase in assistant_phrases):
        if re.search(r"[\u0B80-\u0BFF]", question):
            return "நான் KAIZEN, உங்கள் தனிப்பட்ட AI உதவியாளர்."
        if any(marker in text for marker in ("peru", "peyar", "enna")):
            return "En peru KAIZEN. Naan unga personal AI assistant."
        return "I am KAIZEN, your personal AI assistant."

    identity_phrases = (
        "what is my name", "what's my name", "do you know my name",
        "my name enna", "my name ena", "en peru enna", "en peru ena",
        "en peyar enna", "en peyar ena",
        "என் பெயர் என்ன", "என்னுடைய பெயர் என்ன",
    )
    if not any(phrase in text for phrase in identity_phrases):
        return None

    name = next(
        (item["memory_value"] for item in get_memories(owner_id=owner_id) if item.get("memory_key") == "name"),
        None,
    )
    if not name:
        return "I don't have your name saved yet."
    if re.search(r"[\u0B80-\u0BFF]", question):
        return f"உங்கள் பெயர் {name}."
    if any(marker in text for marker in ("enna", "peru", "peyar")):
        return f"Un peru {name}."
    return f"Your name is {name}."


def _format_system_summary(info):
    lines = [
        f"OS: {info.get('operating_system')} ({info.get('os_version')})",
        f"Machine: {info.get('computer')}",
        f"Python: {info.get('python_version')}",
    ]
    if "ram_total_gb" in info:
        lines.append(f"RAM: {info['ram_used_percent']}% used of {info['ram_total_gb']} GB")
        lines.append(f"CPU Usage: {info['cpu_usage_percent']}%")
        lines.append(f"Free Disk Space: {info['disk_free_gb']} GB")
    return "\n".join(lines)


def _conversational_answer(question):
    """Handle short, ambiguous, or potentially contextual prompts without guessing."""
    text = " ".join((question or "").strip().lower().split())

    if re.fullmatch(r"(?:hello|hi|hey)\s*[.!]*", text):
        return "Hello! How can I help?"

    if re.search(r"\b(?:how\s+(?:are|r)\s+you|how\s+are\s+things|are\s+you\s+ok(?:ay)?|how\s+do\s+you\s+do)\b", text):
        return "I am functioning normally."

    if re.search(r"\b(?:are\s+we\s+(?:good|okay)|all\s+good|we\s+are\s+good)\b", text):
        return "Yes, we are good."

    if re.search(r"\b(?:thank\s+you|thanks|thankyou)\b", text):
        return "You're welcome."

    if re.fullmatch(r"(?:identify|identify it|what is it)\s*[.!?]*", text):
        return "Please clarify what you want me to identify."

    if re.fullmatch(
        r"(?:create|write|make|give)\s+(?:me\s+)?(?:a\s+)?python\s+(?:code|program|script)\s*[.!?]*",
        text,
    ):
        return "What Python code should I create? Please tell me the task or what the program should do."

    if re.search(r"\b(double\s+equal|two\s+equal|==|triple\s+equal|three\s+equal|===)\b", text):
        if "===" in text or "triple" in text or "three" in text:
            if re.search(r"\bpython\b", text):
                return "Python does not have a `===` operator. Python uses `==` for value equality."
            return "In JavaScript, `==` compares values with type coercion, while `===` compares both value and type without coercion."
        if "==" in text:
            return "In Python and JavaScript, `==` checks whether two values are equal. JavaScript also has `===`, which checks strict equality without type coercion."

    if re.search(r"\btype\s+conversion\b|\bcasting\b", text):
        return "Type conversion changes a value from one data type to another. For example, in Python, `int(\"10\")` creates an integer and `str(10)` creates a string."

    if re.search(
        r"(?:tomorrow\s+we(?:'ll|\s+will)?\s+talk|we\s+talk\s+tomorrow|talk\s+some\s+topics\s+tomorrow|"
        r"i(?:'ll|\s+will)\s+be\s+there|see\s+you\s+tomorrow)",
        text,
    ):
        return "Got it. We can continue with those topics tomorrow."

    if re.fullmatch(r"(?:ok|okay|thanks|thank you|got it|sounds good)\s*[.!?]*", text):
        return "Okay."

    return None


def process_kaizen_message(question, history=None, deep_research=False, response_style="concise", owner_id=None):
    start_time = time.perf_counter()
    sources = []
    pending_action = None

    conversational_answer = _conversational_answer(question)
    if conversational_answer:
        return {
            "answer": conversational_answer,
            "task": "chat",
            "sources": [],
            "pending_action": None,
            "response_time": round(time.perf_counter() - start_time, 3),
        }

    identity_answer = _identity_answer(question, owner_id=owner_id)
    if identity_answer:
        return {
            "answer": identity_answer,
            "task": "identity",
            "sources": [],
            "pending_action": None,
            "response_time": round(time.perf_counter() - start_time, 3),
        }

    agentic_result = detect_agentic_action(question)
    if agentic_result:
        return {
            "answer": agentic_result["answer"],
            "task": agentic_result["task"],
            "sources": agentic_result.get("sources", []),
            "pending_action": agentic_result.get("pending_action"),
            "response_time": round(time.perf_counter() - start_time, 3),
        }

    routed_question = _correct_common_typos(question)
    task = "search" if deep_research else detect_task(routed_question)

    if task == "datetime":
        data = datetime_tool()
        answer = f"Today is {data['day']}, {data['date']}. Current time is {data['time']} ({data['timezone']})."
    elif task == "system":
        answer = _format_system_summary(system_info())
    elif task == "calculator":
        try:
            answer = calculator_tool(routed_question)
        except Exception:
            answer = "I couldn't calculate that expression. Please check the numbers and operators."
    elif task == "search":
        query = re.sub(
            r"^(?:search web|search online|search internet|search for|find online|google this|search net|net la search|online la paaru|internet la paaru)(?:\s+for)?\s*",
            "", routed_question, flags=re.I,
        ).strip()
        if not query:
            answer = "What would you like me to search for?"
        else:
            result = enrich_search_results(query, max_results=5 if deep_research else 3)
            if result["status"] != "success":
                answer = result.get("message", "Search failed.")
            elif not result["results"]:
                answer = "No search results found."
            else:
                sources = [
                    {"type": "web", "label": item.get("title", "Web Result"), "detail": item.get("url", "")}
                    for item in result["results"]
                ]
                answer = synthesize_search_answer(
                    question,
                    result["results"],
                    history=history,
                    response_style=response_style,
                    owner_id=owner_id,
                )
    else:
        plan = plan_agent_context(question, owner_id=owner_id)
        sources = plan["sources"]
        if sources:
            task = "rag"
        answer = ask_kaizen(
            question,
            history,
            extra_context=plan["extra_context"],
            response_style=response_style,
            owner_id=owner_id,
        )

    return {
        "answer": answer,
        "task": task,
        "sources": sources,
        "pending_action": pending_action,
        "response_time": round(time.perf_counter() - start_time, 3),
    }


def stream_kaizen_message(question, history=None, deep_research=False, response_style="concise", owner_id=None):
    """Yield streaming events (task, sources, pending_action, and text chunks) for low-latency UI."""
    start_time = time.perf_counter()
    conversational_answer = _conversational_answer(question)
    if conversational_answer:
        yield {"type": "token", "content": conversational_answer}
        yield {
            "type": "done",
            "task": "chat",
            "answer": conversational_answer,
            "sources": [],
            "pending_action": None,
            "response_time": round(time.perf_counter() - start_time, 3),
        }
        return

    identity_answer = _identity_answer(question, owner_id=owner_id)
    if identity_answer:
        yield {"type": "token", "content": identity_answer}
        yield {
            "type": "done",
            "task": "identity",
            "answer": identity_answer,
            "sources": [],
            "pending_action": None,
            "response_time": round(time.perf_counter() - start_time, 3),
        }
        return

    agentic_result = detect_agentic_action(question)
    if agentic_result:
        yield {"type": "token", "content": agentic_result["answer"]}
        yield {
            "type": "done",
            "task": agentic_result["task"],
            "answer": agentic_result["answer"],
            "sources": agentic_result.get("sources", []),
            "pending_action": agentic_result.get("pending_action"),
            "response_time": round(time.perf_counter() - start_time, 3),
        }
        return

    routed_question = _correct_common_typos(question)
    task = "search" if deep_research else detect_task(routed_question)

    if task != "chat":
        if task == "search":
            yield {
                "type": "research",
                "content": "Searching and checking reliable web sources...",
                "sources": [],
            }
        result = process_kaizen_message(
            question,
            history,
            deep_research=deep_research,
            response_style=response_style,
            owner_id=owner_id,
        )
        yield {"type": "token", "content": result["answer"]}
        yield {
            "type": "done",
            "task": result["task"],
            "answer": result["answer"],
            "sources": result.get("sources", []),
            "pending_action": result.get("pending_action"),
            "response_time": result["response_time"],
        }
        return

    plan = plan_agent_context(question, owner_id=owner_id)
    sources = plan["sources"]
    final_task = "rag" if sources else "chat"

    parts = []
    for chunk in stream_kaizen(
        question,
        history,
        extra_context=plan["extra_context"],
        response_style=response_style,
        owner_id=owner_id,
    ):
        parts.append(chunk)
        yield {"type": "token", "content": chunk}

    full_answer = "".join(parts).strip() or "KAIZEN received an empty response."
    if not plan["extra_context"]:
        cache_chat_answer(question, history, response_style, full_answer, owner_id=owner_id)
    yield {
        "type": "done",
        "task": final_task,
        "answer": full_answer,
        "sources": sources,
        "pending_action": None,
        "response_time": round(time.perf_counter() - start_time, 3),
    }
