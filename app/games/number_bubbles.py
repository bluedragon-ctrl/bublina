"""Number bubbles: pop the bubble with the right answer.

A problem sits at the top of the window (7 + 5 = ?) and a few number bubbles
float under it. The right one pops and the next problem comes; a wrong one
costs one of the child's bubbles (lives) and the child tries again. A round is
ten problems.

Ten levels go from counting to multiplication and division within 100, roughly
in the order Czech primary schools teach them. The server makes the problems
(so the maths is always right) and the wrong answers: near misses that a child
really makes (one off, a ten off, a neighbour in the times table), so a mistake
says something. Claude only picks the level (and, for × and :, a table to drill);
the result suggests the next level.
"""
from __future__ import annotations

import random

from ..config import Settings
from .base import LOST, PLAYING, WON, Game, GameError, next_level

ROUND = 10         # problems in a round
LIVES = 5          # the child's bubbles

# Level id -> what it is, for Claude (in the tool and the result note).
LEVELS = {
    "count_10": "counting up to 10 things (no digits)",
    "add_10": "addition, results up to 10",
    "addsub_10": "+ and − within 10",
    "addsub_20": "+ and − within 20, mostly crossing ten",
    "tens_100": "whole tens, and tens with ones, within 100",
    "addsub_100": "+ and − within 100, with carrying",
    "times_easy": "times tables of 2, 3, 4, 5 and 10",
    "times_all": "the whole small times table (2–10)",
    "divide": "division within the times table",
    "muldiv_mix": "× and : mixed",
}
LEVEL_IDS = tuple(LEVELS)
TABLE_LEVELS = ("times_easy", "times_all", "divide", "muldiv_mix")  # take a "table"
EASY_TABLES = (2, 3, 4, 5, 10)
THINGS = ("duck", "apple", "star", "fish", "flower", "ladybird")  # the page draws them
MOST = 100


def choices_for(level: str) -> int:
    """How many bubbles float: four for the youngest, five later."""
    return 4 if LEVEL_IDS.index(level) <= LEVEL_IDS.index("addsub_20") else 5


def _problem(level: str, table: int | None, rng: random.Random) -> dict:
    """One problem: {"op", "a", "b", "answer"} or, for counting, {"op": "count", ...}."""
    r = rng.randint
    if level == "count_10":
        n = r(1, 10)
        return {"op": "count", "a": n, "b": 0, "answer": n, "thing": rng.choice(THINGS)}
    if level == "add_10":
        a = r(1, 9)
        b = r(1, 10 - a)
        return {"op": "+", "a": a, "b": b, "answer": a + b}
    if level == "addsub_10":
        if rng.random() < .5:
            return _problem("add_10", table, rng)
        a = r(2, 10)
        b = r(1, a)
        return {"op": "-", "a": a, "b": b, "answer": a - b}
    if level == "addsub_20":
        crossing = rng.random() < .7
        if rng.random() < .5:                       # 8 + 7, or 12 + 5
            if crossing:
                a = r(2, 9)
                b = r(11 - a, 9)
            else:
                a = r(11, 18)
                b = r(1, 19 - a)
            return {"op": "+", "a": a, "b": b, "answer": a + b}
        if crossing:                                # 15 − 9, or 17 − 3
            a = r(11, 18)
            b = r(a - 9, 9)
        else:
            a = r(11, 19)
            b = r(1, a - 10)
        return {"op": "-", "a": a, "b": b, "answer": a - b}
    if level == "tens_100":
        kind = rng.choice(("tens+", "tens-", "ones+", "ones-", "tens-ones"))
        if kind == "tens+":                         # 40 + 30
            a = 10 * r(1, 9)
            b = 10 * r(1, 10 - a // 10)
            return {"op": "+", "a": a, "b": b, "answer": a + b}
        if kind == "tens-":                         # 90 − 50
            a = 10 * r(2, 10)
            b = 10 * r(1, a // 10 - 1)
            return {"op": "-", "a": a, "b": b, "answer": a - b}
        if kind == "ones+":                         # 30 + 7
            a = 10 * r(1, 9)
            b = r(1, 9)
            return {"op": "+", "a": a, "b": b, "answer": a + b}
        if kind == "ones-":                         # 56 − 6
            a = 10 * r(1, 9) + r(1, 9)
            return {"op": "-", "a": a, "b": a % 10, "answer": a - a % 10}
        a = 10 * r(2, 9) + r(1, 9)                  # 56 − 20
        b = 10 * r(1, a // 10 - 1)
        return {"op": "-", "a": a, "b": b, "answer": a - b}
    if level == "addsub_100":
        while True:
            if rng.random() < .5:                   # 47 + 28: the ones carry
                a, b = r(11, 89), r(11, 89)
                if a % 10 and b % 10 and a % 10 + b % 10 >= 10 and a + b <= MOST:
                    return {"op": "+", "a": a, "b": b, "answer": a + b}
            else:                                   # 83 − 39: borrow a ten
                a, b = r(21, 99), r(11, 89)
                if a % 10 < b % 10 and b < a:
                    return {"op": "-", "a": a, "b": b, "answer": a - b}
    if level in ("times_easy", "times_all"):
        t = table or rng.choice(EASY_TABLES if level == "times_easy" else range(2, 11))
        n = r(1, 10)
        a, b = (t, n) if rng.random() < .5 else (n, t)
        return {"op": "*", "a": a, "b": b, "answer": a * b, "table": t}
    if level == "divide":
        t = table or r(2, 10)
        n = r(1, 10)
        return {"op": "/", "a": t * n, "b": t, "answer": n, "table": t}
    if level == "muldiv_mix":
        return _problem("times_all" if rng.random() < .5 else "divide", table, rng)
    raise GameError("unknown level")


def _wrong_answers(p: dict, level: str, rng: random.Random) -> list[int]:
    """Near misses for problem ``p``, best first, all different from the answer."""
    a, b, ans, op = p["a"], p["b"], p["answer"], p["op"]
    near: list[int] = []
    if op == "count":
        near = [ans + 1, ans - 1, ans + 2, ans - 2]
    elif op in "+-":
        if level in ("tens_100", "addsub_100"):     # a ten off: forgot to carry or borrow
            near = [ans - 10, ans + 10]
        near += [ans + 1, ans - 1, ans + 2, ans - 2]
    elif op == "*":
        near = [a * (b + 1), a * (b - 1), (a + 1) * b, (a - 1) * b]
        if ans >= 10 and ans % 10 and ans % 10 != ans // 10 and ans < 100:
            near.insert(1, (ans % 10) * 10 + ans // 10)   # 56 -> 65
        near += [ans + 1, ans - 1]
    else:                                           # 56 : 7
        near = [ans + 1, ans - 1, ans + 2, ans - 2]
    low = 1 if op == "count" else 0
    good: list[int] = []
    for n in near:
        if n != ans and low <= n <= MOST and n not in good:
            good.append(n)
    want = choices_for(level) - 1
    # Shuffle the best few a little, so the first wrong answer isn't always "one more".
    picked = good[:want + 1]
    rng.shuffle(picked)
    picked = picked[:want]
    spread = 3
    while len(picked) < want:                       # top up with anything close
        n = ans + rng.choice((-1, 1)) * rng.randint(1, spread)
        if n != ans and low <= n <= MOST and n not in picked:
            picked.append(n)
        spread += 1
    return picked


def say(p: dict) -> str:
    """The problem as text, for Claude: '7 × 8', '56 : 7', 'counting 4 ducks'."""
    if p["op"] == "count":
        return f"counting {p['a']} {p['thing']}{'' if p['a'] == 1 else 's'}"
    sign = {"+": "+", "-": "−", "*": "×", "/": ":"}[p["op"]]
    return f"{p['a']} {sign} {p['b']}"


class NumberBubbles(Game):
    kind = "number_bubbles"
    title = "number bubbles game"

    def __init__(self, level="add_10", table=None, rng: random.Random | None = None):
        self.level = level if level in LEVELS else "add_10"
        self.table = table if self.level in TABLE_LEVELS and _table_ok(self.level, table) else None
        self.rng = rng or random.Random()
        self.problems: list[dict] = []
        seen: set[str] = set()
        for _ in range(500):                        # ten different problems if there are
            p = _problem(self.level, self.table, self.rng)    # that many (a drilled table
            key = say(p)                                      # has only twenty or so)
            if key in seen or (self.problems and key == say(self.problems[-1])):
                continue
            seen.add(key)
            self._add(p)
            if len(self.problems) == ROUND:
                break
        while len(self.problems) < ROUND:
            self._add(_problem(self.level, self.table, self.rng))
        self.index = 0                # the problem on the board
        self.tried: list[int] = []    # wrong bubbles popped on this problem
        self.right = 0                # problems right the first time
        self.mistakes: list[str] = []
        self.lives = LIVES
        self.last: dict = {}
        self.status = PLAYING

    def _add(self, p: dict) -> None:
        wrong = _wrong_answers(p, self.level, self.rng)
        p["choices"] = self.rng.sample([p["answer"], *wrong], len(wrong) + 1)
        self.problems.append(p)

    # ------------------------------------------------ Claude's side

    @classmethod
    def enabled(cls, settings: Settings) -> bool:
        return settings.number_bubbles_enabled

    @classmethod
    def tool(cls, settings: Settings) -> dict:
        ladder = "; ".join(f"{k}: {v}" for k, v in LEVELS.items())
        return {
            "description": (
                "Opens a maths game on the child's screen: a problem at the top and number "
                "bubbles under it; the child pops the bubble with the right answer. "
                f"{ROUND} problems in a round, {LIVES} bubbles as lives (a wrong answer pops "
                "one). The child plays alone. Use it when the child wants to practise counting, "
                "adding, subtracting, the times tables or dividing, or play a number game. "
                f"Levels from easiest: {ladder}. Pick by the child's age or school year if you "
                "know it (preschool count_10, 1st year add_10 to addsub_20, 2nd year tens_100, "
                "addsub_100 and times_easy, 3rd year times_all, divide, muldiv_mix); otherwise "
                "start at add_10. The note at the end suggests the next level."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "level": {"type": "string", "enum": list(LEVEL_IDS)},
                    "table": {"type": "integer", "minimum": 2, "maximum": 10,
                              "description": "Only to drill one times table, e.g. 7 for "
                                             "'let's practise the 7 times table' or 'dividing "
                                             "by 7'. For levels " + ", ".join(TABLE_LEVELS)
                                             + " (times_easy: 2, 3, 4, 5 or 10). Leave it "
                                             "out for a mix."},
                },
                "required": ["level"],
            },
        }

    @classmethod
    def start(cls, tool_input: dict, settings: Settings) -> "NumberBubbles":
        level, table = tool_input.get("level"), tool_input.get("table")
        if level not in LEVELS:
            raise GameError("unknown level; use one of " + ", ".join(LEVEL_IDS))
        if table is not None and not (level in TABLE_LEVELS and _table_ok(level, table)):
            raise GameError("table works only with " + ", ".join(TABLE_LEVELS)
                            + " (2–10; times_easy: 2, 3, 4, 5 or 10); leave it out otherwise")
        return cls(level, table)

    @classmethod
    def from_menu(cls, options: dict, language: str, settings: Settings) -> "NumberBubbles":
        return cls(options.get("level"))

    def shown_input(self) -> dict:
        return {"level": self.level, **({"table": self.table} if self.table else {})}

    def started(self) -> str:
        table = f", the {self.table} times table" if self.table else ""
        return (f"The number bubbles window opens on the child's screen after you speak: "
                f"{ROUND} problems, level {self.level} ({LEVELS[self.level]}{table}). The "
                "child plays alone; you'll get a note with the result when it closes.")

    def suggestion(self) -> str | None:
        if self.status == PLAYING:
            return None
        return next_level(LEVEL_IDS, self.level,
                          up=self.status == WON and len(self.mistakes) <= 1,
                          down=self.status == LOST or len(self.mistakes) >= 3)

    def result(self) -> str:
        what = f"level {self.level} ({LEVELS[self.level]}"
        what += f", the {self.table} times table)" if self.table else ")"
        slips = f"; mistakes: {', '.join(self.mistakes)}" if self.mistakes else ""
        if self.status == WON:
            text = (f"{what}: the child solved all {ROUND} problems, {self.right} right the "
                    f"first time{slips}")
        elif self.status == LOST:
            text = (f"{what}: the child ran out of the {LIVES} bubbles at problem "
                    f"{self.index + 1} of {ROUND}{slips}")
        else:
            text = (f"{what}: the child stopped after {self.index} of {ROUND} problems, "
                    f"{self.right} right the first time{slips}")
        nxt = self.suggestion()
        if nxt:
            text += f". Suggest next level: {nxt} ({LEVELS[nxt]})"
        return text

    # ------------------------------------------------ the page's side

    def move(self, data: dict) -> None:
        if self.finished:
            raise GameError("the game is over")
        problem, answer = data.get("problem"), data.get("answer")
        if problem != self.index:                   # a double tap meant for the last problem
            self.last = {"stale": True}
            return
        p = self.problems[self.index]
        if isinstance(answer, bool) or answer not in p["choices"]:
            raise GameError("pick a bubble")
        if answer in self.tried:
            self.last = {"stale": True}
            return
        if answer != p["answer"]:
            if not self.tried:
                self.mistakes.append(f"{say(p)} (chose {answer})")
            self.tried.append(answer)
            self.lives -= 1
            self.last = {"wrong": answer}
            if self.lives <= 0:
                self.status = LOST
            return
        if not self.tried:
            self.right += 1
        self.last = {"right": answer, "solved": _public(p, with_answer=True)}
        self.tried = []
        self.index += 1
        if self.index >= ROUND:
            self.status = WON

    def state(self) -> dict:
        on_board = self.problems[min(self.index, ROUND - 1)]
        done = self.finished
        return {
            "level": self.level, "table": self.table, "levels": list(LEVEL_IDS),
            "problem": None if self.status == WON else _public(on_board, with_answer=done),
            "index": self.index, "total": ROUND, "tried": list(self.tried),
            "right": self.right, "lives": self.lives, "max_lives": LIVES,
            "last": dict(self.last), "next_level": self.suggestion(),
        }


def _table_ok(level: str, table) -> bool:
    if isinstance(table, bool) or not isinstance(table, int):
        return False
    return table in EASY_TABLES if level == "times_easy" else 2 <= table <= 10


def _public(p: dict, *, with_answer: bool) -> dict:
    """The problem as the page sees it: no answer while it is being played."""
    out = {"op": p["op"], "a": p["a"], "b": p["b"], "choices": list(p["choices"])}
    if "thing" in p:
        out["thing"] = p["thing"]
    if with_answer:
        out["answer"] = p["answer"]
    return out


__all__ = ["LEVELS", "LEVEL_IDS", "LIVES", "NumberBubbles", "ROUND", "say"]
