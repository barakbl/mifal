"""mifal feature toggles for FastAPI: see docs/toggles.md for the contract and README.md for setup."""

from .evaluate import is_on
from .ip import client_ip
from .models import Base, Tester, Toggle, ToggleHistory
from .router import install, make_router
from .settings import Settings

__all__ = [
    "Base", "Settings", "Tester", "Toggle", "ToggleHistory", "client_ip", "install", "is_on", "make_router",
]
