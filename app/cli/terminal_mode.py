"""Optional terminal interface for KAIZEN."""

from app.services.history_service import get_chat_history, save_chat
from app.services.memory_service import delete_memory, extract_memories, get_memories, save_memory
from app.services.router_service import process_kaizen_message
from app.utils.language_utils import contains_memory_intent


def run():
    print("\n====================================")
    print("          KAIZEN AI 2.0")
    print("====================================")
    print("\nCommands: history | memory | remember key = value | forget key | exit\n")

    while True:
        try:
            question = input("You: ").strip()
            if not question:
                continue
            command = question.lower()
            if command == "exit":
                print("KAIZEN: Goodbye!")
                return
            if command == "history":
                for item in get_chat_history():
                    print(f"{item['role']}: {item['message']}")
                continue
            if command == "memory":
                for item in get_memories():
                    print(f"{item['memory_key']}: {item['memory_value']}")
                continue
            if command.startswith("remember "):
                data = question[9:]
                if "=" not in data:
                    print("Use: remember key = value")
                    continue
                key, value = data.split("=", 1)
                print("KAIZEN: Memory saved." if save_memory(key, value) else "KAIZEN: Memory save failed.")
                continue
            if command.startswith("forget "):
                key = question[7:].strip()
                print("KAIZEN: Memory deleted." if delete_memory(key) else "KAIZEN: Memory not found.")
                continue

            history = get_chat_history()
            save_chat("user", question)
            result = process_kaizen_message(question, history)
            print("\nKAIZEN:", result["answer"])
            print("Task:", result["task"])
            print("Response time:", result["response_time"], "seconds\n")
            save_chat("assistant", result["answer"])
            if contains_memory_intent(question):
                extract_memories(question)
        except KeyboardInterrupt:
            print("\nKAIZEN: Goodbye!")
            return
