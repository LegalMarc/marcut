"""The legacy PyInstaller setup paths must exec the bundled Ollama in place.

Copying the executable out of Contents/Helpers/Ollama.app/Contents/MacOS would
separate it from the libggml runner libraries that sit next to it.
"""
import sys
import types

import pytest

try:
    import tkinter  # noqa: F401
except ImportError:  # the BeeWare/venv Python ships without Tk; stub just enough to import
    _tk = types.ModuleType("tkinter")
    _tk.ttk = types.ModuleType("tkinter.ttk")
    _tk.messagebox = types.ModuleType("tkinter.messagebox")
    sys.modules.update(
        {"tkinter": _tk, "tkinter.ttk": _tk.ttk, "tkinter.messagebox": _tk.messagebox}
    )

from marcut import native_setup, setup_wizard  # noqa: E402


@pytest.mark.parametrize("cls", [setup_wizard.SetupWizard, native_setup.SetupServer])
def test_setup_ollama_returns_bundled_path_without_copy(tmp_path, monkeypatch, cls):
    macos = tmp_path / "Contents" / "Helpers" / "Ollama.app" / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    exe = macos / "ollama"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    meipass = tmp_path / "Contents" / "MacOS"
    meipass.mkdir(parents=True)
    monkeypatch.setenv("_MEIPASS", str(meipass))

    class Stub:
        app_dir = tmp_path / "appdir"

    assert cls.setup_ollama(Stub()) == str(exe)
    assert not (Stub.app_dir / "bin").exists()
