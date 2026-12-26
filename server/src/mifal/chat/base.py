"""The chat-service contract. The core logic (`core.ChatController`) only ever talks to this interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class IncomingMessage:
    """One text message from a person, normalised across services."""

    service: str  # ChatService.name
    chat_id: str  # where to reply
    user_id: str  # who wrote it (what the allow-list holds)
    text: str
    callback: str | None = None  # the data of a tapped button (then `text` is empty)
    message_id: int | None = None  # the message the tapped button sits on
    media: str | None = None  # "voice" or "photo" (then `text` is the caption, maybe empty)
    file_id: str | None = None  # the service's id of the media, for `ChatService.download`
    duration: int | None = None  # seconds of a voice message
    file_size: int | None = None  # bytes, when the service says


@dataclass(frozen=True)
class Button:
    label: str
    data: str = ""  # callback data, at most 64 bytes (Telegram's limit)
    url: str | None = None  # a link button: opens the URL instead of sending `data`


@dataclass(frozen=True)
class Reply:
    """A text plus rows of buttons; a service without buttons just sends the text."""

    text: str
    buttons: tuple[tuple[Button, ...], ...] = ()
    plain: bool = False  # free text (a skill's answer): no bold title line


#: returns the reply (text or text with buttons), or None for "say nothing"
MessageHandler = Callable[[IncomingMessage], Awaitable["str | Reply | None"]]


class ChatService(ABC):
    """A chat backend. `start` begins receiving (return quickly; run a background task), calling `handler` for each
    message and sending back what it returns. `stop` ends it and must be safe to call twice."""

    #: unique key, also the settings flag prefix (`<name>_enabled`) and the allow-list env prefix
    name: str

    #: the last failure (a failed poll), cleared by the next success; None when healthy
    last_error: str | None = None
    #: epoch seconds of the last successful call to the service
    last_ok_at: float | None = None
    #: who we are on the service, e.g. "@my_bot"; filled by `check` (the manager runs it when the service starts)
    identity: str | None = None

    def retry_after_s(self) -> int | None:
        """Seconds the service is rate-limited for, if it is."""
        return None

    async def check(self) -> None:
        """Test the connection (and learn `identity`). Failures raise and land in `last_error`."""
        return None

    @abstractmethod
    async def start(self, handler: MessageHandler) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    @abstractmethod
    async def send(self, chat_id: str, text: str) -> None: ...

    async def download(self, file_id: str, max_bytes: int) -> tuple[bytes, str]:
        """The bytes and MIME type of a file the person sent. Services without media raise."""
        raise NotImplementedError(f"{self.name} cannot download files")

    async def send_typing(self, chat_id: str) -> None:
        """Show a typing indicator while a slow answer is prepared. Services without one do nothing."""
        return None

    async def send_buttons(self, chat_id: str, reply: Reply) -> None:
        """A message nobody asked for (a notification), with its buttons. Services without buttons send the text."""
        await self.send(chat_id, reply.text)

    async def send_notification(self, chat_id: str, reply: Reply) -> str | None:
        """Like `send_buttons`, but returns the id of the sent message (None when the service has none), so it can be
        edited later with `edit_notification`."""
        await self.send_buttons(chat_id, reply)
        return None

    async def edit_notification(self, chat_id: str, message_id: str, text: str) -> None:
        """Replace a notification's text and drop its buttons. Services that cannot edit do nothing."""
        return None

    async def edit_message(self, chat_id: str, message_id: str, reply: Reply) -> bool:
        """Replace a sent message's text and buttons. False when the service cannot (or the message is gone): the caller
        sends a new one."""
        return False

    async def send_reply(self, incoming: IncomingMessage, reply: Reply) -> None:
        """Send a reply with buttons (for a tapped button, `incoming.message_id` is the message to replace).
        Services without buttons send the text."""
        await self.send(incoming.chat_id, reply.text)


#: factory(env) -> service, or None when it cannot run (e.g. no token). `env` is the merged process + dotenv mapping.
ServiceFactory = Callable[[dict[str, str]], ChatService | None]

_REGISTRY: dict[str, ServiceFactory] = {}


def register_service(name: str, factory: ServiceFactory) -> None:
    _REGISTRY[name] = factory


def registered_services() -> dict[str, ServiceFactory]:
    return dict(_REGISTRY)
