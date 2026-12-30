from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


# Minutes for the whole local classification request, including model startup
# and retries. The input is capped, so time does not scale linearly with pages.
AI_MINUTES = ((3, 5, 7, 9), (5, 8, 10, 12), (7, 10, 13, 16), (9, 12, 15, 18))
AI_PAGE_LIMITS = (5, 20, 50, 200)


class LocalAI(Contract):
    profile: int = Field(default=0, strict=True, ge=0, lt=len(AI_MINUTES))
    size: int = Field(default=1, strict=True, ge=0, lt=len(AI_PAGE_LIMITS))
    minutes: int = Field(default=8, strict=True, ge=1, le=18)
    automatic: bool = Field(default=False, strict=True)

    @classmethod
    def load(cls, db):
        row = db.execute("SELECT value FROM settings WHERE key='local_ai_timeout'").fetchone()
        return cls.model_validate_json(row[0]) if row else cls()

    def seconds(self, pages):
        if not self.automatic:
            return self.minutes * 60
        size = sum(pages > limit for limit in AI_PAGE_LIMITS[:-1])
        return AI_MINUTES[self.profile][size] * 60


class ArchiveName(Contract):
    """Shown instead of Papermind. An empty name restores the default."""

    name: str = Field(default="", max_length=200)

    @field_validator("name")
    @classmethod
    def readable(cls, value):
        value = " ".join(value.split())
        if len(value) > 40:
            raise ValueError("Der Name darf höchstens 40 Zeichen lang sein.")
        # Control and direction characters could make the name look like something else.
        if not value.isprintable():
            raise ValueError("Der Name enthält unsichtbare Zeichen. Tippe ihn bitte neu ein.")
        return "" if value == "Papermind" else value

    @classmethod
    def load(cls, db):
        row = db.execute("SELECT value FROM settings WHERE key='archive_name'").fetchone()
        return row[0] if row else ""


class BlankPages(Contract):
    """Look for blank pages, separately for each way in. Off means that every page stays."""

    scanner: bool = Field(default=True, strict=True)
    upload: bool = Field(default=True, strict=True)

    @classmethod
    def load(cls, db):
        row = db.execute("SELECT value FROM settings WHERE key='blank_pages'").fetchone()
        return cls.model_validate_json(row[0]) if row else cls()


class FileSize(Contract):
    """The largest file that is taken in, in MB. Mail stays below 40 MB anyway."""

    megabytes: int = Field(default=100, strict=True, ge=50, le=500)

    @classmethod
    def load(cls, db):
        row = db.execute("SELECT value FROM settings WHERE key='file_size'").fetchone()
        return cls.model_validate_json(row[0]) if row else cls()

    @property
    def bytes(self):
        return self.megabytes * 1024**2

    def check(self, size):
        if not size:
            raise ValueError("Leere Datei.")
        if size > self.bytes:
            raise ValueError(f"Datei größer als {self.megabytes} MB.")


class Search(Contract):
    q: str = Field(default="", max_length=250)
    start: date | None = None
    end: date | None = None
    kind: str = Field(default="", max_length=200)
    party: str = Field(default="", max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=10)
    limit: int = Field(default=10, ge=1, le=25)
    cursor: int = Field(default=0, ge=0)


class Identifier(Contract):
    document_id: int = Field(gt=0)


class Selection(Identifier):
    first: int = Field(ge=1)
    last: int = Field(ge=1)

    @model_validator(mode="after")
    def range_valid(self):
        if not self.first <= self.last < self.first + 3:
            raise ValueError("Eine bis drei aufeinanderfolgende Seiten angeben.")
        return self


class Result(Contract):
    id: int
    title: str
    party: str
    day: str
    kind: str
    tags: list[str]
    page: int | None
    snippet: str | None


class Results(Contract):
    hits: list[Result]
    next_cursor: int | None


class Document(Contract):
    id: int
    title: str
    party: str
    day: str
    kind: str
    tags: list[str]
    reference: str
    amount: str
    currency: str
    due: str
    pages: int
    warning: str
    link: str


class Page(Contract):
    number: int
    link: str
    text: str
    truncated: bool


class Pages(Contract):
    document_id: int
    pages: list[Page]
