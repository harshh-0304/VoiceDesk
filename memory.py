import threading
from typing import Any, Dict, List, Optional

VALID_ROLES = frozenset({"system", "user", "assistant", "tool"})


class ConversationMemory:
    def __init__(self, max_messages: int = 12) -> None:
        if not isinstance(max_messages, int) or isinstance(max_messages, bool) or max_messages <= 0:
            raise ValueError("max_messages must be a positive integer greater than zero")
        self.max_messages = max_messages
        self._messages: List[Dict[str, str]] = []
        self._lock = threading.RLock()

    def add_user(self, text: str) -> None:
        cleaned = text.strip() if isinstance(text, str) else ""
        if not cleaned:
            return
        with self._lock:
            self._messages.append({"role": "user", "content": cleaned})
            self._trim()

    def add_assistant(self, text: str) -> None:
        cleaned = text.strip() if isinstance(text, str) else ""
        if not cleaned:
            return
        with self._lock:
            self._messages.append({"role": "assistant", "content": cleaned})
            self._trim()

    def add_message(self, role: str, content: str) -> None:
        if role not in VALID_ROLES:
            raise ValueError(f"Invalid role '{role}'. Expected one of {sorted(VALID_ROLES)}.")
        cleaned = content.strip() if isinstance(content, str) else ""
        if not cleaned:
            return
        with self._lock:
            self._messages.append({"role": role, "content": cleaned})
            self._trim()

    def _trim(self) -> None:
        if len(self._messages) > self.max_messages:
            self._messages = self._messages[-self.max_messages:]

    def get_history(self) -> List[Dict[str, str]]:
        with self._lock:
            return [{"role": m["role"], "content": m["content"]} for m in self._messages]

    def get_last_user_message(self) -> Optional[str]:
        with self._lock:
            for msg in reversed(self._messages):
                if msg["role"] == "user":
                    return msg["content"]
            return None

    def get_last_assistant_message(self) -> Optional[str]:
        with self._lock:
            for msg in reversed(self._messages):
                if msg["role"] == "assistant":
                    return msg["content"]
            return None

    def clear(self) -> None:
        with self._lock:
            self._messages.clear()

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "max_messages": self.max_messages,
                "messages": self.get_history(),
            }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ConversationMemory":
        if not isinstance(data, dict):
            raise ValueError("ConversationMemory payload must be a dict")
        max_messages = data.get("max_messages", 12)
        instance = cls(max_messages=max_messages)
        raw_messages = data.get("messages", [])
        if not isinstance(raw_messages, list):
            return instance
        for msg in raw_messages:
            if (
                isinstance(msg, dict)
                and msg.get("role") in VALID_ROLES
                and isinstance(msg.get("content"), str)
            ):
                instance.add_message(msg["role"], msg["content"])
        return instance

    def estimate_token_count(self) -> int:
        with self._lock:
            if not self._messages:
                return 0
            total_chars = sum(len(m.get("content", "")) for m in self._messages)
            message_overhead = len(self._messages) * 4
            return max(0, int(total_chars / 4) + message_overhead)

    def get_summary(self) -> Dict[str, Any]:
        with self._lock:
            user_count = sum(1 for m in self._messages if m["role"] == "user")
            assistant_count = sum(1 for m in self._messages if m["role"] == "assistant")
            return {
                "total_messages": len(self._messages),
                "user_messages": user_count,
                "assistant_messages": assistant_count,
                "estimated_tokens": self.estimate_token_count(),
                "max_messages": self.max_messages,
            }

    def search(self, query: str) -> List[Dict[str, str]]:
        q = query.strip().lower() if isinstance(query, str) else ""
        if not q:
            return []
        with self._lock:
            return [
                {"role": m["role"], "content": m["content"]}
                for m in self._messages
                if q in m["content"].lower()
            ]

    def export_markdown(self, title: str = "VoiceDesk Transcript") -> str:
        with self._lock:
            lines = [f"# {title}", ""]
            if not self._messages:
                lines.append("*No messages recorded in this session.*")
                return "\n".join(lines)

            for msg in self._messages:
                role_label = "VoiceDesk" if msg["role"] == "assistant" else msg["role"].capitalize()
                lines.append(f"### {role_label}")
                lines.append(f"{msg['content']}\n")

            return "\n".join(lines).strip()

    def __len__(self) -> int:
        with self._lock:
            return len(self._messages)

    def __repr__(self) -> str:
        with self._lock:
            return f"ConversationMemory(count={len(self._messages)}, max_messages={self.max_messages})"
