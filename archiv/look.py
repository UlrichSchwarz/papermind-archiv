"""The look of all pages: a theme, an accent color and the light behind the pages."""

from typing import Literal

from pydantic import Field

from .contracts import Contract

KEY = "look"


class Look(Contract):
    """The colors themselves are in static/themes.css."""

    theme: Literal[
        "ember", "ocean", "forest", "aurora", "graphite", "paper", "classic",
        "rose", "peach", "vanilla", "mint", "sky", "lavender",
        "rose-light", "peach-light", "vanilla-light", "mint-light", "sky-light", "lavender-light",
    ] = "ember"  # fmt: skip
    # Empty: the color of the theme.
    accent: str = Field(default="", pattern=r"^(#[0-9a-f]{6})?$")
    backdrop: Literal["full", "soft", "dark", "deep", "off"] = "full"

    @classmethod
    def load(cls, db):
        row = db.execute("SELECT value FROM settings WHERE key=?", (KEY,)).fetchone()
        try:
            return cls.model_validate_json(row[0]) if row else cls()
        except ValueError:
            # Written by another version. The pages must open anyway.
            return cls()

    @property
    def css(self):
        """Pages may not contain styles of their own, so the chosen color is a stylesheet."""
        return f":root:root {{--accent: {self.accent}}}\n" if self.accent else ""
