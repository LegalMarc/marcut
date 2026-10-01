"""find_ollama_binary() must find the nested helper under Contents/Helpers."""
import os
import stat

from marcut import preflight


def _make_exec(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_finds_helpers_app_binary_from_resources_exe(tmp_path, monkeypatch):
    contents = tmp_path / "Marcut.app" / "Contents"
    helper = contents / "Helpers" / "Ollama.app" / "Contents" / "MacOS" / "ollama"
    _make_exec(helper)
    exe = contents / "Resources" / "python3_embed"
    _make_exec(exe)
    monkeypatch.setattr(preflight.sys, "executable", str(exe))
    assert preflight.find_ollama_binary() == os.path.abspath(helper)


def test_helpers_path_wins_over_legacy_resources(tmp_path, monkeypatch):
    contents = tmp_path / "Marcut.app" / "Contents"
    helper = contents / "Helpers" / "Ollama.app" / "Contents" / "MacOS" / "ollama"
    _make_exec(helper)
    _make_exec(contents / "Resources" / "ollama")
    exe = contents / "Resources" / "python3_embed"
    _make_exec(exe)
    monkeypatch.setattr(preflight.sys, "executable", str(exe))
    assert preflight.find_ollama_binary() == os.path.abspath(helper)


def test_returns_none_when_absent(tmp_path, monkeypatch):
    exe = tmp_path / "Contents" / "Resources" / "python3_embed"
    _make_exec(exe)
    monkeypatch.setattr(preflight.sys, "executable", str(exe))
    assert preflight.find_ollama_binary() is None
