"""ccode local CTF/lab agent."""

__all__ = ["__version__"]

__version__ = "0.1.3.10"


# New environment names take precedence; legacy names keep existing installs working.
import os as _os
for _key, _value in list(_os.environ.items()):
    if _key.startswith("CCODE_"):
        _os.environ["CYBERFOX_" + _key[6:]] = _value
