"""Shared helper for the Portable PDF Tools suite (see README.md)."""
import os


def is_executable(path):
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)
