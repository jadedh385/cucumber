"""The `<move:…>` address part: only the five moves, so `edit` is never a move (§10)."""

from cucumber.plants.lifecycle import Move


class MoveConverter:
    regex = "|".join(move.value for move in Move)

    def to_python(self, value: str) -> Move:
        return Move(value)

    def to_url(self, value: Move) -> str:
        return str(value)
