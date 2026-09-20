"""The residual identity-token scan (P7, ``marcut.docx_pkg.residuals``).

Token construction (what becomes a token and what the stoplist refuses),
the scan itself (XML text, XML attributes, ASCII and UTF-16LE binary, the
structural rsid check, nested packages), and the caps.
"""
from __future__ import annotations

import io
import types
import zipfile

import pytest
from docx import Document

from marcut.docx_pkg.document import DocxMap
from marcut.docx_pkg.inventory import build_inventory
from marcut.docx_pkg.opc.package import OpcPackage
from marcut.docx_pkg.residuals import (
    MIN_TOKEN_CHARS,
    ResidualLimits,
    Token,
    build_token_set,
    residual_forensic_finding,
    scan_residuals,
    stoplist,
)
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.inventory_schema import (
    Action,
    Category,
    CorrelationId,
    Identity,
    IdentityKind,
    Location,
    LocationKind,
    Locator,
    LocatorKind,
    Observation,
    Severity,
)

from tests.docx_io_golden import fixtures as fx

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _sources(*, identities=(), locations=(), correlation_ids=(), observations=()):
    return types.SimpleNamespace(
        identities=list(identities),
        locations=list(locations),
        correlation_ids=list(correlation_ids),
        observations=list(observations),
    )


def _identity(kind, value, sources=("docprops.core.creator",), ident="idn_0001"):
    return Identity(
        id=ident, kind=kind, value=value, normalized=value.lower(), sources=list(sources)
    )


def _texts(token_set):
    return {token.text for token in token_set.tokens}


def _classes(token_set):
    return {(token.text, token.token_class) for token in token_set.tokens}


class TestTokenRules:
    def test_person_names_split_into_words_over_the_minimum(self):
        tokens = build_token_set(
            _sources(identities=[_identity(IdentityKind.PERSON, "Quinn Delacroix")]),
            MetadataCleaningSettings(),
        )
        assert _texts(tokens) == {"Quinn", "Delacroix"}
        assert all(t.token_class == "person" for t in tokens.tokens)

    def test_short_name_parts_are_dropped(self):
        tokens = build_token_set(
            _sources(identities=[_identity(IdentityKind.PERSON, "Bob Ng Delacroix")]),
            MetadataCleaningSettings(),
        )
        assert "Bob" not in _texts(tokens)
        assert "Ng" not in _texts(tokens)
        assert "Delacroix" in _texts(tokens)
        assert all(len(t.text) >= MIN_TOKEN_CHARS for t in tokens.tokens)

    def test_stoplisted_words_are_dropped(self):
        assert "microsoft" in stoplist()
        assert "author" in stoplist()
        tokens = build_token_set(
            _sources(identities=[_identity(IdentityKind.PERSON, "Microsoft Office User")]),
            MetadataCleaningSettings(),
        )
        assert _texts(tokens) == set()

    def test_a_bare_number_is_never_a_name(self):
        tokens = build_token_set(
            _sources(identities=[_identity(IdentityKind.ORG, "Acmetech 2024")]),
            MetadataCleaningSettings(),
        )
        assert _texts(tokens) == {"Acmetech"}

    def test_email_yields_address_local_part_and_domain_label(self):
        tokens = build_token_set(
            _sources(identities=[
                _identity(IdentityKind.EMAIL, "quinn.delacroix@examplecorp.test")
            ]),
            MetadataCleaningSettings(),
        )
        assert ("quinn.delacroix@examplecorp.test", "email") in _classes(tokens)
        assert ("quinn.delacroix", "username") in _classes(tokens)
        assert ("examplecorp", "org") in _classes(tokens)

    def test_username_is_derived_from_a_user_path(self):
        tokens = build_token_set(
            _sources(locations=[Location(
                id="loc_0001",
                value=r"C:\Users\qdelacroix\Documents\brief.docx",
                kind=LocationKind.WINDOWS_PATH,
                sources=["docprops.app.template"],
            )]),
            MetadataCleaningSettings(),
        )
        assert ("qdelacroix", "username") in _classes(tokens)
        assert any(t.token_class == "path" for t in tokens.tokens)

    def test_unc_host_and_share_become_username_tokens(self):
        tokens = build_token_set(
            _sources(locations=[Location(
                id="loc_0001",
                value=r"\\LEAKHOST\clientshare\matter.docx",
                kind=LocationKind.UNC_PATH,
                sources=["settings.mail_merge"],
            )]),
            MetadataCleaningSettings(),
        )
        assert ("LEAKHOST", "username") in _classes(tokens)
        assert ("clientshare", "username") in _classes(tokens)

    def test_paths_shorter_than_the_path_minimum_are_dropped(self):
        tokens = build_token_set(
            _sources(locations=[Location(
                id="loc_0001", value="a/b.doc", kind=LocationKind.POSIX_PATH,
                sources=["docprops.app.template"],
            )]),
            MetadataCleaningSettings(),
        )
        assert not any(t.token_class == "path" for t in tokens.tokens)

    def test_guids_come_from_correlation_ids(self):
        guid = "9f1c2a44-0b7e-4d33-8a1e-5c6d7e8f9a0b"
        tokens = build_token_set(
            _sources(correlation_ids=[CorrelationId(
                id="cid_0001", kind="document_guid", value=guid,
                sources=["settings.doc_id"],
            )]),
            MetadataCleaningSettings(),
        )
        assert (guid, "guid") in _classes(tokens)

    def test_a_token_whose_setting_is_off_is_expected_preserved(self):
        settings = MetadataCleaningSettings()
        settings.clean_company = False
        tokens = build_token_set(
            _sources(identities=[_identity(
                IdentityKind.ORG, "Acmetech Holdings", sources=["docprops.app.company"]
            )]),
            settings,
        )
        assert tokens.tokens
        assert all(token.expected_preserved for token in tokens.tokens)
        assert all(token.severity is Severity.INFO for token in tokens.tokens)

    def test_a_sensitivity_label_is_governed_by_its_own_opt_in_setting(self):
        """R4: ``clean_custom_properties`` deliberately keeps MSIP labels."""
        guid = "11111111-2222-3333-4444-555555555555"
        observation = Observation(
            id="obs_000001",
            probe_id="docprops.custom.typed",
            surface="custom property",
            category=Category.IDENTITY,
            severity=Severity.HIGH,
            part="docProps/custom.xml",
            locator=Locator(
                kind=LocatorKind.XPATH,
                value=f"op:property[@name='MSIP_Label_{guid}_SiteId']",
            ),
            before=f"MSIP_Label_{guid}_SiteId={guid}",
            setting="clean_custom_properties",
            setting_enabled=True,
            action=Action.PRESERVED,
        )
        tokens = build_token_set(
            _sources(observations=[observation]), MetadataCleaningSettings()
        )
        guid_tokens = [t for t in tokens.tokens if t.token_class == "guid"]
        assert guid_tokens
        assert all(t.setting == "clean_sensitivity_labels" for t in guid_tokens)
        assert all(t.expected_preserved for t in guid_tokens)

    def _label_property(self, guid: str, suffix: str, value: str) -> Observation:
        return Observation(
            id="obs_000001",
            probe_id="docprops.custom.typed",
            surface="custom property",
            category=Category.IDENTITY,
            severity=Severity.HIGH,
            part="docProps/custom.xml",
            locator=Locator(
                kind=LocatorKind.XPATH,
                value=f"op:property[@name='MSIP_Label_{guid}_{suffix}']",
            ),
            before=f"MSIP_Label_{guid}_{suffix}={value}",
            setting="clean_custom_properties",
            setting_enabled=True,
            action=Action.PRESERVED,
        )

    def test_a_label_named_after_the_org_does_not_capture_the_org_token(self):
        """P7-N1: only the identifier half of a label is absorbed whole.

        ``MSIP_Label_<guid>_Name`` is free text. Absorbing it wholesale
        moved any identity token with the same text onto
        ``clean_sensitivity_labels`` -- an opt-in that is off by default --
        so a real leak of the organization's name anywhere in the output
        read as ``expected_preserved``, silenced by a label that had
        nothing to do with it.
        """
        guid = "11111111-2222-3333-4444-555555555555"
        tokens = build_token_set(
            _sources(
                observations=[self._label_property(guid, "Name", "Northwind")],
                identities=[
                    _identity(
                        IdentityKind.ORG, "Northwind",
                        sources=("docprops.app.company",), ident="idn_0002",
                    )
                ],
            ),
            MetadataCleaningSettings(),
        )
        org = [t for t in tokens.tokens if t.token_class == "org"]
        assert [t.text for t in org] == ["Northwind"]
        assert org[0].setting != "clean_sensitivity_labels"
        assert not org[0].expected_preserved

    def test_a_guid_inside_a_free_text_label_property_is_still_absorbed(self):
        """The guids in a ``_Name``/``_SetDate`` value are identifiers and
        stay label-governed; only the prose around them is let go."""
        guid = "11111111-2222-3333-4444-555555555555"
        tenant = "99999999-8888-7777-6666-555555555555"
        tokens = build_token_set(
            _sources(
                observations=[
                    self._label_property(guid, "Method", f"Privileged {tenant}")
                ],
                identities=[
                    _identity(
                        IdentityKind.TENANT, tenant,
                        sources=("docprops.custom.typed",), ident="idn_0003",
                    )
                ],
            ),
            MetadataCleaningSettings(),
        )
        guids = {t.text.lower(): t for t in tokens.tokens if t.token_class == "guid"}
        assert tenant in guids
        assert guids[tenant].setting == "clean_sensitivity_labels"

    def test_a_site_id_value_is_still_absorbed_whole(self):
        guid = "11111111-2222-3333-4444-555555555555"
        site = "22222222-3333-4444-5555-666666666666"
        tokens = build_token_set(
            _sources(
                observations=[self._label_property(guid, "SiteId", site)],
                identities=[
                    _identity(
                        IdentityKind.TENANT, site,
                        sources=("docprops.custom.typed",), ident="idn_0004",
                    )
                ],
            ),
            MetadataCleaningSettings(),
        )
        assert all(
            t.setting == "clean_sensitivity_labels"
            for t in tokens.tokens if t.token_class == "guid"
        )

    def test_a_label_guid_stays_label_governed_whichever_loop_sees_it_first(self):
        """F1: the identity and correlation loops run before the observation
        loop, so the exception has to be decided before any of them."""
        guid = "11111111-2222-3333-4444-555555555555"
        observation = Observation(
            id="obs_000001",
            probe_id="docprops.custom.typed",
            surface="custom property",
            category=Category.IDENTITY,
            severity=Severity.HIGH,
            part="docProps/custom.xml",
            locator=Locator(
                kind=LocatorKind.XPATH,
                value=f"op:property[@name='MSIP_Label_{guid}_SiteId']",
            ),
            before=f"MSIP_Label_{guid}_SiteId={guid}",
            setting="clean_custom_properties",
            setting_enabled=True,
            action=Action.PRESERVED,
        )
        tokens = build_token_set(
            _sources(
                identities=[
                    _identity(
                        IdentityKind.TENANT, guid,
                        sources=("docprops.custom.typed",), ident="idn_0001",
                    )
                ],
                correlation_ids=[
                    CorrelationId(
                        id="cid_0001", kind="sensitivity_label_id", value=guid,
                        sources=["docprops.custom.typed"],
                    ),
                    CorrelationId(
                        id="cid_0002", kind="tenant_id", value=guid,
                        sources=["docprops.custom.typed"],
                    ),
                ],
                observations=[observation],
            ),
            MetadataCleaningSettings.from_preset("maximum"),
        )
        guid_tokens = [t for t in tokens.tokens if t.token_class == "guid"]
        assert guid_tokens
        assert all(t.setting == "clean_sensitivity_labels" for t in guid_tokens)
        assert all(t.expected_preserved for t in guid_tokens)

    def test_label_guids_are_not_label_governed_once_the_label_is_gone(self):
        """With no label surface reporting it, the guid is ordinary again."""
        guid = "11111111-2222-3333-4444-555555555555"
        tokens = build_token_set(
            _sources(correlation_ids=[CorrelationId(
                id="cid_0001", kind="doc_id", value=guid,
                sources=["docprops.custom.typed"],
            )]),
            MetadataCleaningSettings.from_preset("maximum"),
        )
        guid_tokens = [t for t in tokens.tokens if t.token_class == "guid"]
        assert guid_tokens
        assert all(t.setting != "clean_sensitivity_labels" for t in guid_tokens)



def _token_set(*tokens: Token, check_rsids: bool = False):
    from marcut.docx_pkg.residuals import TokenSet

    token_set = TokenSet(tokens=tuple(tokens), check_rsids=check_rsids)
    token_set.compile()
    return token_set


class TestCollidingTokens:
    """F7: the scan's lookup is by text, so two tokens that share one have
    to resolve to the most conservative of them."""

    def _colliding(self, first_enabled: bool):
        return _token_set(
            Token(
                text="LEAKHOST", token_class="org",
                setting="clean_custom_properties", setting_enabled=first_enabled,
            ),
            Token(
                text="LEAKHOST", token_class="username",
                setting="clean_unc_paths", setting_enabled=not first_enabled,
            ),
        )

    @pytest.mark.parametrize("first_enabled", [True, False])
    def test_the_token_whose_setting_is_on_wins(self, first_enabled):
        token_set = self._colliding(first_enabled)
        hits = token_set.find("value LEAKHOST here")
        assert hits
        token = hits[0][0]
        assert token.expected_preserved is False
        assert token.severity is Severity.HIGH

    @pytest.mark.parametrize("order", [("org", "path"), ("path", "org")])
    def test_an_equally_conservative_collision_prefers_the_structural_class(
        self, order
    ):
        """P7-N3: severity cannot break this tie -- it is derived from the
        first key -- so the winner used to be whichever token happened to
        be inserted last, i.e. the order ``build_token_set`` walks its
        sources. A path/url/email/guid wins over a person/org on the same
        text: the structural class is why the bytes match, and its
        locator and explanation say something the reader can act on."""
        classes = {
            "org": Token(
                text="LEAKHOST", token_class="org",
                setting="clean_company", setting_enabled=True,
            ),
            "path": Token(
                text="LEAKHOST", token_class="path",
                setting="clean_unc_paths", setting_enabled=True,
            ),
        }
        token_set = _token_set(*(classes[name] for name in order))
        hits = token_set.find("value LEAKHOST here")
        assert hits
        assert hits[0][0].token_class == "path"

    def test_a_collision_is_reported_as_a_real_residual(self, tmp_path):
        path = tmp_path / "collide.docx"
        Document().save(str(path))
        core = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:creator>LEAKHOST</dc:creator></cp:coreProperties>'
        ).encode("utf-8")
        fx._patch_zip(str(path), {"docProps/core.xml": core})
        with OpcPackage.open(str(path)) as pkg:
            residuals, _stats = scan_residuals(pkg, self._colliding(False))
        hit = next(r for r in residuals if r.part == "docProps/core.xml")
        assert hit.expected_preserved is False


class TestXmlScanning:
    @pytest.fixture()
    def document(self, tmp_path):
        path = tmp_path / "scan.docx"
        Document().save(str(path))
        body = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{W}"><w:body>'
            f'<w:p w:rsidR="00ABCDEF"><w:bookmarkStart w:id="1" w:name="LEAKORG_ref"/>'
            f'<w:r><w:t>visible LEAKORG text</w:t></w:r></w:p>'
            f'</w:body></w:document>'
        ).encode("utf-8")
        fx._patch_zip(str(path), {"word/document.xml": body})
        return str(path)

    def test_attribute_hits_carry_an_xpath_locator(self, document):
        tokens = _token_set(Token(text="LEAKORG_ref", token_class="org"))
        with OpcPackage.open(document) as pkg:
            residuals, stats = scan_residuals(pkg, tokens)
        hit = next(r for r in residuals if r.part == "word/document.xml")
        assert hit.encoding == "xml_attr"
        assert hit.locator.kind is LocatorKind.ATTRIBUTE
        assert "bookmarkStart" in hit.locator.value
        assert stats["performed"] and stats["parts_scanned"]

    def test_visible_story_text_is_not_a_metadata_residual(self, document):
        """A metadata scrub never edits ``w:t``; a token there is content."""
        tokens = _token_set(Token(text="LEAKORG", token_class="org"))
        with OpcPackage.open(document) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        assert not [r for r in residuals if r.encoding == "xml_text"]

    def test_a_machine_written_value_in_body_text_is_still_reported(self, tmp_path):
        """F2: the visible-text exclusion is about *names*. A path, a URL,
        an email address or a guid in a ``w:t`` was written by Word, not
        typed into a sentence, so it stays in scope."""
        path = tmp_path / "bodyvalues.docx"
        Document().save(str(path))
        body = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{W}"><w:body><w:p>'
            f'<w:r><w:t>Quinn Delacroix wrote this</w:t></w:r>'
            f'<w:r><w:t>C:\\Users\\LEAKUSER\\draft.docx</w:t></w:r>'
            f'</w:p></w:body></w:document>'
        ).encode("utf-8")
        fx._patch_zip(str(path), {"word/document.xml": body})
        tokens = _token_set(
            Token(text="Delacroix", token_class="person"),
            Token(text="C:\\Users\\LEAKUSER\\draft.docx", token_class="path"),
        )
        with OpcPackage.open(str(path)) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        reported = {r.token_class for r in residuals}
        assert "path" in reported
        assert "person" not in reported

    def test_a_field_code_instruction_is_not_visible_content(self, tmp_path):
        """F2: ``w:instrText`` is an instruction Word executes, not a
        sentence -- even a name in one is metadata."""
        path = tmp_path / "field.docx"
        Document().save(str(path))
        body = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{W}"><w:body><w:p>'
            f'<w:r><w:instrText> AUTHOR Delacroix </w:instrText></w:r>'
            f'</w:p></w:body></w:document>'
        ).encode("utf-8")
        fx._patch_zip(str(path), {"word/document.xml": body})
        tokens = _token_set(Token(text="Delacroix", token_class="person"))
        with OpcPackage.open(str(path)) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        assert [r.locator.value for r in residuals]
        assert all(r.locator.value.endswith("instrText") for r in residuals)

    def test_xml_text_outside_a_story_part_is_scanned(self, tmp_path):
        path = tmp_path / "props.docx"
        Document().save(str(path))
        core = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:creator>Delacroix</dc:creator></cp:coreProperties>'
        ).encode("utf-8")
        fx._patch_zip(str(path), {"docProps/core.xml": core})
        tokens = _token_set(Token(text="Delacroix", token_class="person"))
        with OpcPackage.open(str(path)) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        hit = next(r for r in residuals if r.part == "docProps/core.xml")
        assert hit.encoding == "xml_text"
        assert hit.locator.kind is LocatorKind.XPATH

    def test_a_surviving_rsid_attribute_is_a_structural_residual(self, document):
        tokens = _token_set(check_rsids=True)
        with OpcPackage.open(document) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        hit = next(r for r in residuals if r.token == "00ABCDEF")
        assert hit.token_class == "guid"
        assert hit.encoding == "xml_attr"
        assert hit.severity is Severity.HIGH

    def test_rsids_are_not_checked_when_the_setting_is_off(self, document):
        tokens = _token_set(check_rsids=False)
        with OpcPackage.open(document) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        assert residuals == []

    def test_repeated_hits_collapse_into_one_residual_with_a_count(self, tmp_path):
        path = tmp_path / "repeat.docx"
        Document().save(str(path))
        core = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:creator>Delacroix</dc:creator><dc:subject>Delacroix</dc:subject>'
            '</cp:coreProperties>'
        ).encode("utf-8")
        fx._patch_zip(str(path), {"docProps/core.xml": core})
        tokens = _token_set(Token(text="Delacroix", token_class="person"))
        with OpcPackage.open(str(path)) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        hit = next(r for r in residuals if r.part == "docProps/core.xml")
        assert hit.count == 2


class TestBinaryScanning:
    def _with_binary(self, tmp_path, name: str, payload: bytes, filename="bin.docx"):
        path = tmp_path / filename
        Document().save(str(path))
        fx._patch_zip(str(path), {}, new_entries={name: payload})
        return str(path)

    def test_ascii_hit_in_a_binary_part(self, tmp_path):
        path = self._with_binary(
            tmp_path, "word/embeddings/oleObject1.bin",
            b"\x00\x01payload LEAKUSER more\x00",
        )
        tokens = _token_set(Token(text="LEAKUSER", token_class="username"))
        with OpcPackage.open(path) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        hit = next(r for r in residuals if r.part.endswith("oleObject1.bin"))
        assert hit.encoding == "ascii"
        assert hit.locator.kind is LocatorKind.BYTE_RANGE

    def test_utf_16le_hit_in_a_binary_part(self, tmp_path):
        payload = b"\x00\x00" + "LEAKUSER".encode("utf-16-le") + b"\x00\x00"
        path = self._with_binary(
            tmp_path, "word/embeddings/oleObject2.bin", payload, filename="utf16.docx"
        )
        tokens = _token_set(Token(text="LEAKUSER", token_class="username"))
        with OpcPackage.open(path) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        encodings = {r.encoding for r in residuals if r.part.endswith("oleObject2.bin")}
        assert "utf-16le" in encodings

    def test_an_odd_aligned_utf_16le_hit_is_found_with_its_byte_range(self, tmp_path):
        """F3: nothing aligns strings inside a CFB stream."""
        token = "LEAKUSERNAME"
        payload = b"\x00" + token.encode("utf-16-le") + b"\x00\x00"
        path = self._with_binary(
            tmp_path, "word/embeddings/odd.bin", payload, filename="odd.docx"
        )
        tokens = _token_set(Token(text=token, token_class="username"))
        with OpcPackage.open(path) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        hit = next(r for r in residuals if r.part.endswith("odd.bin"))
        assert hit.encoding == "utf-16le"
        assert hit.locator.value == f"1:{1 + 2 * len(token)}"
        assert hit.count == 1

    def test_a_token_straddling_a_window_boundary_is_found_exactly_once(self, tmp_path):
        """F3/F11: the windows overlap so the token is seen whole, and the
        overlap is not counted twice."""
        from marcut.docx_pkg.residuals import WINDOW_OVERLAP

        token = "LEAKSTRADDLE"
        offset = WINDOW_OVERLAP - len(token) // 2
        payload = bytearray(b"\x00" * (WINDOW_OVERLAP * 3))
        payload[offset:offset + len(token)] = token.encode("ascii")
        path = self._with_binary(
            tmp_path, "word/embeddings/straddle.bin", bytes(payload),
            filename="straddle.docx",
        )
        tokens = _token_set(Token(text=token, token_class="username"))
        with OpcPackage.open(path) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        hits = [r for r in residuals if r.part.endswith("straddle.bin")]
        assert len(hits) == 1
        assert hits[0].count == 1
        assert hits[0].locator.value == f"{offset}:{offset + len(token)}"

    def test_a_token_in_the_overlap_is_not_counted_twice(self, tmp_path):
        from marcut.docx_pkg.residuals import WINDOW_OVERLAP

        token = "LEAKOVERLAP"
        offset = WINDOW_OVERLAP + 100
        payload = bytearray(b"\x00" * (WINDOW_OVERLAP * 4))
        payload[offset:offset + len(token)] = token.encode("ascii")
        path = self._with_binary(
            tmp_path, "word/embeddings/overlap.bin", bytes(payload),
            filename="overlap.docx",
        )
        tokens = _token_set(Token(text=token, token_class="username"))
        with OpcPackage.open(path) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        hit = next(r for r in residuals if r.part.endswith("overlap.bin"))
        assert hit.count == 1

    def test_nested_package_is_scanned(self, tmp_path):
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as zf:
            zf.writestr("docProps/core.xml", "<a>LEAKNESTED</a>")
        path = self._with_binary(
            tmp_path, "word/embeddings/inner.docx", inner.getvalue(),
            filename="nested.docx",
        )
        tokens = _token_set(Token(text="LEAKNESTED", token_class="person"))
        with OpcPackage.open(path) as pkg:
            residuals, _stats = scan_residuals(pkg, tokens)
        assert any(r.locator.nested_path for r in residuals)


class TestCaps:
    def test_an_oversized_part_is_skipped_with_a_warning(self, tmp_path):
        path = tmp_path / "big.docx"
        Document().save(str(path))
        fx._patch_zip(str(path), {}, new_entries={
            "word/embeddings/big.bin": b"LEAKUSER" + b"\x00" * 4096,
        })
        warnings = []
        tokens = _token_set(Token(text="LEAKUSER", token_class="username"))
        with OpcPackage.open(str(path)) as pkg:
            residuals, stats = scan_residuals(
                pkg, tokens,
                limits=ResidualLimits(max_part_bytes=100, max_total_bytes=1 << 20,
                                      max_residuals=500, max_nested_depth=1),
                warn=lambda code, message, details="": warnings.append(code),
            )
        assert "RESIDUAL_SCAN_PART_SKIPPED" in warnings
        assert any(name.endswith("big.bin") for name in stats["parts_skipped"])
        assert not [r for r in residuals if r.part.endswith("big.bin")]

    def test_the_residual_list_is_capped(self, tmp_path):
        path = tmp_path / "many.docx"
        Document().save(str(path))
        core = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:creator>Delacroix</dc:creator><dc:subject>Marchetti</dc:subject>'
            '</cp:coreProperties>'
        ).encode("utf-8")
        fx._patch_zip(str(path), {"docProps/core.xml": core})
        warnings = []
        tokens = _token_set(
            Token(text="Delacroix", token_class="person"),
            Token(text="Marchetti", token_class="person"),
        )
        with OpcPackage.open(str(path)) as pkg:
            residuals, stats = scan_residuals(
                pkg, tokens,
                limits=ResidualLimits(max_part_bytes=1 << 20, max_total_bytes=1 << 20,
                                      max_residuals=1, max_nested_depth=1),
                warn=lambda code, message, details="": warnings.append(code),
            )
        assert len(residuals) == 1
        assert stats["truncated"] is True
        assert "INVENTORY_RESIDUALS_TRUNCATED" in warnings

    def test_a_real_residual_warns_and_earns_a_forensic_finding(self, tmp_path):
        path = tmp_path / "leak.docx"
        Document().save(str(path))
        core = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:creator>Delacroix</dc:creator></cp:coreProperties>'
        ).encode("utf-8")
        fx._patch_zip(str(path), {"docProps/core.xml": core})
        warnings = []
        tokens = _token_set(Token(text="Delacroix", token_class="person"))
        with OpcPackage.open(str(path)) as pkg:
            residuals, _stats = scan_residuals(
                pkg, tokens,
                warn=lambda code, message, details="": warnings.append(code),
            )
        assert "RESIDUAL_IDENTITY_TOKENS_FOUND" in warnings
        finding = residual_forensic_finding(residuals)
        assert finding is not None and finding["code"] == "RESIDUAL_AFTER_SCRUB"

    def test_expected_preserved_residuals_raise_nothing(self, tmp_path):
        path = tmp_path / "kept.docx"
        Document().save(str(path))
        core = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:creator>Delacroix</dc:creator></cp:coreProperties>'
        ).encode("utf-8")
        fx._patch_zip(str(path), {"docProps/core.xml": core})
        warnings = []
        tokens = _token_set(Token(
            text="Delacroix", token_class="person",
            setting="clean_author", setting_enabled=False,
        ))
        with OpcPackage.open(str(path)) as pkg:
            residuals, stats = scan_residuals(
                pkg, tokens,
                warn=lambda code, message, details="": warnings.append(code),
            )
        assert residuals and all(r.expected_preserved for r in residuals)
        assert "RESIDUAL_IDENTITY_TOKENS_FOUND" not in warnings
        assert residual_forensic_finding(residuals) is None
        assert stats["expected_preserved"] == len(residuals)


class TestSensitivityLabelAttribution:
    """F1 end to end: a Fee-Letter-shaped document whose only identity-ish
    values are the ones an MSIP label carries."""

    def _labelled(self, tmp_path) -> str:
        path = tmp_path / "fee_letter.docx"
        document = Document()
        document.add_paragraph("Fee arrangement for the matter.")
        document.core_properties.author = ""
        document.core_properties.last_modified_by = ""
        document.save(str(path))
        fx._inject_typed_custom_properties(str(path))
        return str(path)

    def _scrub(self, source: str, output: str, settings):
        dm = DocxMap.load(source)
        dm.harden_document(settings=settings)
        dm.scrub_metadata(settings)
        dm.save(output)
        return build_inventory(
            source, output, settings, mode="scrub",
            actions=getattr(dm, "scrub_actions", None),
        )

    def _real(self, inventory):
        return [r for r in inventory.residuals if not r.expected_preserved]

    def test_a_retained_label_is_not_a_residual(self, tmp_path):
        source = self._labelled(tmp_path)
        settings = MetadataCleaningSettings.from_preset("maximum")
        assert settings.clean_sensitivity_labels is False
        assert settings.clean_custom_properties is True
        inventory = self._scrub(source, str(tmp_path / "out_kept.docx"), settings)
        assert self._real(inventory) == [
        ], [f"{r.token_class}:{r.token} in {r.part}" for r in self._real(inventory)]
        codes = {finding.code for finding in inventory.forensic_findings}
        assert "RESIDUAL_AFTER_SCRUB" not in codes

    def test_a_removed_label_is_not_a_residual_either(self, tmp_path):
        source = self._labelled(tmp_path)
        settings = MetadataCleaningSettings.from_preset("maximum")
        settings.clean_sensitivity_labels = True
        inventory = self._scrub(source, str(tmp_path / "out_gone.docx"), settings)
        assert self._real(inventory) == [
        ], [f"{r.token_class}:{r.token} in {r.part}" for r in self._real(inventory)]
