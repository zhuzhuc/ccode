"""ccode Computer Use subsystem (v0.1.3 / Roadmap Stage 3: C01-C20)."""
from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ccode.computer_use.adapter import (
        AppInfo,
        DesktopAdapter,
        DisplayInfo,
        OCRBlock,
        PrivacyScreenshotManager,
        ScreenshotRecord,
        SystemDesktopAdapter,
        UIControl,
        WindowInfo,
        find_display_for_point,
        is_sensitive_control,
        is_sensitive_ocr_text,
        logical_to_physical,
        physical_to_logical,
        screen_to_window_relative,
        window_relative_to_screen,
    )
    from ccode.computer_use.controller import (
        ComputerSession,
        ComputerUseController,
        SessionExecutionState,
        TimelineEntry,
    )
    from ccode.computer_use.diagnostics import (
        STAGE_DURATION_KEYS,
        build_sanitized_diagnostic,
        build_status_diagnostic,
        scrub_diagnostic_text,
    )
    from ccode.computer_use.feedback import (
        CANONICAL_ERROR_CATEGORIES,
        canonical_error_category,
        classify_computer_error,
    )
    from ccode.computer_use.safety import (
        HIGH_RISK_ACTION_TYPES,
        ApprovalDecisionKind,
        ApprovalGate,
        ComputerApprovalCard,
        classify_action_risk,
        is_dangerous_hotkey,
        normalize_hotkey_keys,
    )

_LAZY_EXPORTS: dict[str, str] = {
    # adapter
    "AppInfo": "ccode.computer_use.adapter",
    "DesktopAdapter": "ccode.computer_use.adapter",
    "DisplayInfo": "ccode.computer_use.adapter",
    "OCRBlock": "ccode.computer_use.adapter",
    "PrivacyScreenshotManager": "ccode.computer_use.adapter",
    "ScreenshotRecord": "ccode.computer_use.adapter",
    "SystemDesktopAdapter": "ccode.computer_use.adapter",
    "UIControl": "ccode.computer_use.adapter",
    "WindowInfo": "ccode.computer_use.adapter",
    "find_display_for_point": "ccode.computer_use.adapter",
    "is_sensitive_control": "ccode.computer_use.adapter",
    "is_sensitive_ocr_text": "ccode.computer_use.adapter",
    "logical_to_physical": "ccode.computer_use.adapter",
    "physical_to_logical": "ccode.computer_use.adapter",
    "screen_to_window_relative": "ccode.computer_use.adapter",
    "window_relative_to_screen": "ccode.computer_use.adapter",
    # controller
    "ComputerSession": "ccode.computer_use.controller",
    "ComputerUseController": "ccode.computer_use.controller",
    "SessionExecutionState": "ccode.computer_use.controller",
    "TimelineEntry": "ccode.computer_use.controller",
    # diagnostics
    "STAGE_DURATION_KEYS": "ccode.computer_use.diagnostics",
    "build_sanitized_diagnostic": "ccode.computer_use.diagnostics",
    "build_status_diagnostic": "ccode.computer_use.diagnostics",
    "scrub_diagnostic_text": "ccode.computer_use.diagnostics",
    # feedback
    "CANONICAL_ERROR_CATEGORIES": "ccode.computer_use.feedback",
    "canonical_error_category": "ccode.computer_use.feedback",
    "classify_computer_error": "ccode.computer_use.feedback",
    # safety
    "HIGH_RISK_ACTION_TYPES": "ccode.computer_use.safety",
    "ApprovalDecisionKind": "ccode.computer_use.safety",
    "ApprovalGate": "ccode.computer_use.safety",
    "ComputerApprovalCard": "ccode.computer_use.safety",
    "classify_action_risk": "ccode.computer_use.safety",
    "is_dangerous_hotkey": "ccode.computer_use.safety",
    "normalize_hotkey_keys": "ccode.computer_use.safety",
}

__all__ = sorted(_LAZY_EXPORTS.keys())


def __getattr__(name: str):
    mod_name = _LAZY_EXPORTS.get(name)
    if mod_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = importlib.import_module(mod_name)
    value = getattr(mod, name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals().keys()) | set(__all__))
