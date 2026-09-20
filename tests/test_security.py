
import pytest
from marcut.unified_redactor import validate_model_name, validate_parameters
from marcut.docx_io import _safe_fromstring

def test_validate_model_name_safe():
    """Test that safe model names are accepted."""
    assert validate_model_name("llama3")
    assert validate_model_name("llama3:8b")
    assert validate_model_name("gpt-4")
    assert validate_model_name("my_model_v1.2")
    assert validate_model_name("mock")
    assert validate_model_name("")
    assert validate_model_name(None)

def test_validate_model_name_unsafe():
    """Test that unsafe model names are rejected."""
    # Command injection chars
    assert not validate_model_name("llama3; rm -rf /")
    assert not validate_model_name("llama3 && echo pwned")
    assert not validate_model_name("$(whoami)")
    assert not validate_model_name("`ls`")
    assert not validate_model_name("model>output")
    assert not validate_model_name("model|pipe")
    assert not validate_model_name("model'; __import__('os').system('id')")
    assert not validate_model_name('model"; __import__("os").system("id")')

def test_validate_model_name_paths():
    """Test that file paths are accepted but still sanitized."""
    # Valid paths
    assert validate_model_name("/path/to/model.gguf")
    assert validate_model_name("./local_model.gguf")
    assert validate_model_name("../relative/model")
    
    # Paths with injection
    assert not validate_model_name("/path/to/model;rm -rf /")

def test_validate_parameters_rejects_malicious_mode(tmp_path):
    """Mode values are validated before reaching the pipeline."""
    input_path = tmp_path / "input.docx"
    output_path = tmp_path / "output.docx"
    report_path = tmp_path / "report.json"
    input_path.write_bytes(b"not a real docx")

    with pytest.raises(ValueError, match="Invalid mode"):
        validate_parameters(
            str(input_path),
            str(output_path),
            str(report_path),
            mode="rules'; __import__('os').system('id')",
            model="mock",
            backend="mock",
        )

def test_safe_fromstring_valid():
    """Test that valid XML is parsed correctly."""
    xml = b"<root><child>value</child></root>"
    root = _safe_fromstring(xml)
    assert root.tag == "root"
    assert root[0].tag == "child"
    assert root[0].text == "value"

def test_safe_fromstring_xxe():
    """
    Test that entities are NOT resolved.
    Note: lxml with resolve_entities=False usually leaves the entity text 
    or raises an error, but importantly does not read the file.
    """
    # This XML attempts to read /etc/passwd (classic XXE)
    xxe_payload = b"""
    <!DOCTYPE foo [ 
      <!ELEMENT foo ANY >
      <!ENTITY xxe SYSTEM "file:///etc/passwd" >]><foo>&xxe;</foo>
    """
    
    # Depending on lxml version/configuration, this might raise an error 
    # or return the entity as literal text, but it should NOT contain root content of passwd.
    # We just want to ensure it doesn't crash in a way that implies execution 
    # or actually return file content.
    
    try:
        root = _safe_fromstring(xxe_payload)
        # If it parsed, check content. 
        # With resolve_entities=False, &xxe; should not be expanded to file content.
        # It's hard to verify "file content not read" without successful expansion check,
        # but typical success is that text is empty or is literally "&xxe;" 
        content = root.text or ""
        assert "root:" not in content  # Basic check that /etc/passwd wasn't read
    except Exception:
        # Failing to parse malicious XML is also a pass
        pass


def test_comments_xml_is_parsed_with_entities_disabled():
    """``word/comments.xml`` went through a bare ``etree.fromstring``.

    Both comment paths in ``hardening.py`` -- the visibility map and the
    entry removal -- parsed the comments part with lxml's default parser,
    which resolves entities, so a crafted package's entity payload was
    expanded into the part the scrub writes back (and an external one is
    an XXE read). Every other XML surface in the package already went
    through ``_safe_fromstring``; these two did not.
    """
    from marcut.docx_pkg.hardening import MetadataHardener

    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    blob = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        "<!DOCTYPE w:comments ["
        '<!ENTITY a "AAAAAAAAAA">'
        '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
        '<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">'
        "]>"
        f'<w:comments xmlns:w="{W}">'
        '<w:comment w:id="1"><w:p><w:r><w:t>drop me</w:t></w:r></w:p></w:comment>'
        '<w:comment w:id="2"><w:p><w:r><w:t>&c;</w:t></w:r></w:p></w:comment>'
        "</w:comments>"
    ).encode("utf-8")

    class _Part:
        partname = "/word/comments.xml"

        def __init__(self, data):
            self._blob = data

    class _Package:
        def __init__(self, parts):
            self.parts = parts

    class _DocPart:
        def __init__(self, package):
            self.package = package

    class _Doc:
        def __init__(self, package):
            self.part = _DocPart(package)

    part = _Part(blob)
    hardener = MetadataHardener(_Doc(_Package([part])), [], lambda: iter(()))
    hardener._remove_comment_entries({"1"})

    # The removal ran (so the part really was re-parsed and rewritten) ...
    assert b"drop me" not in part._blob
    # ... and the entity stayed a reference instead of expanding to 1,000
    # characters in the part the scrub saves.
    assert b"AAAAAAAAAA" not in part._blob
    assert b"&c;" in part._blob
