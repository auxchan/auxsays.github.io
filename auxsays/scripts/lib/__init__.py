"""Shared production library. Importing it installs the lock-box import hook (lib/lockbox.py) when
lib/lockbox_trust.json names a locked or shadow module; with an empty trust file it installs nothing.

The hook is imported only when a trust file or a lockbox_data directory exists, so a partial copy of
this package (a test's scratch tree holding a few modules) imports exactly as before. Where either
exists, a missing or broken lockbox.py raises here: it never degrades to "nothing is locked"."""
import os as _os

_lib = _os.path.dirname(_os.path.abspath(__file__))
if (_os.path.lexists(_os.path.join(_lib, "lockbox_trust.json"))
        or _os.path.lexists(_os.path.join(_os.path.dirname(_lib), "lockbox_data"))):
    from . import lockbox as _lockbox

    _lockbox.install()
del _lib
