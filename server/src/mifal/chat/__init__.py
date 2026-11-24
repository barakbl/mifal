"""Chat integrations: control mifal from a chat service (docs/chat.md). Telegram is the only implementation."""

from __future__ import annotations

from .base import ChatService, IncomingMessage, MessageHandler, register_service, registered_services

__all__ = ["ChatService", "IncomingMessage", "MessageHandler", "register_service", "registered_services"]
