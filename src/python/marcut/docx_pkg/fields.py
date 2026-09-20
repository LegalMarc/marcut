"""Word field codes: parsing them, and rewriting what they carry.

A Word field is either *simple* -- one ``w:fldSimple`` element whose
``w:instr`` attribute is the whole instruction and whose child runs are the
cached result -- or *complex*: a run holding ``w:fldChar w:fldCharType="begin"``,
then runs of ``w:instrText`` carrying the instruction (Word splits an
instruction across runs freely, mid-word), an optional
``w:fldCharType="separate"``, the cached result runs, and a
``w:fldCharType="end"``.

Both shapes matter because both carry two different secrets: the
*instruction*, which can name a path (``INCLUDETEXT "\\\\server\\share\\draft.docx"``),
a user (``AUTHOR``) or a template; and the *cache*, the last value Word
computed, which is what a reader sees and what survives when the field is
never refreshed -- a ``FILENAME \\p`` cache is a full local path sitting in
the document text.

``marcut.docx_pkg.hardening._convert_mail_merge_fields`` has its own,
narrower scanner: it walks direct ``w:r`` children of one ``w:p``, which
cannot see a field that spans paragraphs or one nested inside another. It
is deliberately left alone -- the committed golden snapshots pin its exact
output byte for byte, and its job (rebuilding a ``<<MergeField>>``
placeholder run with the original run's formatting) is a different one
from this module's. This parser is the general one: document-order, stack
based, tolerant of nesting, of paragraph-spanning fields and of a missing
``separate``.
"""

from __future__ import annotations

from dataclasses import dataclass, field as dataclass_field
from typing import Any, List, Optional

__all__ = [
    "SWITCHES_WITH_ARGUMENT",
    "FieldInstance",
    "clear_field_cache",
    "field_keyword",
    "is_switch",
    "switch_takes_argument",
    "iter_fields",
    "replace_field_with_text",
    "set_instruction",
    "strip_hyperlink_target",
]

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = f"{{{_W}}}r"
_FLD_CHAR = f"{{{_W}}}fldChar"
_FLD_CHAR_TYPE = f"{{{_W}}}fldCharType"
_FLD_SIMPLE = f"{{{_W}}}fldSimple"
_INSTR_TEXT = f"{{{_W}}}instrText"
_DEL_INSTR_TEXT = f"{{{_W}}}delInstrText"
_DEL = f"{{{_W}}}del"
_MOVE_FROM = f"{{{_W}}}moveFrom"
#: Containers whose runs carry ``w:delText`` rather than ``w:t``: a
#: tracked deletion, and the source half of a tracked *move* -- which is a
#: deletion as far as run content goes. Emitting ``w:t`` inside a
#: ``w:moveFrom`` produces markup Word rejects.
_DELETED_TEXT_CONTAINERS = (_DEL, _MOVE_FROM)
_INSTR = f"{{{_W}}}instr"
_T = f"{{{_W}}}t"
_DEL_TEXT = f"{{{_W}}}delText"
_RPR = f"{{{_W}}}rPr"
_DIRTY = f"{{{_W}}}dirty"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

#: Word field switches that take a following argument. The general
#: formatting switches (``\\*`` a format, ``\\@`` a date-time picture,
#: ``\\#`` a numeric picture) always do; the rest are the field-specific
#: ones whose argument is a quoted string (``\\l "_Toc4"`` an anchor,
#: ``\\o "tip"`` a tooltip, ``\\t "_blank"`` a target frame, ``\\b``/``\\d``/
#: ``\\f``/``\\s`` in TOC and INDEX). Every other switch -- ``\\p``, ``\\c``,
#: ``\\h``, ``\\n``, ``\\u``, ``\\z``, ``\\m``, ``\\!`` -- is a flag and takes
#: none. A handful (``\\f`` in REF, ``\\c`` in INDEX) differ per keyword;
#: the set is the common reading, and the parsers here only ever consume a
#: *following non-switch* token, so a wrong guess costs one token, never a
#: switch.
SWITCHES_WITH_ARGUMENT = frozenset({
    "\\*", "\\@", "\\#", "\\b", "\\d", "\\f", "\\l", "\\o", "\\s", "\\t",
})

#: Guards a pathological document: a field nested this deep is malformed,
#: and the stack is not worth growing for it.
MAX_FIELD_DEPTH = 32


@dataclass
class FieldInstance:
    """One field, simple or complex, with its instruction and its cache."""

    kind: str
    instruction: str
    #: ``w:fldSimple`` for a simple field, else ``None``.
    element: Optional[Any] = None
    #: Every run from ``begin`` to ``end`` inclusive (complex fields only).
    runs: List[Any] = dataclass_field(default_factory=list)
    #: The runs between ``separate`` and ``end`` -- the cached result. For a
    #: simple field, its child runs.
    result_runs: List[Any] = dataclass_field(default_factory=list)
    #: The ``w:instrText`` nodes carrying the instruction, in order.
    instr_nodes: List[Any] = dataclass_field(default_factory=list)
    begin_char: Optional[Any] = None
    has_separate: bool = False
    depth: int = 0

    @property
    def keyword(self) -> str:
        return field_keyword(self.instruction)

    @property
    def switches(self) -> List[str]:
        return [t for t in _tokenize(self.instruction) if is_switch(t)]

    @property
    def cached_text(self) -> str:
        texts: List[str] = []
        for run in self.result_runs:
            for node in run.iter(_T, _DEL_TEXT):
                texts.append(node.text or "")
        return "".join(texts)

    @property
    def arguments(self) -> List[str]:
        """The instruction's own arguments: everything after the keyword
        that is neither a switch nor a switch's argument.

        ``INCLUDETEXT "\\\\host\\share\\x.docx" \\* MERGEFORMAT`` has exactly
        one argument, the path -- ``MERGEFORMAT`` belongs to ``\\*``.
        """
        tokens = _tokenize(self.instruction)
        arguments: List[str] = []
        index = 1
        while index < len(tokens):
            token = tokens[index]
            if is_switch(token):
                index += 1
                if switch_takes_argument(token) and index < len(tokens) \
                        and not is_switch(tokens[index]):
                    index += 1
                continue
            arguments.append(token)
            index += 1
        return arguments


def is_switch(token: str) -> bool:
    """``\\p``, ``\\@``, ``\\*`` -- a backslash and one character.

    A UNC path argument (``\\\\server\\share``) also starts with a
    backslash, which is why the length test matters: treating one as a
    switch drops the very path this module exists to find.
    """
    return len(token) == 2 and token.startswith("\\")


def switch_takes_argument(token: str) -> bool:
    """Does this switch consume the token after it?

    ``FILENAME \\p \\* MERGEFORMAT`` has no arguments: ``\\p`` is a flag and
    ``MERGEFORMAT`` belongs to ``\\*``. Skipping two tokens for *every*
    switch swallowed the argument after a flag -- the filename after
    ``\\p``, the anchor after ``\\h``.
    """
    return token.lower() in SWITCHES_WITH_ARGUMENT


def field_keyword(instruction: str) -> str:
    tokens = _tokenize(instruction)
    return tokens[0].upper() if tokens else ""


def _tokenize(instruction: str) -> List[str]:
    """Split an instruction into tokens, honouring double-quoted arguments."""
    tokens: List[str] = []
    current: List[str] = []
    quoted = False
    for char in instruction:
        if char == '"':
            quoted = not quoted
            continue
        if char.isspace() and not quoted:
            if current:
                tokens.append("".join(current))
                current = []
            continue
        current.append(char)
    if current:
        tokens.append("".join(current))
    return tokens


def iter_fields(root) -> List[FieldInstance]:
    """Every field in ``root``, in document order, outermost last.

    A complex field is yielded when its ``end`` is seen, so an inner field
    is yielded before the outer one that contains it. A ``begin`` with no
    ``end`` yields nothing: an unterminated field is not a field, and
    rewriting one would be rewriting a guess.
    """
    fields: List[FieldInstance] = []
    open_fields: List[FieldInstance] = []
    #: Fields begun past MAX_FIELD_DEPTH. They are not tracked, but their
    #: ``end`` still arrives: counting them is what stops that ``end`` from
    #: closing an *outer* field, which used to end every enclosing field
    #: early and leave the rest of the document attributed to nothing.
    suppressed = 0
    for run in root.iter(_R):
        fld_char = run.find(_FLD_CHAR)
        char_type = fld_char.get(_FLD_CHAR_TYPE) if fld_char is not None else None
        if char_type == "begin":
            if not suppressed and len(open_fields) < MAX_FIELD_DEPTH:
                open_fields.append(FieldInstance(
                    kind="complex", instruction="", begin_char=fld_char,
                    depth=len(open_fields),
                ))
            else:
                suppressed += 1
        for pending in open_fields:
            pending.runs.append(run)
        if suppressed:
            # Inside a field too deep to track: the run belongs to the
            # enclosing fields' extents (appended above) and to nothing else.
            if char_type == "end":
                suppressed -= 1
            continue
        if not open_fields:
            continue
        current = open_fields[-1]
        if char_type == "separate":
            current.has_separate = True
        elif char_type == "end":
            open_fields.pop()
            fields.append(current)
            continue
        elif char_type is None:
            # A field inside a tracked deletion carries its instruction in
            # w:delInstrText and its cache in w:delText. Reading only the
            # undeleted spellings left such a field with an empty
            # instruction, so it had no keyword and no probe matched it --
            # and the cached identity shipped in the output of every preset
            # that retains track changes.
            instr = run.find(_INSTR_TEXT)
            if instr is None:
                instr = run.find(_DEL_INSTR_TEXT)
            if instr is not None:
                current.instruction += instr.text or ""
                current.instr_nodes.append(instr)
            elif current.has_separate:
                current.result_runs.append(run)
    for element in root.iter(_FLD_SIMPLE):
        fields.append(FieldInstance(
            kind="simple",
            instruction=element.get(_INSTR) or "",
            element=element,
            result_runs=list(element.findall(_R)),
            has_separate=True,
        ))
    return fields


def set_instruction(instance: FieldInstance, instruction: str) -> bool:
    """Rewrite a field's instruction in place.

    A complex field's instruction is spread over however many
    ``w:instrText`` runs Word happened to split it into; the whole new
    instruction goes into the first one and the rest are emptied, which is
    valid (Word concatenates them) and avoids inventing a run layout.
    """
    if instance.kind == "simple":
        if instance.element is None or instance.element.get(_INSTR) == instruction:
            return False
        instance.element.set(_INSTR, instruction)
        return True
    if not instance.instr_nodes:
        return False
    changed = False
    for index, node in enumerate(instance.instr_nodes):
        wanted = instruction if index == 0 else ""
        if (node.text or "") != wanted:
            node.text = wanted
            changed = True
        if wanted != wanted.strip():
            node.set(_XML_SPACE, "preserve")
    return changed


def strip_hyperlink_target(instruction: str) -> str:
    """Drop a ``HYPERLINK`` instruction's URL, keeping its switches.

    ``HYPERLINK "https://host/doc#x" \\l "_Toc1" \\o "tip"`` becomes
    ``HYPERLINK \\l "_Toc1"``: the in-document anchor still works, the
    external address and the tooltip text do not survive.
    """
    tokens = _tokenize(instruction)
    if not tokens or tokens[0].upper() != "HYPERLINK":
        return instruction
    rebuilt: List[str] = ["HYPERLINK"]
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if is_switch(token):
            switch = token.lower()
            index += 1
            has_argument = index < len(tokens) and not is_switch(tokens[index])
            if switch == "\\l" and has_argument:
                rebuilt.extend([token, f'"{tokens[index]}"'])
                index += 1
            elif switch in ("\\o", "\\t") and has_argument:
                # \o is the tooltip and \t the target frame: both are dropped
                # with their argument rather than kept with a dangling one.
                index += 1
            elif switch_takes_argument(token) and has_argument:
                # Any other switch that takes an argument keeps it. Emitting
                # the switch alone and letting the argument fall through to
                # the address branch below produced a dangling switch and
                # silently dropped whatever it governed.
                rebuilt.extend([token, _requote(tokens[index])])
                index += 1
            else:
                rebuilt.append(token)
            continue
        index += 1  # the address itself
    return " " + " ".join(rebuilt) + " "


def _requote(token: str) -> str:
    """Re-quote a token only if it needs quoting to survive tokenizing."""
    return f'"{token}"' if (not token or any(c.isspace() for c in token)) else token


def _new_run(text: str, template: Optional[Any], *, deleted: bool = False):
    """One plain run. ``deleted`` emits ``w:delText``, which is the only
    text element a run inside a ``w:del`` may carry."""
    from lxml import etree

    run = etree.Element(_R)
    if template is not None:
        rpr = template.find(_RPR)
        if rpr is not None:
            import copy

            run.append(copy.deepcopy(rpr))
    node = etree.SubElement(run, _DEL_TEXT if deleted else _T)
    node.text = text
    if text != text.strip():
        node.set(_XML_SPACE, "preserve")
    return run


def replace_field_with_text(instance: FieldInstance, text: str) -> bool:
    """Replace a whole field -- code and cache -- with one plain run.

    The run keeps the first cached run's formatting, so replacing a field
    does not change how the paragraph looks. ``text`` may be empty, which
    leaves an empty run rather than nothing: a paragraph that loses its only
    run renders differently in Word.
    """
    template = instance.result_runs[0] if instance.result_runs else None
    if instance.kind == "simple":
        element = instance.element
        parent = element.getparent() if element is not None else None
        if parent is None:
            return False
        parent.insert(
            parent.index(element),
            _new_run(text, template, deleted=parent.tag in _DELETED_TEXT_CONTAINERS),
        )
        parent.remove(element)
        return True

    runs = [run for run in instance.runs if run.getparent() is not None]
    if not runs:
        return False
    first = runs[0]
    parent = first.getparent()
    parent.insert(
        parent.index(first),
        _new_run(text, template, deleted=parent.tag in _DELETED_TEXT_CONTAINERS),
    )
    for run in runs:
        run_parent = run.getparent()
        if run_parent is not None:
            run_parent.remove(run)
    return True


def clear_field_cache(instance: FieldInstance) -> bool:
    """Empty a field's cached result and mark it dirty.

    ``w:dirty`` tells Word to recompute the field the next time the
    document is opened, so an emptied ``DATE`` or ``NUMPAGES`` comes back
    as the reader's own value rather than staying visibly blank.
    """
    changed = False
    for run in instance.result_runs:
        for node in run.iter(_T, _DEL_TEXT):
            if node.text:
                node.text = ""
                changed = True
    target = instance.element if instance.kind == "simple" else instance.begin_char
    if target is not None and target.get(_DIRTY) != "true":
        target.set(_DIRTY, "true")
        changed = True
    return changed
