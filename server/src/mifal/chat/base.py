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


#: returns the reply text, or None for "say nothing"
MessageHandler = Callable[[IncomingMessage], Awaitable[str | None]]


class ChatService(ABC):
    """A chat backend. `start` begins receiving (return quickly; run a background task), calling `handler` for each
    message and sending back what it returns. `stop` ends it and must be safe to call twice."""

    #: unique key, also the settings flag prefix (`<name>_enabled`) and the allow-list env prefix
    name: str

    @abstractmethod
    async def start(self, handler: MessageHandler) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    @abstractmethod
    async def send(self, chat_id: str, text: str) -> None: ...


#: factory(env) -> service, or None when it cannot run (e.g. no token). `env` is the merged process + dotenv mapping.
ServiceFactory = Callable[[dict[str, str]], ChatService | None]

_REGISTRY: dict[str, ServiceFactory] = {}


def register_service(name: str, factory: ServiceFactory) -> None:
    _REGISTRY[name] = factory


def registered_services() -> dict[str, ServiceFactory]:
    return dict(_REGISTRY)
