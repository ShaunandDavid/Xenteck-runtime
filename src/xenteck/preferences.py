"""What the operator wants every model to know, in his own words (Grandpa, 2026-12-25: "make sure it's editable
... I could see why one task would be different than another ... like a preference, like the way you have yours").

One text for every conversation, and one for a single conversation (a conversation.CHAT_NOTE record). Both are
his to change at any time in the window; what he saves counts from the model's next step. They stand in the
model's instructions as his, unlike a web page or a tool's result, and his message in the conversation wins
over them. They go to whichever model is in the seat, so a text that looks like it holds a key is refused.

The file is private and outside everything a command can write to: a model reads it, and never changes it.
"""
from .own_skills import _KEY

MAX_PREFERENCES = 6_000
MAX_NOTE = 3_000


def checked(text, most=MAX_PREFERENCES):
    """The text as it is kept; ValueError, in plain words, when it is not."""
    text = "".join(char for char in str(text).replace("\r\n", "\n") if char.isprintable() or char in "\n\t").strip()
    if len(text) > most:
        raise ValueError(f"keep it under {most} characters; this is {len(text)}")
    if _KEY.search(text):
        raise ValueError("that looks like it holds a key or a password, and every model reads this. Leave it out")
    return text


class Preferences:
    def __init__(self, path, write):
        from pathlib import Path
        self.path, self.write = Path(path), write

    def read(self):
        try:
            return self.path.read_text(encoding="utf-8")[:MAX_PREFERENCES]
        except (OSError, UnicodeDecodeError):
            return ""

    def save(self, text):
        text = checked(text)
        self.write(self.path, text)
        return text


def words(always, here):
    """Both texts as they stand in a model's instructions; empty when he has said nothing."""
    out = ""
    if always:
        out += f"The operator's standing preferences, in his own words:\n<preferences>\n{always}\n</preferences>\n"
    if here:
        out += f"For this conversation he adds, and this wins where they differ:\n<this_conversation>\n{here}\n</this_conversation>\n"
    return out + "What he says in the conversation itself wins over both. " if out else ""
