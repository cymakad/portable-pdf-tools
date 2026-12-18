"""Shared helper for the Portable PDF Tools suite (see README.md)."""
import os
import sys


def app_dir_for(caller_file):
    """Directory beside the caller's script (or frozen executable).

    ``caller_file`` must be the calling module's ``__file__``. Returns
    ``os.path.dirname(os.path.abspath(...))`` of the frozen executable
    when ``sys.frozen`` is set, else of ``caller_file``; returns
    ``os.getcwd()`` if anything in that computation raises.
    """
    try:
        return os.path.dirname(os.path.abspath(
            sys.executable if getattr(sys, "frozen", False) else caller_file))
    except Exception:
        return os.getcwd()
