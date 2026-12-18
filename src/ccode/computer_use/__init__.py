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
from ccode.computer_use.safety import (
    HIGH_RISK_ACTION_TYPES,
    ApprovalDecisionKind,
    ApprovalGate,
    ComputerApprovalCard,
    classify_action_risk,
)

__all__ = [
    "AppInfo",
    "ApprovalDecisionKind",
    "ApprovalGate",
    "ComputerApprovalCard",
    "ComputerSession",
    "ComputerUseController",
    "DesktopAdapter",
    "DisplayInfo",
    "HIGH_RISK_ACTION_TYPES",
    "OCRBlock",
    "PrivacyScreenshotManager",
    "ScreenshotRecord",
    "SessionExecutionState",
    "SystemDesktopAdapter",
    "TimelineEntry",
    "UIControl",
    "WindowInfo",
    "classify_action_risk",
    "find_display_for_point",
    "is_sensitive_control",
    "is_sensitive_ocr_text",
    "logical_to_physical",
    "physical_to_logical",
    "screen_to_window_relative",
    "window_relative_to_screen",
]
