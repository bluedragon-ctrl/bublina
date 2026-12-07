"""The drawing board: Claude's pictures, cleaned, and the picture on the screen.

Claude writes a small SVG as a tool's input. It is never shown as it is: it is
parsed and a fresh SVG is built from allowed shapes and attributes only, so no
scripts, links, styles or outside files can get through (``clean_svg``).

Each conversation keeps the picture on the child's screen on a ``Canvas``,
with a short id on every shape (``s1``, ``s2``, ...). Claude sees it again
with those ids and can change it bit by bit (``Canvas.edit``): remove shapes,
change their attributes or add new ones, without drawing it all again. The
child can undo a drawing or a change (``Canvas.undo``); Claude is told.
"""
from __future__ import annotations

import copy
import re
import threading
import xml.etree.ElementTree as ET
from dataclasses import dataclass


class PictureError(Exception):
    """A picture or a change to it can't be used. The message goes back to Claude."""



PICTURE_SIZE = 100                 # the canvas is viewBox 0 0 100 100
MAX_SVG_CHARS = 8000               # the defaults; a persona may allow more (Limits)
MAX_PICTURE_ELEMENTS = 80
MAX_PICTURE_DEPTH = 4              # nested <g> groups
MAX_PATH_COMMANDS = 200
MAX_TITLE_CHARS = 60

_SVG_NS = "{http://www.w3.org/2000/svg}"
_SHAPES = {"g", "circle", "ellipse", "rect", "line", "polyline", "polygon", "path"}
_NUMBER = re.compile(r"-?(\d+(\.\d*)?|\.\d+)")
_NUMBER_ATTRS = {"cx", "cy", "r", "rx", "ry", "x", "y", "width", "height", "x1", "y1", "x2",
                 "y2", "stroke-width", "opacity", "fill-opacity", "stroke-opacity"}
_COLOR = re.compile(r"none|[a-z]{3,20}|#[0-9a-f]{3}|#[0-9a-f]{6}")
_ENUM_ATTRS = {"stroke-linecap": {"butt", "round", "square"},
               "stroke-linejoin": {"miter", "round", "bevel"},
               "fill-rule": {"nonzero", "evenodd"}}
_POINTS = re.compile(r"[\d.,\s-]{3,2000}")
_PATH = re.compile(r"[MmLlHhVvCcSsQqTtAaZz\d.,\s-]{2,3000}")
_PATH_COMMAND = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]")
_TRANSFORM = re.compile(r"\s*((translate|rotate|scale)\(\s*-?[\d.]+(\s*[,\s]\s*-?[\d.]+){0,2}\s*\)\s*){1,3}")
NUMBER_LIMIT = 1000                # no coordinate far outside the canvas

# Claude sees the picture again for this many turns after it last drew or
# changed it; after that the child has moved on and it only costs tokens.
CANVAS_TURNS = 6
MAX_EDIT_ITEMS = 40         # ids to remove, shapes to change, groups of shapes to add
EXTRA_TOKENS = 2400         # reply budget added while the drawing tool is offered
UNDO_STEPS = 20             # earlier pictures kept for the undo button


@dataclass(frozen=True)
class Limits:
    """How big a picture may be. A persona can allow more ("drawing" in persona.json)."""
    max_shapes: int = MAX_PICTURE_ELEMENTS
    max_svg_chars: int = MAX_SVG_CHARS
    extra_tokens: int = EXTRA_TOKENS    # reply budget for one picture
    keep_turns: int = CANVAS_TURNS      # turns Claude keeps seeing the picture


DEFAULT_LIMITS = Limits()
# What a persona may set at most: bigger pictures make the turn slow and the
# picture shown to Claude on every turn long.
LIMIT_RANGES = {"max_shapes": (10, 400), "max_svg_chars": (1000, 60000),
                "extra_tokens": (500, 16000), "keep_turns": (1, 30)}


# The two examples in the tool description. Claude copies their style more than
# it follows the rules, so they show the layers we want: outlines, features,
# patterns, light and a bit of setting. A test checks that they pass clean_svg.
EXAMPLE_CAT = (
    '<svg viewBox="0 0 100 100">'
    '<ellipse cx="50" cy="91" rx="36" ry="4" fill="#9c9"/>'
    '<path d="M68 84 q24 -2 18 -28 q-1 -5 -6 -2 q3 18 -14 22 z" fill="orange" stroke="#333" stroke-width="2" stroke-linejoin="round"/>'
    '<ellipse cx="50" cy="68" rx="22" ry="21" fill="orange" stroke="#333" stroke-width="2"/>'
    '<ellipse cx="50" cy="73" rx="12" ry="14" fill="#fed"/>'
    '<path d="M29 64 h6 M28 71 h6 M71 64 h-6 M72 71 h-6" stroke="chocolate" stroke-width="2" stroke-linecap="round"/>'
    '<ellipse cx="40" cy="87" rx="8" ry="5" fill="orange" stroke="#333" stroke-width="2"/>'
    '<ellipse cx="60" cy="87" rx="8" ry="5" fill="orange" stroke="#333" stroke-width="2"/>'
    '<polygon points="30,34 31,9 48,23" fill="orange" stroke="#333" stroke-width="2" stroke-linejoin="round"/>'
    '<polygon points="70,34 69,9 52,23" fill="orange" stroke="#333" stroke-width="2" stroke-linejoin="round"/>'
    '<polygon points="33,28 34,15 43,23" fill="pink"/>'
    '<polygon points="67,28 66,15 57,23" fill="pink"/>'
    '<circle cx="50" cy="37" r="21" fill="orange" stroke="#333" stroke-width="2"/>'
    '<path d="M50 17 v7 M43 18 l2 6 M57 18 l-2 6" stroke="chocolate" stroke-width="2" stroke-linecap="round"/>'
    '<ellipse cx="43" cy="26" rx="7" ry="3" fill="white" opacity=".35"/>'
    '<ellipse cx="42" cy="35" rx="5" ry="6" fill="white" stroke="#333" stroke-width="1"/>'
    '<ellipse cx="58" cy="35" rx="5" ry="6" fill="white" stroke="#333" stroke-width="1"/>'
    '<ellipse cx="42" cy="36" rx="2" ry="4"/>'
    '<ellipse cx="58" cy="36" rx="2" ry="4"/>'
    '<circle cx="43" cy="34" r="1" fill="white"/>'
    '<circle cx="59" cy="34" r="1" fill="white"/>'
    '<circle cx="35" cy="45" r="3" fill="hotpink" opacity=".4"/>'
    '<circle cx="65" cy="45" r="3" fill="hotpink" opacity=".4"/>'
    '<polygon points="47,43 53,43 50,46" fill="pink" stroke="#333" stroke-width="1" stroke-linejoin="round"/>'
    '<path d="M50 46 q-2 4 -6 2 M50 46 q2 4 6 2 M36 44 l-12 -2 M36 47 l-11 3 M64 44 l12 -2 M64 47 l11 3" fill="none" stroke="#333" stroke-width="1" stroke-linecap="round"/>'
    '</svg>'
)
EXAMPLE_HOUSE = (
    '<svg viewBox="0 0 100 100">'
    '<circle cx="14" cy="14" r="8" fill="gold" stroke="#333" stroke-width="2"/>'
    '<path d="M68 18 q-4 -4 0 -8 q4 -4 0 -8" fill="none" stroke="gray" stroke-width="2" stroke-linecap="round"/>'
    '<rect x="64" y="20" width="8" height="18" fill="firebrick" stroke="#333" stroke-width="2"/>'
    '<path d="M2 86 q48 -8 96 0 v12 h-96 z" fill="yellowgreen" stroke="#333" stroke-width="2"/>'
    '<rect x="24" y="46" width="52" height="38" fill="#fd8" stroke="#333" stroke-width="2"/>'
    '<path d="M28 52 h6 M64 70 h7 M29 78 h6 M66 50 h6" stroke="#c94" stroke-width="1" stroke-linecap="round"/>'
    '<polygon points="16,48 50,16 84,48" fill="red" stroke="#333" stroke-width="2" stroke-linejoin="round"/>'
    '<path d="M30 39 h40 M40 29 h20" stroke="darkred" stroke-width="1"/>'
    '<rect x="44" y="62" width="12" height="22" fill="sienna" stroke="#333" stroke-width="2"/>'
    '<circle cx="53" cy="74" r="1.5" fill="gold"/>'
    '<polygon points="44,84 56,84 60,96 40,96" fill="tan" stroke="#333" stroke-width="1"/>'
    '<rect x="29" y="54" width="11" height="11" fill="skyblue" stroke="#333" stroke-width="2"/>'
    '<rect x="60" y="54" width="11" height="11" fill="skyblue" stroke="#333" stroke-width="2"/>'
    '<path d="M34.5 54 v11 M29 59.5 h11 M65.5 54 v11 M60 59.5 h11" stroke="#333" stroke-width="1"/>'
    '<polygon points="30,56 33,55 30,58" fill="white" opacity=".7"/>'
    '<polygon points="61,56 64,55 61,58" fill="white" opacity=".7"/>'
    '<circle cx="15" cy="80" r="9" fill="green" stroke="#333" stroke-width="2"/>'
    '<circle cx="86" cy="80" r="8" fill="green" stroke="#333" stroke-width="2"/>'
    '<circle cx="12" cy="77" r="2" fill="pink"/>'
    '<circle cx="18" cy="82" r="2" fill="pink"/>'
    '<circle cx="84" cy="77" r="2" fill="yellow"/>'
    '<circle cx="89" cy="82" r="2" fill="yellow"/>'
    '</svg>'
)


def _clean_attr(name: str, value: str) -> str | None:
    """The attribute's value if it is allowed, else None (dropped)."""
    value = " ".join(value.split())
    if name in _NUMBER_ATTRS:
        if _NUMBER.fullmatch(value) and abs(float(value)) <= NUMBER_LIMIT:
            return value
        return None
    if name in ("fill", "stroke"):
        value = value.lower()
        return value if _COLOR.fullmatch(value) else None
    if name in _ENUM_ATTRS:
        return value if value in _ENUM_ATTRS[name] else None
    if name == "points":
        return value if _POINTS.fullmatch(value) else None
    if name == "d":
        if not _PATH.fullmatch(value) or len(_PATH_COMMAND.findall(value)) > MAX_PATH_COMMANDS:
            return None
        return value
    if name == "transform":
        return value if _TRANSFORM.fullmatch(value) else None
    return None  # everything else: style, href, on..., class, id, ...




def _parse(svg: str, max_chars: int = MAX_SVG_CHARS) -> ET.Element:
    svg = str(svg or "").strip()
    if not svg:
        raise PictureError("empty picture")
    if len(svg) > max_chars:
        raise PictureError(f"picture too big: keep it under {max_chars} characters")
    if "<!" in svg:  # DOCTYPE, ENTITY, CDATA: never needed for a drawing
        raise PictureError("picture must not contain <! declarations")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise PictureError(f"picture is not valid SVG: {exc}") from None
    if root.tag.removeprefix(_SVG_NS) != "svg":
        raise PictureError("picture must start with <svg>")
    return root


def _clean_children(element: ET.Element, depth: int = 0) -> list[ET.Element]:
    """New elements rebuilt from ``element``'s allowed children (and theirs)."""
    out = []
    for child in element:
        tag = child.tag.removeprefix(_SVG_NS) if isinstance(child.tag, str) else ""
        if tag not in _SHAPES:
            continue  # text, image, script, foreignObject, ...: dropped with children
        clean = ET.Element(tag)
        for name, value in child.attrib.items():
            if (value := _clean_attr(name, value)) is not None:
                clean.set(name, value)
        if tag == "g":
            if depth >= MAX_PICTURE_DEPTH:
                raise PictureError("picture has too many nested groups")
            clean.extend(_clean_children(child, depth + 1))
        out.append(clean)
    return out


def _count(elements) -> int:
    return sum(1 + _count(list(el)) for el in elements)


def _has_shape(elements) -> bool:
    return any(el.tag != "g" or _has_shape(list(el)) for el in elements)


def _check(elements: list[ET.Element], max_shapes: int = MAX_PICTURE_ELEMENTS) -> None:
    if _count(elements) > max_shapes:
        raise PictureError(f"picture too detailed: at most {max_shapes} shapes")
    if not _has_shape(elements):
        raise PictureError("picture has no shapes")


def _text(element: ET.Element, ids: bool) -> str:
    attrs = [(k, v) for k, v in element.attrib.items() if k != "id"]
    if ids and "id" in element.attrib:
        attrs.insert(0, ("id", element.attrib["id"]))
    head = element.tag + "".join(f' {k}="{v}"' for k, v in attrs)
    if element.tag == "g":
        return f"<{head}>{''.join(_text(c, ids) for c in element)}</g>"
    return f"<{head}/>"


def _svg(elements, ids: bool = False) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {PICTURE_SIZE} '
            f'{PICTURE_SIZE}">{"".join(_text(el, ids) for el in elements)}</svg>')


def clean_svg(svg: str, limits: Limits = DEFAULT_LIMITS) -> str:
    """Rebuild ``svg`` from allowed shapes only. Raises PictureError if nothing usable is left."""
    elements = _clean_children(_parse(svg, limits.max_svg_chars))
    _check(elements, limits.max_shapes)
    return _svg(elements)


# ---------------------------------------------------------------- the canvas

def _as_list(value) -> list:
    if value is None or value == "":
        return []
    return value if isinstance(value, list) else [value]


class Canvas:
    """The picture on one conversation's screen, with an id on every shape.

    Changes are all-or-nothing: an edit that fails leaves the picture as it was.
    ``limits`` are the persona's (set for every turn, see pipeline.think_full).
    """

    def __init__(self, limits: Limits = DEFAULT_LIMITS) -> None:
        self.limits = limits
        self.title = ""
        self.shapes: list[ET.Element] = []  # cleaned, each element with an "id"
        self.next_id = 1
        self.idle = 0                       # turns since it was last drawn or changed
        self.history: list[tuple] = []      # (title, shapes) before each drawing or change
        self.undone = 0                     # undos since Claude last saw the picture
        self._lock = threading.Lock()

    # -- state

    @property
    def empty(self) -> bool:
        return not self.shapes

    def snapshot(self) -> tuple:
        with self._lock:
            return copy.deepcopy((self.title, self.shapes, self.next_id, self.idle,
                                  self.history, self.undone))

    def restore(self, snapshot: tuple) -> None:
        with self._lock:
            (self.title, self.shapes, self.next_id, self.idle, self.history,
             self.undone) = copy.deepcopy(snapshot)

    def _remember(self) -> None:
        """Keep the picture as it is now for the undo button (lock held)."""
        self.history.append((self.title, self.shapes))
        del self.history[:-UNDO_STEPS]

    def for_page(self) -> dict:
        """The picture for the page's easel: SVG (None when empty), title, undo."""
        with self._lock:
            return {"picture": _svg(self.shapes) if self.shapes else None,
                    "title": self.title, "can_undo": bool(self.history)}

    def undo(self) -> dict:
        """The child pressed undo: back to the picture before the last drawing or
        change. Claude is told on its next turn. Raises PictureError when there
        is nothing to undo."""
        with self._lock:
            if not self.history:
                raise PictureError("nothing to undo")
            self.title, self.shapes = self.history.pop()
            self.idle, self.undone = 0, self.undone + 1
            # next_id never goes back: an id Claude has seen keeps meaning one shape.
        return self.for_page()

    def svg(self, ids: bool = False) -> str:
        with self._lock:
            return _svg(self.shapes, ids)

    def turn_done(self, used: bool) -> None:
        """One more turn went by; ``used`` when it drew or changed the picture."""
        with self._lock:
            self.idle = 0 if used else self.idle + 1
            self.undone = 0  # Claude has seen it

    def for_claude(self) -> str | None:
        """The note about the picture for Claude's prompt (None: nothing to show)."""
        with self._lock:
            undo = ""
            if self.undone:
                times = "once" if self.undone == 1 else f"{self.undone} times"
                undo = (f"The child pressed the undo button {times}, so your last "
                        f"{'change is' if self.undone == 1 else 'changes are'} gone. ")
            if not self.shapes:
                return (undo + "The screen is empty now.") if undo else None
            if self.idle >= self.limits.keep_turns:
                return None
            title = self.title if self.title and self.title != "?" else "a guessing game"
            return (undo + "The picture on the child's screen now (" + title + "), with an "
                    "id on every shape. To change it, use edit_picture with these ids; for a "
                    "different picture, use draw_picture.\n" + _svg(self.shapes, ids=True))

    def _number(self, elements) -> list[str]:
        """Give every element (nested ones too) a new id; the top-level ids."""
        top = []
        for el in elements:
            el.attrib.pop("id", None)
            el.attrib = {"id": f"s{self.next_id}", **el.attrib}
            self.next_id += 1
            top.append(el.attrib["id"])
            self._number(list(el))
        return top

    # -- changes

    def draw(self, svg: str, title: str) -> str:
        """Replace the picture. Returns the cleaned SVG for the page."""
        elements = _clean_children(_parse(svg, self.limits.max_svg_chars))
        _check(elements, self.limits.max_shapes)
        with self._lock:
            self._remember()
            # Ids go on from the last picture's: undo can bring that one back.
            self.title, self.shapes, self.idle = title, elements, 0
            self._number(elements)
            return _svg(self.shapes)

    def edit(self, change: dict) -> tuple[str, dict, list[str]]:
        """Apply Claude's ``edit_picture`` input: ``remove`` (ids), ``change``
        (``{"id": ..., attribute: value}``; an empty value drops the attribute)
        and ``add`` (``{"shapes": svg, "behind": id}``), in that order.

        Returns the cleaned SVG for the page, what was done (for the tool card
        and the log) and the ids of the new top-level shapes.
        """
        with self._lock:
            if not self.shapes:
                raise PictureError("there is no picture on the screen: use draw_picture")
            shapes = copy.deepcopy(self.shapes)
            next_id = self.next_id
            removes = [str(i).strip() for i in _as_list(change.get("remove"))]
            changes = _as_list(change.get("change"))
            adds = _as_list(change.get("add"))
            if len(removes) + len(changes) + len(adds) > MAX_EDIT_ITEMS:
                raise PictureError(f"too many changes at once: at most {MAX_EDIT_ITEMS}")
            if not (removes or changes or adds):
                raise PictureError("nothing to change: give remove, change or add")

            # A parent for every element, so any shape can be found and removed.
            def parents() -> dict[str, tuple[list, ET.Element | None]]:
                found = {}

                def walk(children: list[ET.Element], parent):
                    for el in children:
                        found[el.get("id")] = (children, parent)
                        walk(list(el), el)
                walk(shapes, None)
                return found

            def find(shape_id: str):
                where = parents().get(shape_id)
                if where is None:
                    raise PictureError(f"no shape with id {shape_id!r} in the picture")
                siblings, parent = where
                element = next(el for el in siblings if el.get("id") == shape_id)
                return element, siblings, parent

            def detach(element, siblings, parent) -> None:
                if parent is None:
                    shapes.remove(element)
                else:
                    parent.remove(element)

            for shape_id in removes:
                detach(*find(shape_id))

            changed = []
            for item in changes:
                if not isinstance(item, dict) or not str(item.get("id", "")).strip():
                    raise PictureError('each change needs an "id" and the attributes to change')
                shape_id = str(item["id"]).strip()
                element = find(shape_id)[0]
                for name, value in item.items():
                    if name == "id":
                        continue
                    if value is None or str(value).strip() == "":
                        element.attrib.pop(name, None)
                    elif (clean := _clean_attr(name, str(value))) is not None:
                        element.set(name, clean)
                    else:
                        raise PictureError(f"{shape_id}: {name}={str(value)[:40]!r} is not allowed")
                changed.append(shape_id)

            added: list[str] = []
            for item in adds:
                if isinstance(item, str):
                    item = {"shapes": item}
                if not isinstance(item, dict):
                    raise PictureError('each add needs "shapes"')
                svg = str(item.get("shapes", "")).strip()
                if not svg.startswith("<svg"):
                    svg = f"<svg>{svg}</svg>"
                new = _clean_children(_parse(svg, self.limits.max_svg_chars))
                if not _has_shape(new):
                    raise PictureError("nothing to add: no allowed shapes")
                self.next_id, saved = next_id, self.next_id
                try:
                    added += self._number(new)
                    next_id = self.next_id
                finally:
                    self.next_id = saved
                behind = str(item.get("behind") or "").strip()
                if behind:
                    element, _, parent = find(behind)
                    target = shapes if parent is None else parent
                    index = list(target).index(element)
                    for offset, el in enumerate(new):
                        target.insert(index + offset, el)
                else:
                    shapes.extend(new)

            _check(shapes, self.limits.max_shapes)
            title = " ".join(str(change.get("title") or "").split())[:MAX_TITLE_CHARS]
            self._remember()
            self.shapes, self.next_id, self.idle = shapes, next_id, 0
            if title:
                self.title = title
            done = {"title": self.title}
            if removes:
                done["removed"] = removes
            if changed:
                done["changed"] = changed
            if added:
                done["added"] = len(added)
            return _svg(self.shapes), done, added
