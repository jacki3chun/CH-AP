"""Item and location names and IDs.

Players bring their own song lists, but Archipelago needs every name fixed ahead of time, so songs are numbered
slots: "Song 1" .. "Song MAX_SONGS". Each seed maps the slots it uses to real songs (see slot_data["songs"]),
and the client shows the real names.
"""

GAME = "Clone Hero"
BASE_ID = 0xC10E_0000  # 3_222_142_976: arbitrary, well inside the 2^53 limit
MAX_SONGS = 500
CHECKS_PER_SONG = 16  # location ID stride: room for more check kinds without renumbering

# Check kinds: index -> location suffix. Stars are 1..7 (Clone Hero shows 6+ as gold stars).
CHECK_CLEAR = 0
CHECK_STARS = {n: n for n in range(1, 8)}  # star count -> check index
CHECK_ACCURACY = 8
CHECK_FULL_COMBO = 9

# Items
SETLIST_PIECE = "Setlist Piece"
FILLER = "Applause"
VICTORY = "Victory"  # event

# Traps and gifts: item name -> effect name the mod knows (gifts without one are handled by the client)
TRAPS = {
    "Hyperspeed Trap": "hyperspeed",
    "Mute Trap": "mute",
    "Health Drain Trap": "health_drain",
    "Mirror Trap": "mirror",
    "Fart Drums Trap": "fart_drums",
    "Silly Song Trap": "silly_song",
}
HEALTH_BOOST = "Health Boost"
CLEAR_TOKEN = "Clear Token"
COMBO_SHIELD = "Combo Shield"
SCORE_BONUS = "Score Bonus"
# (new gifts go at the end: their IDs follow this order)
GIFTS = {HEALTH_BOOST: "health_boost", CLEAR_TOKEN: "", COMBO_SHIELD: "combo_shield", SCORE_BONUS: "score_bonus"}
SCORE_BONUS_PERCENT = 25  # Score Bonus: points in the next song count this much more

# Song Hint: reveals where one of this slot's missing songs (then Setlist Pieces) is, as a server hint
SONG_HINT = "Song Hint"


def song_item(slot: int) -> str:
    return f"Song {slot}"


def song_location(slot: int, check: int) -> str:
    if check == CHECK_CLEAR:
        suffix = "Clear"
    elif check in CHECK_STARS.values():
        suffix = f"{check} Stars" if check > 1 else "1 Star"
    elif check == CHECK_ACCURACY:
        suffix = "Accuracy"
    elif check == CHECK_FULL_COMBO:
        suffix = "Full Combo"
    else:
        raise ValueError(check)
    return f"Song {slot} - {suffix}"


ALL_CHECKS = [CHECK_CLEAR, *CHECK_STARS.values(), CHECK_ACCURACY, CHECK_FULL_COMBO]

ITEM_TABLE: dict[str, int] = {song_item(s): BASE_ID + s for s in range(1, MAX_SONGS + 1)}
ITEM_TABLE[SETLIST_PIECE] = BASE_ID + MAX_SONGS + 1
ITEM_TABLE[FILLER] = BASE_ID + MAX_SONGS + 2
ITEM_TABLE[SONG_HINT] = BASE_ID + MAX_SONGS + 3
# Room for more of each without renumbering: traps from +10, gifts from +40
ITEM_TABLE.update({name: BASE_ID + MAX_SONGS + 10 + i for i, name in enumerate(TRAPS)})
ITEM_TABLE.update({name: BASE_ID + MAX_SONGS + 40 + i for i, name in enumerate(GIFTS)})

LOCATION_TABLE: dict[str, int] = {
    song_location(s, c): BASE_ID + s * CHECKS_PER_SONG + c for s in range(1, MAX_SONGS + 1) for c in ALL_CHECKS
}
