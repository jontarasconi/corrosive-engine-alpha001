from enum import Enum
    # 1. Verb CLASS: closed ENGINE verb set (Mode INTERACT). REST is parked (not a member).
class Verb(str, Enum):
    MOVE = "move"
    SEARCH = "search"
    TALK = "talk"
    USE = "use"


    # 2. TargetKind: what kind of World fact a verb may target (contract lives in GameMaster ModeContract)
class TargetKind(str, Enum):
    DOOR = "door"                            # door of the current room
    ITEM_IN_ROOM = "item_in_room"            # item lying in the current room
    ITEM_HELD = "item_held"                  # item in inventory
    ITEM_ROOM_OR_HELD = "item_room_or_held"  # item in the current room or held
    ENTITY = "entity"                        # entity in the current room
    SEARCH_TARGET = "search_target"          # room id (floor), door, item, entity of the room, or wall/walls
    USE_ON = "use_on"                        # self, door of the room, or entity in the room


def run_verb_kernel_tests() -> None:
     # 3. values
    assert Verb.MOVE.value == "move"
    assert Verb.SEARCH.value == "search"
    assert Verb.TALK.value == "talk"
    assert Verb.USE.value == "use"

    # 4. invalid value is rejected (dropped or never members)
    for gone in ("wait", "stop", "touch", "item", "rest", "leave"):
        try:
            Verb(gone)
            raise AssertionError(f"{gone} should not exist")
        except ValueError:
            pass

    # 5. exact size
    assert len(Verb) == 4

    # 6. TargetKind closed set
    assert {k.value for k in TargetKind} == {
        "door", "item_in_room", "item_held", "item_room_or_held", "entity", "search_target", "use_on"}
    assert len(TargetKind) == 7
    for gone in ("none", "item", "item_or_entity"):
        try:
            TargetKind(gone)
            raise AssertionError(f"TargetKind {gone} should not exist")
        except ValueError:
            pass

    print("Verb kernel OK")


if __name__ == "__main__":
    run_verb_kernel_tests()
