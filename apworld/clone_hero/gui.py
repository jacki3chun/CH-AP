"""The tracker panel beside the client's log: the seed's rules, the goal, and a table of songs: each song's full name,
with one tile per check under it, lit up as checks are sent. Drawn with Kivy shapes only (no game art).

Tap a song for what's left on it (and your best play so far) in the log. Locked songs are hidden unless you tap
"Show locked". The table only rebuilds when the songs it shows change; otherwise tiles just change color.

The row model (song_rows, song_details, ...) is plain Python, so it can be tested without Kivy.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import ids, progress

UNLOCKED = (0.85, 0.5, 0.15, 1)    # an unlocked song with checks left
DONE = (0.2, 0.65, 0.3, 1)         # a check sent, or a song with every check sent
MISSING = (0.7, 0.2, 0.2, 1)       # an unlocked song that isn't in the library
GOAL = (0.75, 0.35, 0.75, 1)       # the goal song, unlocked
OFF = (0.22, 0.22, 0.25, 1)
OFF_TEXT = (0.55, 0.55, 0.6, 1)
LIT_TEXT = (1, 1, 1, 1)

DIFFICULTY_NAMES = ["Easy", "Medium", "Hard", "Expert"]
INSTRUMENT_LABELS = {
    "guitar": "Guitar", "bass": "Bass", "rhythm": "Rhythm", "coop": "Co-op Guitar", "keys": "Keys", "drums": "Drums",
    "guitarghl": "GHL Guitar", "bassghl": "GHL Bass", "rhythmghl": "GHL Rhythm", "coopghl": "GHL Co-op",
    "any": "Any instrument",
}
GOAL_SLOT = 0  # the goal song's row key (song slots start at 1)


def check_label(check: int, rules: progress.Rules) -> str:
    """A short column header: "Clear", "3 Stars", "90%", "FC" (the client's font has no star glyph)."""
    if check == ids.CHECK_CLEAR:
        return "Clear"
    if check in ids.CHECK_STARS.values():
        return f"{check} Stars"
    if check == ids.CHECK_ACCURACY:
        return f"{rules.accuracy_check}%"
    if check == ids.CHECK_FULL_COMBO:
        return "FC"
    return str(check)


def rules_line(rules: progress.Rules) -> str:
    """ "Drums · Expert+ · 100% speed+" """
    difficulty = DIFFICULTY_NAMES[rules.difficulty] if 0 <= rules.difficulty < 4 else str(rules.difficulty)
    harder = "+" if rules.harder_counts and rules.difficulty < 3 else ""
    return f"{INSTRUMENT_LABELS.get(rules.instrument, rules.instrument)} · {difficulty}{harder} · " \
           f"{rules.minimum_speed}% speed or faster"


@dataclass
class Row:
    slot: int                 # 1.. for seed songs, GOAL_SLOT for the goal song
    title: str
    unlocked: bool
    in_library: bool
    done: dict[int, bool] = field(default_factory=dict)  # check -> sent (empty for the goal song)
    goal_met: bool = False    # the goal song only

    @property
    def complete(self) -> bool:
        if self.slot == GOAL_SLOT:
            return self.goal_met
        return bool(self.done) and all(self.done.values())

    def color(self) -> tuple | None:
        """The title tile's color, or None for unlit (locked)."""
        if not self.unlocked:
            return None
        if self.complete:
            return DONE
        if not self.in_library:
            return MISSING
        return GOAL if self.slot == GOAL_SLOT else UNLOCKED


def song_rows(ctx: Any, show_locked: bool) -> list[Row]:
    """The goal song first (setlist goal), then the seed's songs in slot order."""
    checked = set(ctx.checked_locations or ())
    rows: list[Row] = []

    if ctx.goal_song:
        unlocked = ctx.goal_unlocked()
        if unlocked or show_locked:
            met = unlocked and progress.meets_goal(ctx.result_for(ctx.goal_song, "goal"), ctx.rules)
            rows.append(Row(GOAL_SLOT, ctx.goal_song, unlocked, ctx.find_song(ctx.goal_song) is not None,
                            goal_met=bool(met or ctx.finished_game)))

    for slot, title in enumerate(ctx.songs, 1):
        unlocked = slot in ctx.unlocked
        if not unlocked and not show_locked:
            continue
        done = {c: ids.LOCATION_TABLE[ids.song_location(slot, c)] in checked for c in ctx.rules.checks}
        rows.append(Row(slot, title, unlocked, ctx.find_song(title) is not None, done))

    return rows


def check_need(check: int, rules: progress.Rules, best: progress.SongResult) -> str:
    """What an open check still needs, with the best qualifying play so far."""
    if check == ids.CHECK_CLEAR:
        if rules.clear_min_accuracy:
            return f"clear it (No Fail off, or {rules.clear_min_accuracy}%+ accuracy with No Fail on)"
        return "clear it"
    if check in ids.CHECK_STARS.values():
        return f"{check} stars (best: {best.stars})"
    if check == ids.CHECK_ACCURACY:
        return f"{rules.accuracy_check}% accuracy (best: {best.accuracy}%)"
    if check == ids.CHECK_FULL_COMBO:
        return "a full combo"
    return check_label(check, rules)


def song_details(ctx: Any, row: Row) -> list[str]:
    """The log lines for a tapped song."""
    name = "Goal song" if row.slot == GOAL_SLOT else f"Song {row.slot}"
    lines = [f"{name}: {row.title}"]

    if not row.in_library:
        lines.append("  Not in your library: check the folder with /library, then rescan.")

    if not row.unlocked:
        if row.slot == GOAL_SLOT:
            lines.append(f"  Locked: collect {ctx.rules.pieces_required} Setlist Pieces (you have {ctx.pieces}).")
        else:
            lines.append(f"  Locked: waiting for the \"{ids.song_item(row.slot)}\" item.")
        return lines

    key = "goal" if row.slot == GOAL_SLOT else str(row.slot)
    best = ctx.result_for(row.title, key)
    lines.append(f"  Best so far: {'cleared' if best.cleared else 'not cleared'}, {best.stars} stars, {best.accuracy}%"
                 f"{', full combo' if best.full_combo else ''}")

    if row.slot == GOAL_SLOT:
        lines.append("  Goal done!" if row.goal_met else "  Clear it to finish your goal.")
        return lines

    left = [c for c, sent in row.done.items() if not sent]
    if not left:
        lines.append("  Every check done.")
    for check in left:
        lines.append(f"  Needs {check_need(check, ctx.rules, best)}")
    return lines


def make_gui(base_class: type) -> type:
    """Wraps Archipelago's client window class with the tracker panel."""
    from kivy.graphics import Color, RoundedRectangle
    from kivy.metrics import dp
    from kivy.uix.behaviors import ButtonBehavior
    from kivy.uix.label import Label
    from kivy.uix.widget import Widget
    from kivymd.uix.boxlayout import MDBoxLayout
    from kivymd.uix.label import MDLabel
    from kivymd.uix.scrollview import MDScrollView

    import logging
    logger = logging.getLogger("Client")
    check_width = dp(42)

    class Tile(ButtonBehavior, Label):
        """A rounded tile with a label, lit or not."""

        def __init__(self, text: str, **kwargs):
            super().__init__(text=text, font_size=dp(11), halign="center", valign="middle", shorten=True,
                             shorten_from="right", **kwargs)
            self.size_hint_y = None
            self.height = dp(24)
            with self.canvas.before:
                self._fill = Color(*OFF)
                self._shape = RoundedRectangle(radius=[dp(5)])
            self.bind(pos=self._redraw, size=self._redraw)
            self.set_color(None)

        def _redraw(self, *_args) -> None:
            self.text_size = (self.width - dp(6), self.height)
            self._shape.pos, self._shape.size = self.pos, self.size

        def set_color(self, color: tuple | None) -> None:
            self._fill.rgba = color or OFF
            self.color = LIT_TEXT if color else OFF_TEXT

    def section(title: str) -> MDLabel:
        return MDLabel(text=title, role="small", bold=True, size_hint_y=None, height=dp(20), adaptive_height=False)

    def note(text: str = "", **kwargs) -> MDLabel:
        return MDLabel(text=text, role="small", adaptive_height=True, **kwargs)

    def line(*widgets) -> MDBoxLayout:
        box = MDBoxLayout(orientation="horizontal", spacing=dp(3), size_hint_y=None, height=dp(24))
        for widget in widgets:
            box.add_widget(widget)
        return box

    class CloneHeroManager(base_class):
        base_title = "Clone Hero Archipelago Client"

        def build(self):
            container = super().build()
            self.tracker = MDBoxLayout(orientation="vertical", size_hint_y=None, adaptive_height=True,
                                       spacing=dp(3), padding=(dp(8), dp(6)))
            scroll = MDScrollView(size_hint_x=None, width=dp(360))
            scroll.add_widget(self.tracker)
            self.main_area_container.add_widget(scroll)
            self.show_locked = False
            self.build_tracker()
            return container

        def build_tracker(self) -> None:
            """(Re)builds the panel: its columns depend on the seed's checks."""
            panel = self.tracker
            panel.clear_widgets()
            self.row_widgets: dict[int, tuple[Tile, dict[int, Tile]]] = {}
            self.shown: list[int] | None = None
            self.signature = None
            ctx = self.ctx

            if not ctx.slot or not ctx.songs:
                panel.add_widget(note("Connect to see your songs."))
                return

            rules = ctx.rules
            panel.add_widget(section("Rules"))
            panel.add_widget(note(rules_line(rules)))
            panel.add_widget(section("Goal"))
            self.goal_label = note()
            panel.add_widget(self.goal_label)

            self.locked_toggle = Tile("Show locked", size_hint_x=None, width=dp(90))
            self.locked_toggle.bind(on_release=lambda _t: self.toggle_locked())
            panel.add_widget(line(section("Songs (tap: what's left)"), self.locked_toggle))

            # Check names over the tile columns; each song's tiles sit right-aligned under them
            header = [Widget()]
            for check in rules.checks:
                header.append(note(check_label(check, rules), bold=True, halign="center", size_hint_x=None,
                                   width=check_width))
            panel.add_widget(line(*header))

            self.table = MDBoxLayout(orientation="vertical", size_hint_y=None, adaptive_height=True, spacing=dp(8))
            panel.add_widget(self.table)
            self.locked_label = note()
            panel.add_widget(self.locked_label)
            self.update_tracker()

        def toggle_locked(self) -> None:
            self.show_locked = not self.show_locked
            self.locked_toggle.text = "Hide locked" if self.show_locked else "Show locked"
            self.locked_toggle.set_color(UNLOCKED if self.show_locked else None)
            self.update_tracker()

        def update_tracker(self) -> None:
            ctx = self.ctx
            if not hasattr(self, "table") or not ctx.slot or not ctx.songs:
                return

            signature = (frozenset(ctx.unlocked), len(ctx.checked_locations or ()), ctx.pieces, self.show_locked,
                         len(ctx.library), ctx.scores_stamp, len(ctx.survived), bool(ctx.finished_game))
            if signature == self.signature:
                return
            self.signature = signature

            rows = song_rows(ctx, self.show_locked)
            slots = [row.slot for row in rows]

            if slots != self.shown:  # different songs: rebuild the rows
                self.shown = slots
                self.table.clear_widgets()
                self.row_widgets = {}
                for row in rows:
                    label = row.title if row.slot != GOAL_SLOT else f"Goal: {row.title}"
                    title = Tile(label)
                    title.bind(on_release=lambda _t, s=row.slot: self.show_details(s))
                    cells = {c: Tile("", size_hint_x=None, width=check_width) for c in row.done}
                    self.row_widgets[row.slot] = (title, cells)
                    # The full name on its own line (titles of one artist all start the same), its checks under it
                    song = MDBoxLayout(orientation="vertical", size_hint_y=None, adaptive_height=True, spacing=dp(2))
                    song.add_widget(title)
                    if cells:
                        song.add_widget(line(Widget(), *cells.values()))
                    self.table.add_widget(song)

            for row in rows:
                title, cells = self.row_widgets[row.slot]
                title.set_color(row.color())
                for check, sent in row.done.items():
                    cells[check].set_color(DONE if sent else None)

            locked = len(ctx.songs) - len(ctx.unlocked)
            self.locked_label.text = f"{locked} song(s) still locked." if locked and not self.show_locked else ""

            total = len(ctx.server_locations or ()) or len(ctx.songs) * len(ctx.rules.checks)
            done, goal_lines = ctx._goal_status()
            status = "Goal complete!" if done or ctx.finished_game else ""
            self.goal_label.text = "\n".join([f"Checks: {len(ctx.checked_locations or ())}/{total}",
                                              *goal_lines, *([status] if status else [])])

        def show_details(self, slot: int) -> None:
            for row in song_rows(self.ctx, True):
                if row.slot == slot:
                    for text in song_details(self.ctx, row):
                        logger.info(text)
                    return

    return CloneHeroManager
