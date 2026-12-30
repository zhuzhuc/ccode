"""ccode Computer Use subsystem (v0.1.3 / Roadmap Stage 3: C01-C20)."""
from __future__ import annotations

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

__all__ = [
    "AppInfo",
    "ApprovalDecisionKind",
    "ApprovalGate",
    "CANONICAL_ERROR_CATEGORIES",
    "ComputerApprovalCard",
    "ComputerSession",
    "ComputerUseController",
    "DesktopAdapter",
    "DisplayInfo",
    "HIGH_RISK_ACTION_TYPES",
    "OCRBlock",
    "PrivacyScreenshotManager",
    "STAGE_DURATION_KEYS",
    "ScreenshotRecord",
    "SessionExecutionState",
    "SystemDesktopAdapter",
    "TimelineEntry",
    "UIControl",
    "WindowInfo",
    "build_sanitized_diagnostic",
    "build_status_diagnostic",
    "canonical_error_category",
    "classify_action_risk",
    "classify_computer_error",
    "find_display_for_point",
    "is_dangerous_hotkey",
    "is_sensitive_control",
    "is_sensitive_ocr_text",
    "logical_to_physical",
    "normalize_hotkey_keys",
    "physical_to_logical",
    "screen_to_window_relative",
    "scrub_diagnostic_text",
    "window_relative_to_screen",
]
