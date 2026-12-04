"""The one interface every mailbox connection implements.

It is deliberately small. It can read mail, label it and save a draft. There is no method to send, reply,
forward, move, delete or empty anything, so no part of the assistant can ask a mailbox to do those things.
tests/test_no_send.py checks this by reading the source.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class Email:
    id: str                      # the mailbox's own id for the message (IMAP UID or Graph message id)
    sender: str
    to: str
    subject: str
    date: str
    body: str
    message_id: str = ""
    attachments: list = field(default_factory=list)
    categories: list = field(default_factory=list)

    def as_text(self):
        """What the model reads: subject line first, then the body, the same shape as the sample data."""
        att = f"\n\n[Attachments: {', '.join(self.attachments)}]" if self.attachments else ""
        return f"Subject: {self.subject}\n\n{self.body.strip()}{att}"


@dataclass
class Draft:
    to: str
    subject: str
    body: str
    in_reply_to: str = ""        # Message-ID of the email being answered, so the draft threads with it
    reply_to_id: str = ""        # the mailbox's id for that email (Graph makes the draft from it)


class Mailbox(ABC):
    """Read mail, set a category, save a draft. Nothing else."""

    name = "mailbox"
    # What this connection is allowed to do, in the words shown on the permissions sheet.
    permissions = ("read mail", "write drafts", "set categories")

    @abstractmethod
    def unprocessed(self, limit=50):
        """Ids of inbox messages the assistant has not handled yet (oldest first)."""

    @abstractmethod
    def fetch(self, msg_id) -> Email:
        """Read one message without marking it as read."""

    @abstractmethod
    def set_categories(self, msg_id, categories):
        """Add category labels to a message (IMAP keywords, Outlook categories). Never removes mail."""

    @abstractmethod
    def save_draft(self, draft: Draft) -> str:
        """Put a draft in the Drafts folder for a person to review and send. Returns the draft's id."""

    def close(self):
        pass
