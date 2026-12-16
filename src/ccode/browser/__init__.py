"""Built-in interactive Chromium browser engine & AI web agent for ccode."""
from .cdp import CdpError, CdpSession
from .manager import BuiltinBrowserManager, find_chromium_binary
from .agent import BrowserAgentRun, browser_intent

__all__ = [
    "BrowserAgentRun",
    "BuiltinBrowserManager",
    "CdpError",
    "CdpSession",
    "browser_intent",
    "find_chromium_binary",
]
