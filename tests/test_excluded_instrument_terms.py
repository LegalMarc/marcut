"""Generic financing-instrument names must not be redacted as organizations.

The excluded-words list was rebuilt after November 2025 and lost a group of
instrument names while keeping their siblings ("Callable Bond" stayed,
"Corporate Bond" went). A model that labels one of them ORG got it past every
filter. These tests pin the restored names, and pin that restoring them does
not swallow a real organization whose name contains one.
"""

from pathlib import Path

import pytest

marcut_pipeline = pytest.importorskip("marcut.pipeline", reason="marcut.pipeline unavailable")
from marcut import model  # noqa: E402
from marcut.model import _is_generic_term, _smart_split_clean  # noqa: E402
from marcut.rules import run_rules  # noqa: E402

REPO = Path(__file__).resolve().parent.parent

INSTRUMENTS = [
    "American Depositary Receipt",
    "Contingent Convertible Bond",
    "Corporate Bond",
    "Future Equity Agreement",
    "High-Yield Bond",
    "Junk Bond",
    "Participation Certificate",
    "Payment-in-Kind Note",
    "Performance Share",
    "Perpetual Note",
    "PIK Note",
    "Preferred Equity Certificate",
    "Revolving Credit Note",
    "Secured Promissory Note",
    "Senior Note",
    "Step-Down Bond",
    "Stock Appreciation Right",
    "Structured Note",
    "Subordinated Note",
]
FIXED_FORMS = [
    "Letters of Credit",
    "Market-Linked Certificates of Deposit",
    "Private Investment in Public Equity",
    "Purchased Assets",
    "Simple Agreements for Future Tokens",
    "Standby Letters of Credit",
]
ORG_SUFFIXES = ["Inc.", "LLC", "Ltd.", "Corp.", "Partners", "Capital", "Holdings", "Group", "Bank"]


def _kept_as_org(phrase):
    text = f"This was agreed with {phrase} on that date."
    start = text.index(phrase)
    span = {"start": start, "end": start + len(phrase), "label": "ORG", "text": phrase}
    return bool(marcut_pipeline._filter_excluded_combo_spans(text, [span]))


@pytest.fixture(autouse=True)
def _default_word_list(monkeypatch):
    monkeypatch.delenv("MARCUT_EXCLUDED_WORDS_PATH", raising=False)
    monkeypatch.setitem(model._EXCLUDED_CACHE, "literals", None)
    monkeypatch.setitem(model._EXCLUDED_CACHE, "path", None)


@pytest.mark.parametrize("term", INSTRUMENTS + [f"{t}s" for t in INSTRUMENTS] + FIXED_FORMS)
def test_instrument_name_is_generic(term):
    assert _is_generic_term(term)
    assert _is_generic_term(f"the {term}")
    assert not _kept_as_org(term)


@pytest.mark.parametrize("term", INSTRUMENTS + FIXED_FORMS)
@pytest.mark.parametrize("suffix", ORG_SUFFIXES)
def test_organization_named_after_an_instrument_is_kept(term, suffix):
    assert _kept_as_org(f"{term} {suffix}")


# "Senior Debt" and "Callable Bond" were on the list already: the comma form
# leaked for them too, so the fix is in the trimming and not in the list.
COMMA_TERMS = INSTRUMENTS + FIXED_FORMS + ["Senior Debt", "Callable Bond"]
LEGAL_FORMS = [
    "LLC", "L.L.C.", "Inc.", "Inc", "L.P.", "Ltd.", "Corp.", "GmbH", "Limited", "Incorporated",
    "AG", "N.A.", "P.C.", "P.A.", "L.C.", "G.P.", "S.A.", "B.V.",
]


@pytest.mark.parametrize("term", COMMA_TERMS)
@pytest.mark.parametrize("form", LEGAL_FORMS)
def test_comma_before_the_legal_form_keeps_the_whole_name(term, form):
    name = f"{term}, {form}"
    text = f"This was agreed with {name} on that date."
    spans = [s["text"] for s in run_rules(text) if s["label"] == "ORG"]
    # The company pattern does not cross "in", whatever the word list says.
    assert spans == [name.split(" in ")[-1]]
    assert _smart_split_clean(name) == name


def test_boilerplate_before_a_comma_form_name_is_still_trimmed():
    name = "Senior Debt, Inc."
    text = f"FOR VALUE RECEIVED, {name} promises to pay."
    assert [s["text"] for s in run_rules(text) if s["label"] == "ORG"] == [name]
    assert _smart_split_clean(f"FOR VALUE RECEIVED, {name}") == name


@pytest.mark.parametrize("phrase", ["Borrower, Company", "Senior Debt, Company", "Senior Note, Corporate Bond"])
def test_a_list_of_defined_terms_is_still_generic(phrase):
    text = f"This was agreed by the {phrase} and others."
    assert not [s["text"] for s in run_rules(text) if s["label"] == "ORG"]
    assert _smart_split_clean(phrase) is None


# Here the word after the comma starts the next item of a list. It is not the
# legal form of the item before it.
LISTS = [
    "Each Managing Member, Limited Partner and General Partner shall sign.",
    "The Administrative Agent, Co-Borrower and Lender agree.",
    "The Certificate of Formation, LLC Agreement and Bylaws are attached.",
    "The Security Agreement, LP Agreement and Notes are attached.",
    "The Senior Notes, limited in aggregate principal amount, are due.",
    "The Borrower, Limited Liability Company Agreement and Notes are attached.",
    "THE MANAGING MEMBER, LIMITED PARTNER AND GENERAL PARTNER SHALL SIGN.",
]


@pytest.mark.parametrize("text", LISTS)
def test_the_next_item_of_a_list_is_not_a_legal_form(text):
    assert not [s["text"] for s in run_rules(text) if s["label"] == "ORG"]


# An unexpected next word must leave the name redacted, never the reverse.
@pytest.mark.parametrize("form", ["LLC", "L.P.", "Limited"])
@pytest.mark.parametrize(
    "tail",
    [
        " By: ____", " BY: ____", " NAME: ____", " Date: ____", " Signature: ____", " Address: ____",
        " Member: ____", " The Borrower consents.", " Delaware limited liability company", " Registered in Ohio",
        "-owned assets", ", a Delaware company", " (the Seller)", "\nThe Seller",
    ],
)
def test_the_name_is_kept_whatever_follows_it(form, tail):
    name = f"Senior Debt, {form}"
    text = f"This was agreed with {name}{tail}"
    assert name in [s["text"] for s in run_rules(text) if s["label"] == "ORG"]


# Titles, signature-block roles and addresses follow a name without a comma.
@pytest.mark.parametrize(
    "text, name",
    [
        ("PURCHASED ASSETS, LLC OPERATING AGREEMENT", "PURCHASED ASSETS, LLC"),
        ("Structured Note, LLC\tGuarantor", "Structured Note, LLC"),
        ("Corporate Bond, LLC Member", "Corporate Bond, LLC"),
        ("Junk Bond, LLC Unit 4B, 12 Main Street", "Junk Bond, LLC"),
    ],
)
def test_a_role_title_or_address_after_the_name_does_not_hide_it(text, name):
    assert name in [s["text"] for s in run_rules(text) if s["label"] == "ORG"]


@pytest.mark.parametrize("form", ["K.K.", "S.p.A.", "SE", "AB", "Oy", "A/S", "Pte. Ltd.", "Pty Ltd", "S.à r.l."])
def test_model_answer_with_a_foreign_legal_form_stays_whole(form):
    assert _smart_split_clean(f"Senior Debt, {form}") == f"Senior Debt, {form}"


def test_shipped_copies_of_the_list_are_identical():
    canonical = (REPO / "assets/excluded-words.txt").read_bytes()
    for copy in (
        "src/python/marcut/excluded-words.txt",
        "src/swift/MarcutApp/Sources/MarcutApp/Resources/excluded-words.txt",
    ):
        assert (REPO / copy).read_bytes() == canonical, copy
