"""Keep regression runs away from the user's chats, uploads and shell state."""
import os
import tempfile

_test_data = tempfile.TemporaryDirectory(prefix="cyberfox-tests-")
os.environ["CYBERFOX_DATA_DIR"] = _test_data.name
os.environ["CYBERFOX_MCP"] = _test_data.name + "/mcp.json"
os.environ["CYBERFOX_SKILLS"] = _test_data.name + "/skills.json"
os.environ["CYBERFOX_TERMINAL_POLICY"] = "safe"
