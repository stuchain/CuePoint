#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""The library filter model (LIBUI-02, DEC-043, DEC-016).

One rule model serves two features. Phase 4 holds a rule set in view state
while a user narrows the Library table; Phase 6 saves the same structure as a
Smart Collection. Two vocabularies for the same job would drift, and the drift
would show up as a filter that finds tracks a Smart Collection with the same
rules does not.

The shape
---------
A rule set is ``{"match": "all", "rules": [{field, operator, value}, …]}``.
DEC-016 makes v1 flat and AND-only, so ``match`` may only be ``"all"`` today —
but it is on the wire from the start, so Phase 6 can add ``"any"`` without
changing a public shape or migrating stored rule sets.

What this module owns, and what it does not
-------------------------------------------
The vocabulary and the validation live here, with the model: which fields can
be filtered, what type each one is, which operators that type allows, and what
a value has to look like. Turning a valid rule into SQL is the persistence
layer's job (``persistence/filter_sql.py``), because that is where the table
and its columns are known.

Rejection, never omission
-------------------------
An unknown field, an operator the field does not allow, or a value that will
not coerce raises :class:`FilterRuleError` naming the offending clause. It is
never a dropped clause: a filter that silently ignores one of its own rules
answers a different question than the one asked, and shows the user a list of
tracks that looks right.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from cuepoint.models.beatport_cache import (
    ENTITY_ARTIST,
    ENTITY_KINDS,
    ENTITY_LABEL,
    MAX_BEATPORT_ID,
)
from cuepoint.models.duplicate_group import SIGNAL_BEATPORT, SIGNAL_PATH, SIGNAL_TEXT
from cuepoint.models.file_status import (
    FILE_MISSING,
    FILE_NOT_CHECKED,
    FILE_PRESENT,
    FILE_UNREADABLE,
)
from cuepoint.models.match_attempt import (
    DECIDED_BY_AUTO,
    DECIDED_BY_USER,
    STATE_ACCEPTED,
    STATE_NEEDS_REVIEW,
    STATE_NO_MATCH,
    STATE_NOT_MATCHED,
    STATE_REJECTED,
)

#: Field types. The type decides which operators are allowed and how a value is
#: coerced; it is not the SQLite storage class.
TYPE_TEXT = "text"
TYPE_NUMBER = "number"
TYPE_DATE = "date"

#: A yes/no field — ``favorite`` and ``match_disputed`` — and never missing: a
#: track with no CuePoint metadata row is not favorited, and one with no match
#: state is not disputed, which are answers rather than gaps (ORG-05, CLEAN-04).
TYPE_BOOL = "bool"

#: Membership in a vocabulary rather than a value on the track. Both of these
#: are answered by an existence check against a link table, never by comparing
#: a column, which is why they are types of their own rather than numbers that
#: happen to hold an id.
TYPE_TAG = "tag"
TYPE_COLLECTION = "collection"

#: An artist or a label, compared by identity rather than by spelling
#: (DISCOVER-03, DEC-095). A rule carries the name as a person typed or picked
#: it, and it is compared by its ``name_key``: "Âme", "AME" and "Ame" are one
#: artist, and "tracks by B" never finds "Bob B". Normalizing is the query
#: builder's job, because the key is ``core.entity_names``'s rule and a model
#: imports nothing outside ``cuepoint.models``.
TYPE_NAME = "name"

#: An artist or a label named by its Beatport id (DISCOVER-07, DEC-095): the
#: identity resolution gives it, where a ``name`` field has only a spelling.
#: Answered by membership in a set of tracks, like a tag, but its values are
#: Beatport's ids rather than rows of CuePoint's, so they are checked as ids
#: and never looked up: an id with no tracks is an answer, not a mistake.
TYPE_BEATPORT = "beatport"

#: Where a track is filed, by any mix of Rekordbox playlists, Collections and
#: Sets (FLW-7). A value is ``{"kind": "playlist" | "collection" | "set",
#: "id": <row id>}``: the kind is typed because the three live in two id spaces
#: (a playlist id and a Collection id can be the same number), and an id rather
#: than a name because all three can be renamed.
TYPE_SOURCE = "source"

#: A list of tracks, by track id: what one page hands the Library when it opens
#: it on "these tracks" (Similar tracks' Open in Library). Only ``any_of``, and
#: never offered in the Field list.
TYPE_TRACK = "track"

#: The tracks one match run covered (C14's From): the value is the job id of the
#: run's first job, and the run is that job and every resume that took its
#: tracks over. Only ``is``, and never offered in the Field list: the Match area
#: sets it, and a Smart Collection refuses it as it refuses ``track``, because a
#: job id is not something a rule should outlive.
TYPE_MATCH_RUN = "match_run"

#: The most tracks one ``track`` rule may name. The Similar page shows tens, and
#: a bound keeps a rule from becoming a way to carry a whole library in a URL.
MAX_TRACK_LIST = 1000

#: The kinds of source a ``source`` value may name.
SOURCE_PLAYLIST = "playlist"
SOURCE_COLLECTION = "collection"
SOURCE_SET = "set"
SOURCE_KINDS = (SOURCE_PLAYLIST, SOURCE_COLLECTION, SOURCE_SET)

FIELD_TYPES = (
    TYPE_TEXT,
    TYPE_NUMBER,
    TYPE_DATE,
    TYPE_BOOL,
    TYPE_TAG,
    TYPE_COLLECTION,
    TYPE_NAME,
    TYPE_BEATPORT,
    TYPE_SOURCE,
    TYPE_TRACK,
    TYPE_MATCH_RUN,
)

#: The only ``match`` value v1 accepts (DEC-016).
MATCH_ALL = "all"

#: Declared, refused, and reserved for Phase 6 rather than invented later.
MATCH_ANY = "any"

MATCH_MODES = (MATCH_ALL, MATCH_ANY)


class FilterRuleError(ValueError):
    """A rule set that cannot be honoured as written.

    A ``ValueError`` so an API layer can map it, alongside
    ``BrowseQueryError``, to one "that request does not make sense" response.
    The message names the clause, because a user has to be able to find which
    of six filters was refused.
    """


# Operator names are what crosses the wire and what Phase 6 stores, so they are
# stable identifiers rather than display text. The renderer labels them: a date
# field shows "before" for `before`, and a number field shows "≤" for `lte`.
OP_IS = "is"
OP_IS_NOT = "is_not"
OP_CONTAINS = "contains"
OP_NOT_CONTAINS = "not_contains"
OP_STARTS_WITH = "starts_with"
OP_ENDS_WITH = "ends_with"
OP_ANY_OF = "any_of"
OP_LT = "lt"
OP_LTE = "lte"
OP_GT = "gt"
OP_GTE = "gte"
OP_BETWEEN = "between"
OP_BEFORE = "before"
OP_AFTER = "after"
OP_IS_EMPTY = "is_empty"
OP_IS_NOT_EMPTY = "is_not_empty"

# Membership operators (ORG-05). Spelled for what they ask rather than reusing
# `is`/`is_not`: "tag is Peak time" reads as though a track had one tag, and a
# track has as many as it was given.
OP_HAS_TAG = "has_tag"
OP_NOT_HAS_TAG = "not_has_tag"
OP_IN_COLLECTION = "in_collection"
OP_NOT_IN_COLLECTION = "not_in_collection"

#: Operators each field type allows. Dates get ``before``/``after`` rather than
#: ``lt``/``gt``: one name per meaning per type, so a clause reads as what it
#: asks and no operator has two spellings.
OPERATORS_BY_TYPE: Dict[str, Tuple[str, ...]] = {
    TYPE_TEXT: (
        OP_IS,
        OP_IS_NOT,
        OP_CONTAINS,
        OP_NOT_CONTAINS,
        OP_STARTS_WITH,
        OP_ENDS_WITH,
        OP_ANY_OF,
        OP_IS_EMPTY,
        OP_IS_NOT_EMPTY,
    ),
    TYPE_NUMBER: (
        OP_IS,
        OP_IS_NOT,
        OP_LT,
        OP_LTE,
        OP_GT,
        OP_GTE,
        OP_BETWEEN,
        OP_ANY_OF,
        OP_IS_EMPTY,
        OP_IS_NOT_EMPTY,
    ),
    TYPE_DATE: (
        OP_IS,
        OP_IS_NOT,
        OP_BEFORE,
        OP_AFTER,
        OP_BETWEEN,
        OP_IS_EMPTY,
        OP_IS_NOT_EMPTY,
    ),
    # No `is_not`: "favorite is not true" and "favorite is false" are the same
    # question, and two spellings of one question is how a filter bar grows two
    # controls that disagree.
    TYPE_BOOL: (OP_IS,),
    # `is_empty` means untagged. There is deliberately no `is_not_empty`:
    # "has any tag at all" is not a filter anyone has asked for, and an
    # operator nobody uses is a shape to keep working forever.
    TYPE_TAG: (OP_HAS_TAG, OP_NOT_HAS_TAG, OP_ANY_OF, OP_IS_EMPTY),
    TYPE_COLLECTION: (OP_IN_COLLECTION, OP_NOT_IN_COLLECTION),
    # Identity, so whole names only: "contains" would ask about spelling, which
    # is what the plain `artist` and `label` text fields are for. `any_of` is
    # "by any of these", which a Smart Collection of a label's artists needs.
    TYPE_NAME: (OP_IS, OP_IS_NOT, OP_ANY_OF),
    # The same three, for the same reason: an id is a whole identity.
    TYPE_BEATPORT: (OP_IS, OP_IS_NOT, OP_ANY_OF),
    # "In playlist is any of …" is the whole of FLW-7: a track filed in at
    # least one of the sources. "Is not in" is not a filter anyone asked for.
    TYPE_SOURCE: (OP_ANY_OF,),
    # A list of tracks another page hands over; "is" one track is not a request.
    TYPE_TRACK: (OP_ANY_OF,),
    # One run at a time: "these tracks, from that search".
    TYPE_MATCH_RUN: (OP_IS,),
}

#: A rating's unit. Declared here rather than in a renderer so the five-star
#: scale has one owner: the same registry that says a rating is a whole number
#: says what those numbers are (ORG-12).
UNIT_STARS = "stars"

#: Operators that take no value at all.
VALUELESS_OPERATORS = (OP_IS_EMPTY, OP_IS_NOT_EMPTY)

#: Operators whose value is a list.
LIST_OPERATORS = (OP_ANY_OF, OP_BETWEEN)


#: The alias the CuePoint metadata join is given. Named once here, because the
#: expressions below are written against it and the persistence layer that
#: writes the join has to establish the same name.
METADATA_ALIAS = "meta"

#: The aliases a track's match state and the candidate it points at are joined
#: under (CLEAN-04), named here for the same reason. Not ``match``, which is an
#: SQLite keyword.
MATCH_ALIAS = "tmatch"
MATCH_CANDIDATE_ALIAS = "tcandidate"

#: The alias a track's last file check is joined under (CLEAN-07).
FILES_ALIAS = "tfiles"

#: The view of the duplicate groups a user is shown, one row per track per
#: signal (CLEAN-08, migration 0016).
DUPLICATE_SIGNALS_VIEW = "duplicate_track_signals"

#: The alias a track's artwork record is joined under (CLEAN-09).
ARTWORK_ALIAS = "tart"

#: The four answers ``artwork`` gives: what the table would show.
ARTWORK_EMBEDDED = "embedded"
ARTWORK_BEATPORT = "beatport"
ARTWORK_NONE = "none"
ARTWORK_UNKNOWN = "unknown"
ARTWORK_VALUES = (ARTWORK_EMBEDDED, ARTWORK_BEATPORT, ARTWORK_NONE, ARTWORK_UNKNOWN)

# Beatport's image for an accepted match: the candidate's, or the one read later
# from that candidate's own page (an attempt stored before CLEAN-09). A refusal
# recorded for exactly that image means there is nothing of Beatport's to show.
_BEATPORT_IMAGE = (
    "COALESCE(NULLIF(tcandidate.artwork_url, ''),"
    f" CASE WHEN {ARTWORK_ALIAS}.beatport_page = tcandidate.url"
    f" THEN NULLIF({ARTWORK_ALIAS}.beatport_url, '') END)"
)
_ARTWORK_EXPRESSION = (
    "CASE"
    f" WHEN {ARTWORK_ALIAS}.checked_path = tracks.file_path"
    f" AND {ARTWORK_ALIAS}.embedded = 'present'"
    f" AND {ARTWORK_ALIAS}.embedded_refused IS NULL THEN '{ARTWORK_EMBEDDED}'"
    f" WHEN tmatch.state = 'accepted' AND {_BEATPORT_IMAGE} IS NOT NULL"
    f" AND COALESCE({ARTWORK_ALIAS}.beatport_refused IS NOT NULL"
    f" AND {ARTWORK_ALIAS}.beatport_url = {_BEATPORT_IMAGE}, 0) = 0"
    f" THEN '{ARTWORK_BEATPORT}'"
    f" WHEN {ARTWORK_ALIAS}.checked_path = tracks.file_path"
    f" AND {ARTWORK_ALIAS}.embedded IN ('none', 'present') THEN '{ARTWORK_NONE}'"
    f" ELSE '{ARTWORK_UNKNOWN}' END"
)

# A check answers for the path it checked (DEC-073). A row for any other path —
# a refresh moved the file — says nothing about the file the library now names,
# so it reads exactly as no row does. `tracks.file_path` is never null, and a
# checked path is never blank, so an unchecked track never compares equal.
#: Public because a Set's warnings read a track's current check too (PREP-05),
#: and two spellings of "current" would be two rules.
FILE_CHECK_CURRENT = f"{FILES_ALIAS}.checked_path = tracks.file_path"


#: The groups the Field list shows (LIB-7), in the order it shows them.
GROUP_TRACK = "Track"
GROUP_YOURS = "Your notes and ratings"
GROUP_REKORDBOX = "Rekordbox only"
GROUP_BEATPORT = "Beatport match"
GROUP_FILES = "Files"
GROUP_WHERE = "Where it is"
FIELD_GROUPS: Tuple[str, ...] = (
    GROUP_TRACK,
    GROUP_YOURS,
    GROUP_REKORDBOX,
    GROUP_BEATPORT,
    GROUP_FILES,
    GROUP_WHERE,
)


@dataclass(frozen=True)
class LinkTable:
    """Where a membership field's answer lives.

    A tag and a Collection are not columns on a track. They are rows in a link
    table, and "does this track have that tag" is an existence question rather
    than a comparison — so a membership field names its table instead of an
    expression, and the compiler has one subquery shape to get right rather
    than one per field.

    Attributes:
        table: The link table.
        value_column: The column holding what a rule names — a tag id or a
            Collection id.
        track_column: The column holding the track. The same in both tables,
            and named rather than assumed so a third link table does not have
            to be.
    """

    table: str
    value_column: str
    track_column: str = "track_id"


@dataclass(frozen=True)
class FieldSpec:
    """One filterable field.

    Attributes:
        name: What crosses the wire. It is the ``tracks`` column too, unless
            ``column`` or ``link`` says otherwise.
        type: One of :data:`FIELD_TYPES`.
        label: What a person calls it.
        facetable: Whether "which values exist, and how many tracks each" is a
            useful question. True for the small, repeating vocabularies a DJ
            actually filters by; false for free text like a comment, where
            every value is unique and a facet list would be as long as the
            library.
        integer: Numbers that are whole. Rating is stars, play count is plays;
            neither is ever 3.5, and coercing "4.0" to 4 keeps a filter built
            from a facet value matching the rows that facet counted.
        column: How the field is addressed in SQL, when that is not
            ``tracks.<name>``. ORG-05 needs three shapes the plain rule cannot
            express: a column on the joined metadata table, a coalesce across
            both layers, and a second name for a column that already has one
            (``rating_rekordbox`` is ``tracks.rating``). It is registry text,
            never anything a caller sent.
        link: The table a membership field is answered from. Mutually
            exclusive with ``column``: a field is either something a track has
            or something a track is in.
        values: The table a *multi-valued text* field is answered from
            (CLEAN-08): a track has any number of rows there, each carrying a
            word. ``duplicate_signal`` is one, because a track can be grouped
            by its path and by its title at once. Text operators ask whether
            any of a track's values satisfies them, and ``is_empty`` whether it
            has none. Kept apart from ``link``: a membership field's values are
            ids a rule must be able to resolve, and these are words.
        joins: The joined tables the expression reads, by alias —
            :data:`METADATA_ALIAS` for CuePoint's layer (ORG-05),
            :data:`MATCH_ALIAS` and :data:`MATCH_CANDIDATE_ALIAS` for a track's
            match state and its candidate (CLEAN-04). Stated rather than sniffed
            out of the expression text, so a new field cannot forget a join and
            no join is added for a query that does not need one. A field that
            reads a joined table's alias through another names both.
        unit: What the number means, when a plain number is not the whole of
            it. ``"stars"`` says a value is a rating on the five-star scale a
            user sees, so a control can offer five stars rather than a box to
            type ``4`` into. Sent with the field list for the same reason the
            operators are (DEC-043): a renderer that decided for itself which
            fields were ratings would draw stars beside a field this registry
            had moved on from. A field with no unit is a plain value, and a
            unit a renderer does not recognize is one too.
        identity: For a ``beatport`` field, which kind of Beatport identity
            its ids name: ``"artist"`` or ``"label"`` (DISCOVER-07). The query
            builder answers each from the identity DEC-095 gives it.
        display: What a facet shows for a value, when the expression a rule
            compares is a key rather than something a person reads
            (DISCOVER-03). A ``name`` field groups by ``name_key`` and shows
            the name, so "Âme" and "Ame" are one row that reads "Âme". For a
            multi-valued field it is a column of ``values``' table; otherwise
            an expression, like ``column``.
        choices: The fixed set of values a text field can hold, each with what a
            person calls it (CLEAN-13). A match state is one of five words and
            nothing else, so the bar offers the five rather than a text box,
            and ``is``, ``is not`` and ``any of`` refuse a word outside them:
            a misspelled state would otherwise match nothing, quietly. Empty for
            a field whose values are the library's own.
        group: The plain name of the group the filter's Field list shows this
            field under (LIB-7), one of :data:`FIELD_GROUPS`. Sent with the
            field so the renderer keeps no second copy of the grouping. Never
            part of a rule: a rule names its field, so regrouping changes no
            saved Smart Collection.
        offered: False for a field only another page sets: it is not in the
            Field list the bar offers, and a Smart Collection refuses it.
    """

    name: str
    type: str
    label: str
    group: str = ""
    facetable: bool = False
    integer: bool = False
    column: Optional[str] = None
    link: Optional[LinkTable] = None
    joins: Tuple[str, ...] = ()
    unit: Optional[str] = None
    values: Optional[LinkTable] = None
    choices: Tuple[Tuple[str, str], ...] = ()
    display: Optional[str] = None
    identity: Optional[str] = None
    offered: bool = True

    def __post_init__(self) -> None:
        """Refuse a registry entry the query builder could not answer."""
        if self.group not in FIELD_GROUPS:
            raise ValueError(f"{self.name}: {self.group!r} is not a field group")
        if (self.type == TYPE_BEATPORT) != (self.identity is not None):
            raise ValueError(f"{self.name}: only a beatport field names an identity")
        if self.identity is not None and self.identity not in ENTITY_KINDS:
            raise ValueError(f"{self.name}: {self.identity!r} is not an identity kind")

    @property
    def metadata(self) -> bool:
        """True when the expression reads CuePoint's metadata table."""
        return METADATA_ALIAS in self.joins

    @property
    def operators(self) -> Tuple[str, ...]:
        """Operators this field allows."""
        return OPERATORS_BY_TYPE[self.type]

    @property
    def expression(self) -> str:
        """The SQL this field's value is read from.

        Qualified, always: the browse query puts a scope CTE and — for a
        CuePoint field — a joined table in scope, and an unqualified column is
        a bug waiting for a name to collide.
        """
        return self.column or f"tracks.{self.name}"

    @property
    def is_membership(self) -> bool:
        """True when this field is answered by an existence check."""
        return self.link is not None

    @property
    def is_multivalued(self) -> bool:
        """True when a track can have several values for this field (CLEAN-08)."""
        return self.values is not None


#: Every filterable field. The column list is deliberately narrower than
#: ``tracks``: identity columns (``id``, ``rekordbox_track_id``,
#: ``normalized_path``) and bookkeeping (``created_at``, ``updated_at``) are
#: not things a user filters a library by, and exposing them would make them a
#: public contract for no one's benefit.
_TAG_LINK = LinkTable("track_tags", "tag_id")
_COLLECTION_LINK = LinkTable("collection_tracks", "collection_id")

#: A track's credited names, one row each, compared by key (DISCOVER-03,
#: migration 0021). Its track column is ``NOT NULL``, which is what makes the
#: ``NOT IN`` that ``is_not`` compiles to safe.
_CREDIT_NAMES = LinkTable("track_credits", "name_key")

#: The fixed value sets (CLEAN-13), in the order a person reads them, with what
#: each is called. The words are the engine's; the labels are what the filter
#: bar shows and what a chip says.
MATCH_STATE_CHOICES: Tuple[Tuple[str, str], ...] = (
    (STATE_NEEDS_REVIEW, "Waiting for you"),
    (STATE_ACCEPTED, "Accepted"),
    (STATE_REJECTED, "Rejected"),
    (STATE_NO_MATCH, "No match"),
    (STATE_NOT_MATCHED, "Not matched"),
)
MATCH_DECIDER_CHOICES: Tuple[Tuple[str, str], ...] = (
    (DECIDED_BY_AUTO, "CuePoint"),
    (DECIDED_BY_USER, "You"),
)
FILE_STATUS_CHOICES: Tuple[Tuple[str, str], ...] = (
    (FILE_PRESENT, "Present"),
    (FILE_MISSING, "Missing"),
    (FILE_UNREADABLE, "Unreadable"),
    (FILE_NOT_CHECKED, "Not checked"),
)
DUPLICATE_SIGNAL_CHOICES: Tuple[Tuple[str, str], ...] = (
    (SIGNAL_PATH, "Same file"),
    (SIGNAL_BEATPORT, "Same Beatport track"),
    (SIGNAL_TEXT, "Same artist, title and mix"),
)
ARTWORK_CHOICES: Tuple[Tuple[str, str], ...] = (
    (ARTWORK_EMBEDDED, "In the file"),
    (ARTWORK_BEATPORT, "From Beatport"),
    (ARTWORK_NONE, "None"),
    (ARTWORK_UNKNOWN, "Not read yet"),
)

#: The operators that name one of a field's choices, and so refuse any other word.
CHOICE_OPERATORS = (OP_IS, OP_IS_NOT, OP_ANY_OF)


# The key is not DEC-068's COALESCE (DEC-201): it is the user's correction, else
# the key of the accepted match's candidate, else none; Rekordbox's key is never
# the fallback. A key applied from a match before that decision sits in the
# override layer too, and History says it came from Beatport (DEC-203), so it
# follows the match instead of counting as a correction. One definition of
# "yours", read by every SQL reader of the key; `services/key_resolver.py` is
# the same rule in Python.
KEY_HISTORY_FIELD = "cuepoint_key"
KEY_SOURCE_YOURS = "yours"
KEY_SOURCE_BEATPORT = "beatport"
#: DEC-323: the key Rekordbox read from the file, shown (marked "?") when nothing
#: verified is known. Never written to a file or an export.
KEY_SOURCE_FILE = "file"
KEY_LATEST_SOURCE_SQL = (
    "(SELECT khist.source FROM track_history AS khist"
    f" WHERE khist.track_id = tracks.id AND khist.field = '{KEY_HISTORY_FIELD}'"
    " ORDER BY khist.id DESC LIMIT 1)"
)
_KEY_IS_CORRECTION = (
    f"({METADATA_ALIAS}.key IS NOT NULL"
    f" AND COALESCE({KEY_LATEST_SOURCE_SQL}, 'cuepoint') <> 'beatport')"
)
_KEY_IS_ACCEPTED = f"({MATCH_ALIAS}.state = 'accepted')"

#: The key as text, before it is normalized: the correction, else the accepted
#: match's Beatport key, else NULL.
KEY_RAW_SQL = (
    f"CASE WHEN {_KEY_IS_CORRECTION} THEN {METADATA_ALIAS}.key"
    f" WHEN {_KEY_IS_ACCEPTED} THEN NULLIF(TRIM({MATCH_CANDIDATE_ALIAS}.key), '')"
    " END"
)
#: The Beatport key of the accepted match alone, for a reader that resolves in
#: Python (it needs the correction's source as well).
KEY_BEATPORT_SQL = (
    f"CASE WHEN {_KEY_IS_ACCEPTED}"
    f" THEN NULLIF(TRIM({MATCH_CANDIDATE_ALIAS}.key), '') END"
)
#: The joins the key's expressions read through.
KEY_JOINS = (METADATA_ALIAS, MATCH_ALIAS, MATCH_CANDIDATE_ALIAS)
#: What the Key field compares: the Camelot code of the resolved key, so "8A"
#: and "A Minor" are one key. ``cp_camelot`` is registered on every connection
#: by ``DatabaseService``; an unreadable key is NULL, which is no key.
KEY_SQL = f"cp_camelot({KEY_RAW_SQL})"
#: The key's place on the wheel (1A, 1B, 2A ... 12B; NULL for none), for sorting.
KEY_WHEEL_SQL = f"cp_wheel({KEY_RAW_SQL})"
#: The file's own key (what Rekordbox read), as a Camelot code.
KEY_FILE_SQL = "cp_camelot(tracks.key)"
#: DEC-323: the key the app shows, filters, sorts and plans by: the verified key
#: (``KEY_SQL``), else the file's own (``tracks.key``). ``KEY_SQL`` stays the
#: verified key alone, which is what files, exports, the "unsaved" rule and
#: Statistics read.
KEY_SHOWN_SQL = f"COALESCE({KEY_SQL}, {KEY_FILE_SQL})"
#: The shown key's place on the wheel, for sorting.
KEY_SHOWN_WHEEL_SQL = f"COALESCE({KEY_WHEEL_SQL}, cp_wheel(tracks.key))"
#: The key the app showed before a match: the same rule as ``KEY_SHOWN_SQL`` with
#: the track's match left out, so it is the correction, else the file's own. The
#: Match review's "old -> new" reads it, so a matched row still says what it had.
KEY_BEFORE_MATCH_SQL = (
    f"COALESCE(cp_camelot(CASE WHEN {_KEY_IS_CORRECTION}"
    f" THEN {METADATA_ALIAS}.key END), cp_camelot(tracks.key))"
)
#: Whose ``KEY_BEFORE_MATCH_SQL`` is: ``yours`` for a correction, ``file`` for the
#: file's own key, NULL for none. A correction beats a Beatport key, so the
#: Match review does not offer a change for a ``yours`` key.
KEY_BEFORE_MATCH_SOURCE_SQL = (
    f"CASE WHEN cp_camelot(CASE WHEN {_KEY_IS_CORRECTION}"
    f" THEN {METADATA_ALIAS}.key END) IS NOT NULL THEN '{KEY_SOURCE_YOURS}'"
    f" WHEN cp_camelot(tracks.key) IS NOT NULL THEN '{KEY_SOURCE_FILE}' END"
)
#: The genre before a match: the person's own override, else the file's. An
#: override applied from a Beatport match (History says so, as for the key) is
#: the match's, not what the track had.
GENRE_BEFORE_MATCH_SQL = (
    f"CASE WHEN {METADATA_ALIAS}.genre IS NOT NULL AND COALESCE("
    "(SELECT ghist.source FROM track_history AS ghist"
    " WHERE ghist.track_id = tracks.id AND ghist.field = 'cuepoint_genre'"
    " ORDER BY ghist.id DESC LIMIT 1), 'cuepoint') <> 'beatport'"
    f" THEN {METADATA_ALIAS}.genre ELSE tracks.genre END"
)


# "New values not in the files yet" (G4 2.1): one definition, read by the filter
# field below and by `persistence/match_status_repository.py`, so the bar's count
# and the rows a query selects cannot disagree. It yields one row per unsaved
# field, ``(track_id, field)``, and reads the database alone: Rekordbox's value
# stands in for what the file holds, and the last confirmed write overrules it.
#
# A field is unsaved when (1) CuePoint has its own value, (2) it differs from
# Rekordbox's, once both are put in the one style the file would hold, and (3)
# the latest settled record of that field, in the file the track has now, is not
# a record of exactly that value. A record is a confirmed write, a restore, or a
# skip that kept the value the file already held (it carries the value CuePoint
# would have written, in a write's own shape); a restore's own skip says only
# that the file had moved on, so it is no record of a value. The file must be
# one CuePoint writes: not WAV, not unsupported.
UNSAVED_FIELDS: Tuple[str, ...] = ("key", "genre", "label", "year", "bpm")
#: The extensions of the files CuePoint writes tags into; ``data/tag_fields.py``
#: owns the list and a test holds the two to each other.
UNSAVED_FILE_SUFFIXES: Tuple[str, ...] = (
    ".mp3",
    ".aiff",
    ".aif",
    ".flac",
    ".ogg",
    ".m4a",
    ".mp4",
    ".m4b",
)
#: The suffixes that are MP4 files, whose tempo atom holds a whole number.
MP4_UNSAVED_SUFFIXES: Tuple[str, ...] = (".m4a", ".mp4", ".m4b")
#: Two BPMs closer than this are one BPM: the writer rounds to two decimals.
UNSAVED_BPM_TOLERANCE = 0.005
#: The years a tag is written with (``tag_writer._normalize_year``).
UNSAVED_YEAR_RANGE = (1900, 2100)


def _unsaved_mine(field: str, expression: str) -> str:
    """A value a column holds, in the style compared; NULL when it is no value."""
    if field == "key":
        return f"cp_camelot({expression})"
    if field == "bpm":
        return f"CASE WHEN {expression} > 0 THEN {expression} END"
    if field == "year":
        low, high = UNSAVED_YEAR_RANGE
        year = f"CAST({expression} AS INTEGER)"
        return f"CASE WHEN {year} BETWEEN {low} AND {high} THEN {year} END"
    return f"NULLIF(TRIM({expression}), '')"


def _unsaved_written(field: str, expression: str) -> str:
    """The text a file record holds, in the same style (it may be a date)."""
    if field == "bpm":
        return f"CAST(NULLIF(TRIM({expression}), '') AS REAL)"
    if field == "year":
        low, high = UNSAVED_YEAR_RANGE
        year = f"CAST(SUBSTR(TRIM({expression}), 1, 4) AS INTEGER)"
        return f"CASE WHEN {year} BETWEEN {low} AND {high} THEN {year} END"
    return _unsaved_mine(field, expression)


def _unsaved_same(field: str, left: str, right: str) -> str:
    """True (1) when two values are one value; NULL or 0 when they are not."""
    if field == "bpm":
        return f"(ABS({left} - {right}) < {UNSAVED_BPM_TOLERANCE})"
    return f"({left} IS {right})"


#: Where a scoped count looks: the tracks of one playlist (one ``?`` per select).
UNSAVED_PLAYLIST_SCOPE = (
    " AND tracks.id IN (SELECT track_id FROM rekordbox_playlist_tracks"
    " WHERE playlist_id = ?)"
)


def _unsaved_select(field: str, scope: str = "") -> str:
    """The rows of one field that are unsaved: the three rules, in order."""
    theirs = _unsaved_mine(field, f"tracks.{field}")
    # The first text of the first slot a record put the value in; a comment's
    # slot is not a tag field's value. A JSON null or a note has no slot.
    first_text = (
        "(SELECT json_extract(j.value, '$[0]') FROM json_each("
        "CASE WHEN json_valid(fw.new_value_json) THEN fw.new_value_json END)"
        " AS j WHERE j.key <> 'COMM' LIMIT 1)"
    )
    # LIKE ignores the case of ASCII letters, as a file extension may differ in it.
    suffixes = " OR ".join(
        f"tracks.file_path LIKE '%{suffix}'" for suffix in UNSAVED_FILE_SUFFIXES
    )
    # The walk starts where a value of CuePoint's own can be: the metadata rows
    # that hold the field (CROSS JOIN keeps that order), and for the key also the
    # accepted matches, whose key stands when the person set none. The rest of
    # the library is never visited.
    if field == "key":
        # The key's expression is long; it is worked out once per row, in a
        # derived table that SQLite will not fold back into the query (the
        # LIMIT, under a join).
        mine = "k.mine"
        source = (
            "FROM (SELECT tracks.id AS tid,"
            f" {_unsaved_mine('key', KEY_RAW_SQL)} AS mine"
            " FROM (SELECT track_id FROM track_metadata WHERE key IS NOT NULL"
            " UNION SELECT track_id FROM track_match"
            f" WHERE state = '{STATE_ACCEPTED}') AS own"
            " CROSS JOIN tracks ON tracks.id = own.track_id"
            f" LEFT JOIN track_metadata AS {METADATA_ALIAS}"
            f" ON {METADATA_ALIAS}.track_id = tracks.id"
            f" LEFT JOIN track_match AS {MATCH_ALIAS}"
            f" ON {MATCH_ALIAS}.track_id = tracks.id"
            f" LEFT JOIN match_candidates AS {MATCH_CANDIDATE_ALIAS}"
            f" ON {MATCH_CANDIDATE_ALIAS}.id = {MATCH_ALIAS}.candidate_id"
            " LIMIT -1) AS k CROSS JOIN tracks ON tracks.id = k.tid"
        )
    else:
        mine = _unsaved_mine(field, f"{METADATA_ALIAS}.{field}")
        source = (
            f"FROM track_metadata AS {METADATA_ALIAS}"
            f" CROSS JOIN tracks ON tracks.id = {METADATA_ALIAS}.track_id"
        )
    written = _unsaved_written(field, first_text)
    saved = _unsaved_same(field, written, mine)
    if field == "bpm":
        # An MP4 ``tmpo`` holds a whole number (``tag_writer._mp4_bpm`` rounds
        # half up), so its record is the rounded BPM, not the one asked for.
        mp4 = " OR ".join(
            f"tracks.file_path LIKE '%{suffix}'" for suffix in MP4_UNSAVED_SUFFIXES
        )
        rounded = _unsaved_same(field, written, f"CAST({mine} + 0.5 AS INTEGER)")
        saved = f"({saved} OR (({mp4}) AND {rounded}))"
    return (
        f"SELECT tracks.id AS track_id, '{field}' AS field {source}"
        f" WHERE {mine} IS NOT NULL"
        f" AND NOT COALESCE({_unsaved_same(field, mine, theirs)}, 0)"
        f" AND ({suffixes}){scope}"
        " AND NOT EXISTS (SELECT 1 FROM file_writes AS fw"
        " WHERE fw.id = (SELECT MAX(lw.id) FROM file_writes AS lw"
        f" WHERE lw.track_id = tracks.id AND lw.field = '{field}'"
        " AND lw.file_path = tracks.file_path AND lw.pending = 0"
        " AND (lw.outcome IN ('written', 'restored')"
        " OR (lw.outcome = 'skipped' AND lw.restore_of IS NULL"
        " AND lw.new_value_json IS NOT NULL)))"
        f" AND fw.outcome IN ('written', 'skipped') AND COALESCE({saved}, 0))"
    )


def unsaved_values_sql(playlist_scope: bool = False) -> str:
    """Every unsaved ``(track_id, field)``, as a subquery body.

    With ``playlist_scope`` each of its five selects takes one ``?``: the
    playlist whose tracks are the only ones looked at.
    """
    scope = UNSAVED_PLAYLIST_SCOPE if playlist_scope else ""
    return " UNION ALL ".join(_unsaved_select(f, scope) for f in UNSAVED_FIELDS)


#: Every unsaved ``(track_id, field)`` in the library, as a subquery body.
UNSAVED_VALUES_SQL = unsaved_values_sql()


def _effective(name: str, type_: str, label: str, **options: Any) -> FieldSpec:
    """A field that means CuePoint's override when there is one (DEC-068).

    ORG-05's ``rating`` shape, applied to key, BPM, genre, label and year: the
    plain name reads ``COALESCE(meta.<name>, tracks.<name>)``, so a filter, a
    facet or a saved Smart Collection means the value a user sees.
    """
    return FieldSpec(
        name,
        type_,
        label,
        group=GROUP_TRACK,
        column=f"COALESCE({METADATA_ALIAS}.{name}, tracks.{name})",
        joins=(METADATA_ALIAS,),
        **options,
    )


def _layers(name: str, type_: str, label: str, **options: Any) -> Tuple[FieldSpec, ...]:
    """The imported value and the override, each under a name of its own.

    ``<name>_rekordbox`` is the column Rekordbox wrote, and ``cuepoint_<name>``
    the override alone: the three-name shape ORG-05 gave rating, so the person
    who wants exactly one layer can still ask for it. They are labelled by whose
    they are (LIB-7): "Genre from Rekordbox" and "Your genre", the first under
    Rekordbox only and the second under the user's own values.
    """
    return (
        FieldSpec(
            f"{name}_rekordbox",
            type_,
            f"{label[:1].upper()}{label[1:]} from Rekordbox",
            group=GROUP_REKORDBOX,
            column=f"tracks.{name}",
            **options,
        ),
        FieldSpec(
            f"cuepoint_{name}",
            type_,
            f"Your {label}",
            group=GROUP_YOURS,
            column=f"{METADATA_ALIAS}.{name}",
            joins=(METADATA_ALIAS,),
            **options,
        ),
    )


FIELDS: Tuple[FieldSpec, ...] = (
    FieldSpec("title", TYPE_TEXT, "Title", group=GROUP_TRACK),
    FieldSpec("artist", TYPE_TEXT, "Artist", group=GROUP_TRACK, facetable=True),
    FieldSpec("remixer", TYPE_TEXT, "Remixer", group=GROUP_TRACK, facetable=True),
    FieldSpec("album", TYPE_TEXT, "Album", group=GROUP_TRACK, facetable=True),
    # DEC-068: these five mean the effective value, as rating does below.
    _effective("label", TYPE_TEXT, "Label", facetable=True),
    _effective("genre", TYPE_TEXT, "Genre", facetable=True),
    # FLW-6: the one Key field. Its value is compared as a key, so "8A" and
    # "Am" are the same key whatever notation the file or the rule uses.
    FieldSpec(
        "key",
        TYPE_TEXT,
        "Key",
        group=GROUP_TRACK,
        facetable=True,
        column=KEY_SHOWN_SQL,
        joins=KEY_JOINS,
    ),
    # DEC-323: the verified key alone (a correction, else an accepted match). The
    # app's own checks ask this one ("No Beatport key" must still find a track
    # that only has the file's key), and it is offered so Clean's link into the
    # Library shows a rule the filter bar knows.
    FieldSpec(
        "key_checked",
        TYPE_TEXT,
        "Key checked on Beatport",
        group=GROUP_TRACK,
        column=KEY_SQL,
        joins=KEY_JOINS,
    ),
    FieldSpec("colour", TYPE_TEXT, "Color", group=GROUP_REKORDBOX, facetable=True),
    FieldSpec("comment", TYPE_TEXT, "Comment", group=GROUP_REKORDBOX),
    FieldSpec("file_path", TYPE_TEXT, "File path", group=GROUP_FILES),
    _effective("bpm", TYPE_NUMBER, "BPM"),
    _effective("year", TYPE_NUMBER, "Year", facetable=True, integer=True),
    # DEC-057: the plain word "rating" means the value the user sees, which is
    # theirs when they have set one and Rekordbox's otherwise. This is where
    # that is true rather than asserted — a filter for "rated 5" finds a track
    # rated 5 in CuePoint over a 3 imported from Rekordbox, and stops finding
    # one rated 5 in Rekordbox and 3 here. Either layer can still be addressed
    # on its own, by name, for the person who wants exactly one of them.
    FieldSpec(
        "rating",
        TYPE_NUMBER,
        "Rating",
        group=GROUP_YOURS,
        facetable=True,
        integer=True,
        column=f"COALESCE({METADATA_ALIAS}.rating, tracks.rating)",
        joins=(METADATA_ALIAS,),
        unit=UNIT_STARS,
    ),
    FieldSpec(
        "play_count", TYPE_NUMBER, "Play count", group=GROUP_REKORDBOX, integer=True
    ),
    FieldSpec(
        "bitrate",
        TYPE_NUMBER,
        "Bitrate",
        group=GROUP_TRACK,
        facetable=True,
        integer=True,
    ),
    FieldSpec(
        "duration_seconds", TYPE_NUMBER, "Length", group=GROUP_TRACK, integer=True
    ),
    FieldSpec("date_added", TYPE_DATE, "Date added", group=GROUP_REKORDBOX),
    # --- CuePoint's own layer (ORG-05) ------------------------------------
    FieldSpec(
        "rating_rekordbox",
        TYPE_NUMBER,
        "Rating from Rekordbox",
        group=GROUP_REKORDBOX,
        integer=True,
        column="tracks.rating",
        unit=UNIT_STARS,
    ),
    FieldSpec(
        "cuepoint_rating",
        TYPE_NUMBER,
        "Your rating",
        group=GROUP_YOURS,
        integer=True,
        column=f"{METADATA_ALIAS}.rating",
        joins=(METADATA_ALIAS,),
        unit=UNIT_STARS,
    ),
    FieldSpec(
        "favorite",
        TYPE_BOOL,
        "Favorite",
        group=GROUP_YOURS,
        facetable=True,
        column=f"COALESCE({METADATA_ALIAS}.favorite, 0)",
        joins=(METADATA_ALIAS,),
    ),
    FieldSpec(
        "notes",
        TYPE_TEXT,
        "Notes",
        group=GROUP_YOURS,
        column=f"{METADATA_ALIAS}.notes",
        joins=(METADATA_ALIAS,),
    ),
    # --- Each override layer on its own (CLEAN-05) ---------------------
    # The file's own key (DEC-323): shown when nothing verified is known; the filter
    # can ask for it alone.
    *(
        replace(spec, label="Key from your file")
        if spec.name == "key_rekordbox"
        else spec
        for spec in _layers("key", TYPE_TEXT, "key")
    ),
    *_layers("bpm", TYPE_NUMBER, "BPM"),
    *_layers("genre", TYPE_TEXT, "genre"),
    *_layers("label", TYPE_TEXT, "label"),
    *_layers("year", TYPE_NUMBER, "year", integer=True),
    FieldSpec(
        "tag", TYPE_TAG, "Tag", group=GROUP_WHERE, facetable=True, link=_TAG_LINK
    ),
    FieldSpec(
        "collection",
        TYPE_COLLECTION,
        "Collection",
        group=GROUP_WHERE,
        link=_COLLECTION_LINK,
    ),
    # FLW-7: where a track is filed, across Rekordbox playlists, Collections
    # and Sets at once. Its value is a list of ``{kind, id}`` sources, so the
    # Keys page's scope and a saved Smart Collection are one rule.
    FieldSpec("in_playlist", TYPE_SOURCE, "In playlist", group=GROUP_WHERE),
    # The list of tracks another page hands the Library (Similar tracks' Open in
    # Library). Not a public identity field to filter by: it is not in the Field
    # list and a Smart Collection refuses it, which keeps faith with the note
    # above that ids are not a contract for anyone to build on.
    FieldSpec(
        "track",
        TYPE_TRACK,
        "Track",
        group=GROUP_TRACK,
        column="tracks.id",
        offered=False,
    ),
    # The tracks one match run covered, across its resumes (C14's From). Not in
    # the Field list, and refused by a Smart Collection, like ``track`` above.
    FieldSpec(
        "match_run",
        TYPE_MATCH_RUN,
        "Match run",
        group=GROUP_BEATPORT,
        column="tracks.id",
        offered=False,
    ),
    # --- Matching (CLEAN-04, DEC-067) ---------------------------------------
    # "Not matched" is a track with no state row, so it is the tracks the join
    # finds nothing for: the COALESCE is the anti-join, spelled as the value a
    # facet counts and a chip shows.
    FieldSpec(
        "match_state",
        TYPE_TEXT,
        "Beatport match",
        group=GROUP_BEATPORT,
        facetable=True,
        column=f"COALESCE({MATCH_ALIAS}.state, '{STATE_NOT_MATCHED}')",
        joins=(MATCH_ALIAS,),
        choices=MATCH_STATE_CHOICES,
    ),
    FieldSpec(
        "match_decided_by",
        TYPE_TEXT,
        "Match decided by (you or CuePoint)",
        group=GROUP_BEATPORT,
        facetable=True,
        column=f"{MATCH_ALIAS}.decided_by",
        joins=(MATCH_ALIAS,),
        choices=MATCH_DECIDER_CHOICES,
    ),
    # A newer attempt disagrees with the user's decision (DEC-067). A track
    # with no state has nothing to disagree with, so it reads as not disputed.
    FieldSpec(
        "match_disputed",
        TYPE_BOOL,
        "Changed after you confirmed",
        group=GROUP_BEATPORT,
        facetable=True,
        column=f"({MATCH_ALIAS}.newer_attempt_id IS NOT NULL)",
        joins=(MATCH_ALIAS,),
    ),
    # The score of the candidate the state points at: the winner of an
    # automatic state, the one a user accepted, or the one they rejected. Kept
    # on the state itself (migration 0019), so sorting 50,000 tracks by it
    # reads no candidate.
    FieldSpec(
        "match_score",
        TYPE_NUMBER,
        "Beatport match score",
        group=GROUP_BEATPORT,
        column=f"{MATCH_ALIAS}.candidate_score",
        joins=(MATCH_ALIAS,),
    ),
    # --- Files (CLEAN-07, DEC-073) ------------------------------------------
    # "Not checked" is no check for the current path: never checked, or checked
    # before a refresh changed the path. Both are the same answer, and a stale
    # "present" shown as present would be the wrong one.
    FieldSpec(
        "file_status",
        TYPE_TEXT,
        "File status",
        group=GROUP_FILES,
        facetable=True,
        column=(
            f"CASE WHEN {FILE_CHECK_CURRENT} THEN {FILES_ALIAS}.status"
            f" ELSE '{FILE_NOT_CHECKED}' END"
        ),
        joins=(FILES_ALIAS,),
        choices=FILE_STATUS_CHOICES,
    ),
    # The day of the current path's last check, in the user's own time zone, as
    # `date_added` is Rekordbox's day rather than a UTC instant. A stale check
    # has no date, for the reason it has no status.
    FieldSpec(
        "file_checked_at",
        TYPE_DATE,
        "Last checked on disk",
        group=GROUP_FILES,
        column=(
            f"CASE WHEN {FILE_CHECK_CURRENT}"
            f" THEN date({FILES_ALIAS}.checked_at, 'localtime') END"
        ),
        joins=(FILES_ALIAS,),
    ),
    # --- Duplicates (CLEAN-08, DEC-074) --------------------------------------
    # Both read the groups a user is shown: two or more members, and no
    # dismissal made for exactly those members (migration 0016's view).
    FieldSpec(
        "in_duplicate_group",
        TYPE_BOOL,
        "Possible duplicate",
        group=GROUP_FILES,
        facetable=True,
        column=f"(tracks.id IN (SELECT track_id FROM {DUPLICATE_SIGNALS_VIEW}))",
    ),
    FieldSpec(
        "duplicate_signal",
        TYPE_TEXT,
        "Why it looks like a duplicate",
        group=GROUP_FILES,
        facetable=True,
        values=LinkTable(DUPLICATE_SIGNALS_VIEW, "signal"),
        choices=DUPLICATE_SIGNAL_CHOICES,
    ),
    # Values CuePoint holds that the files do not yet (G4 2.1): the Save bar's
    # count, and so the selection its Save window opens on.
    FieldSpec(
        "unsaved_values",
        TYPE_BOOL,
        "New values not in the files yet",
        group=GROUP_FILES,
        facetable=True,
        column=f"(tracks.id IN (SELECT track_id FROM ({UNSAVED_VALUES_SQL})))",
    ),
    # --- Artwork (CLEAN-09, DEC-076) ---------------------------------------
    # What the table would show: the file's own picture, else Beatport's image
    # for an accepted match, else nothing — and "unknown" when the file has not
    # been read at the path the track has now.
    FieldSpec(
        "artwork",
        TYPE_TEXT,
        "Artwork",
        group=GROUP_FILES,
        facetable=True,
        column=_ARTWORK_EXPRESSION,
        joins=(ARTWORK_ALIAS, MATCH_ALIAS, MATCH_CANDIDATE_ALIAS),
        choices=ARTWORK_CHOICES,
    ),
    # --- Artists and labels by identity (DISCOVER-03, DEC-094, DEC-095) -----
    # A credited artist: any name `tracks.artist` or `tracks.remixer` credits,
    # split into artists by `split_credit`, so "tracks by B" finds "A, B" and
    # "B feat. D" and never "Bob B". Remixer credits count.
    FieldSpec(
        "artist_name",
        TYPE_NAME,
        "Any credited artist",
        group=GROUP_TRACK,
        facetable=True,
        values=_CREDIT_NAMES,
        display="name",
    ),
    # The effective label (DEC-068), compared by its key. The key of each layer
    # is stored beside it (migration 0022), and a key is null exactly when its
    # label is, so the COALESCE is the effective label's key.
    FieldSpec(
        "label_name",
        TYPE_NAME,
        "Label, any spelling",
        group=GROUP_TRACK,
        facetable=True,
        column=f"COALESCE({METADATA_ALIAS}.label_key, tracks.label_key)",
        display=f"COALESCE({METADATA_ALIAS}.label, tracks.label)",
        joins=(METADATA_ALIAS,),
    ),
    # --- Artists and labels by Beatport id (DISCOVER-07, DEC-095) -----------
    # What an Artist or Label page scopes the Library by once resolution knows
    # the id: the library tracks whose accepted Beatport track credits it, and
    # the tracks not resolved yet whose name resolution has linked to it and
    # to nothing else (``track_credit_repository``). Not facetable: an id is
    # not something a person reads, and the page offers the name facets.
    FieldSpec(
        "beatport_artist",
        TYPE_BEATPORT,
        "Beatport artist",
        group=GROUP_BEATPORT,
        identity=ENTITY_ARTIST,
    ),
    FieldSpec(
        "beatport_label",
        TYPE_BEATPORT,
        "Beatport label",
        group=GROUP_BEATPORT,
        identity=ENTITY_LABEL,
    ),
)

_FIELDS_BY_NAME: Dict[str, FieldSpec] = {spec.name: spec for spec in FIELDS}

#: Fields a facet can be computed for.
FACETABLE_FIELDS: Tuple[str, ...] = tuple(
    spec.name for spec in FIELDS if spec.facetable
)


def field_spec(name: str) -> FieldSpec:
    """Return the spec for a field name.

    Raises:
        FilterRuleError: If no such field is filterable.
    """
    spec = _FIELDS_BY_NAME.get(str(name).strip())
    if spec is None:
        known = ", ".join(sorted(_FIELDS_BY_NAME))
        raise FilterRuleError(f"Cannot filter by {name!r}. Filterable fields: {known}")
    return spec


def _coerce_number(value: Any, spec: FieldSpec, operator: str) -> Any:
    """Coerce one value for a number field, or say why it cannot be.

    Numbers arrive as text from a query string and as numbers from a facet, and
    both have to mean the same thing.
    """
    if isinstance(value, bool):
        # bool is an int in Python, and "rating is True" is not a question.
        raise FilterRuleError(
            f"{spec.label} needs a number, not {value!r} ({operator})"
        )
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise FilterRuleError(
            f"{spec.label} needs a number, not {value!r} ({operator})"
        ) from None
    if number != number or number in (float("inf"), float("-inf")):
        raise FilterRuleError(f"{spec.label} needs a real number, not {value!r}")
    if spec.integer:
        if number != int(number):
            raise FilterRuleError(f"{spec.label} is a whole number; {value!r} is not")
        return int(number)
    return number


#: What a yes/no value may be spelled as. A rule arrives as JSON from the
#: renderer and as text from a query string, and "favorite is true" has to mean
#: the same thing however it was written.
_TRUE_WORDS = ("true", "1", "yes", "on")
_FALSE_WORDS = ("false", "0", "no", "off")


def _coerce_bool(value: Any, spec: FieldSpec, operator: str) -> bool:
    """Coerce one value for a yes/no field, or say why it cannot be."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _TRUE_WORDS:
            return True
        if text in _FALSE_WORDS:
            return False
    raise FilterRuleError(f"{spec.label} is yes or no, not {value!r} ({operator})")


def _coerce_id(value: Any, spec: FieldSpec, operator: str) -> int:
    """Coerce one value for a membership field, or say why it cannot be.

    A tag and a Collection are named by id rather than by name, because both
    can be renamed: ORG-12's tag manager renames tags, and a saved Smart
    Collection that stopped matching because someone corrected a spelling would
    be a rule that silently changed meaning. An id survives a rename and a
    deletion is visible as a missing row rather than as an empty answer.
    """
    if isinstance(value, bool):
        raise FilterRuleError(f"{spec.label} needs an id, not {value!r} ({operator})")
    identifier: Optional[int] = None
    if isinstance(value, int):
        identifier = value
    elif isinstance(value, str) and value.strip().lstrip("+-").isdigit():
        # Exactly, never through a float, which cannot hold every id past 2**53.
        identifier = int(value.strip())
    if identifier is None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise FilterRuleError(
                f"{spec.label} needs an id, not {value!r} ({operator})"
            ) from None
        if number != number or number in (float("inf"), float("-inf")):
            raise FilterRuleError(f"{spec.label} needs a real id, not {value!r}")
        if number != int(number):
            raise FilterRuleError(
                f"{spec.label} is identified by a whole number, and {value!r} is not one"
            )
        identifier = int(number)
    if identifier <= 0:
        # Row ids start at 1. A zero or a negative is a renderer that sent an
        # index or a sentinel, and answering it with "nothing has that tag"
        # would hide the mistake behind an empty table.
        raise FilterRuleError(
            f"{spec.label} needs a positive id, not {value!r} ({operator})"
        )
    if identifier > MAX_BEATPORT_ID:
        # The largest integer SQLite stores; a bigger one cannot be bound.
        raise FilterRuleError(
            f"{spec.label} needs an id, and {value!r} is too large to be one"
        )
    return identifier


def _coerce_beatport_id(value: Any, spec: FieldSpec, operator: str) -> int:
    """Coerce one value for a ``beatport`` field: a Beatport id.

    A whole number, or its plain digits as a query string sends it, from 1 to
    the largest integer SQLite stores: a larger one would be cast to that one
    and name a different artist. Read exactly, never through a float, which
    cannot hold every id past 2**53 and would turn one id into its neighbour.
    """
    if isinstance(value, bool):
        raise FilterRuleError(
            f"{spec.label} needs a Beatport id, not {value!r} ({operator})"
        )
    if isinstance(value, int):
        identifier = value
    elif isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
        identifier = int(value)
    elif isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        identifier = int(value.strip())
    else:
        raise FilterRuleError(
            f"{spec.label} needs a Beatport id, not {value!r} ({operator})"
        )
    if identifier <= 0:
        raise FilterRuleError(
            f"{spec.label} needs a positive id, not {value!r} ({operator})"
        )
    if identifier > MAX_BEATPORT_ID:
        raise FilterRuleError(
            f"{spec.label} needs a Beatport id, and {value!r} is too large to be one"
        )
    return identifier


def _coerce_source(value: Any, spec: FieldSpec, operator: str) -> Dict[str, Any]:
    """Coerce one value for a ``source`` field: ``{"kind", "id"}``.

    The id is read as a membership id is (a positive whole number), and the
    kind must be one of :data:`SOURCE_KINDS`. Returned as a plain dict so it
    serializes as the object the renderer sent.
    """
    if not isinstance(value, Mapping):
        raise FilterRuleError(
            f"{spec.label} needs a playlist, Collection or Set, not {value!r}"
        )
    kind = str(value.get("kind") or "").strip().lower()
    if kind not in SOURCE_KINDS:
        raise FilterRuleError(
            f"{spec.label} names a {kind!r}, which is not one of: "
            + ", ".join(SOURCE_KINDS)
        )
    return {"kind": kind, "id": _coerce_id(value.get("id"), spec, operator)}


def _coerce_run(value: Any, spec: FieldSpec, operator: str) -> str:
    """Coerce a match run's job id: text, trimmed, never blank."""
    if not isinstance(value, str) or not value.strip():
        raise FilterRuleError(f"{spec.label} {operator!r} needs a job id")
    return value.strip()


def _coerce_text(value: Any, spec: FieldSpec, operator: str) -> str:
    """Coerce one value for a text or date field."""
    if value is None or isinstance(value, (list, tuple, dict, bool)):
        raise FilterRuleError(f"{spec.label} needs a value, not {value!r} ({operator})")
    text = str(value)
    if not text.strip() and operator != OP_IS:
        # "is" with an empty string is a legitimate question — Rekordbox writes
        # both null and "" for a missing value — but "contains nothing" matches
        # everything, which is never what a user meant to ask.
        raise FilterRuleError(
            f"{spec.label} {operator!r} needs something to match against"
        )
    return text


def _coerce_one(value: Any, spec: FieldSpec, operator: str) -> Any:
    """Coerce one value for whatever kind of field this is.

    One dispatch, used by the single-value path and by every item of a list, so
    "tag is any of" coerces its ids the same way "tag has" coerces its one.
    """
    if spec.type == TYPE_NUMBER:
        return _coerce_number(value, spec, operator)
    if spec.type == TYPE_BOOL:
        return _coerce_bool(value, spec, operator)
    if spec.type in (TYPE_TAG, TYPE_COLLECTION):
        return _coerce_id(value, spec, operator)
    if spec.type == TYPE_NAME:
        return _coerce_name(value, spec, operator)
    if spec.type == TYPE_BEATPORT:
        return _coerce_beatport_id(value, spec, operator)
    if spec.type == TYPE_SOURCE:
        return _coerce_source(value, spec, operator)
    if spec.type == TYPE_TRACK:
        return _coerce_id(value, spec, operator)
    if spec.type == TYPE_MATCH_RUN:
        return _coerce_run(value, spec, operator)
    text = _coerce_text(value, spec, operator)
    if spec.choices and operator in CHOICE_OPERATORS:
        return _coerce_choice(text, spec, operator)
    return text


def _coerce_name(value: Any, spec: FieldSpec, operator: str) -> str:
    """Coerce one value for a name field: the name, trimmed, never blank.

    Kept as the name rather than as its key, so a chip and a saved Smart
    Collection read "Âme" rather than "ame". Blank is refused even for ``is``,
    unlike a text field: a text field can ask for the empty string Rekordbox
    writes, but no artist or label is called nothing, and a blank name has no
    key to compare.
    """
    text = _coerce_text(value, spec, operator).strip()
    if not text:
        raise FilterRuleError(f"{spec.label} {operator!r} needs a name")
    return text


def _coerce_choice(text: str, spec: FieldSpec, operator: str) -> str:
    """Refuse a word a fixed-value field never holds (CLEAN-13).

    Compared ignoring case, as text comparisons are in SQL, so ``PATH`` still
    means ``path``; the rule keeps the canonical word.
    """
    wanted = text.strip().casefold()
    allowed = [value for value, _ in spec.choices]
    for value in allowed:
        if value.casefold() == wanted:
            return value
    raise FilterRuleError(
        f"{spec.label} is never {text!r} ({operator}). It is one of: "
        + ", ".join(allowed)
    )


@dataclass(frozen=True)
class FilterRule:
    """One clause: a field, an operator, and a value.

    Frozen, because a rule set is passed through a service, a repository and a
    statement builder, and none of them should be able to edit the question
    they were asked.
    """

    field: str
    operator: str
    value: Any = None

    @property
    def spec(self) -> FieldSpec:
        """The field this rule filters."""
        return field_spec(self.field)

    def validated(self) -> "FilterRule":
        """Return a normalized copy, or raise.

        Raises:
            FilterRuleError: If the field is not filterable, the operator is
                not one that field allows, or the value cannot be coerced.
        """
        spec = field_spec(self.field)
        operator = str(self.operator or "").strip().lower()

        if operator not in spec.operators:
            allowed = ", ".join(spec.operators)
            raise FilterRuleError(
                f"{spec.label} cannot be filtered with {self.operator!r}. "
                f"Allowed for a {spec.type} field: {allowed}"
            )

        value = self._validated_value(spec, operator)
        return FilterRule(field=spec.name, operator=operator, value=value)

    def _validated_value(self, spec: FieldSpec, operator: str) -> Any:
        if operator in VALUELESS_OPERATORS:
            # A value here means the caller believes it does something.
            if self.value not in (None, "", [], ()):
                raise FilterRuleError(
                    f"{spec.label} {operator!r} takes no value, got {self.value!r}"
                )
            return None

        if operator in LIST_OPERATORS:
            return self._validated_list(spec, operator)

        return _coerce_one(self.value, spec, operator)

    def _validated_list(self, spec: FieldSpec, operator: str) -> Tuple[Any, ...]:
        if isinstance(self.value, (str, bytes)) or not isinstance(
            self.value, (list, tuple)
        ):
            raise FilterRuleError(
                f"{spec.label} {operator!r} needs a list of values, got {self.value!r}"
            )
        values = list(self.value)

        if operator == OP_BETWEEN:
            if len(values) != 2:
                raise FilterRuleError(
                    f"{spec.label} 'between' needs exactly two values, got "
                    f"{len(values)}"
                )
            if spec.type == TYPE_NUMBER:
                low, high = (_coerce_number(v, spec, operator) for v in values)
            else:
                low, high = (_coerce_text(v, spec, operator) for v in values)
            # A range typed backwards is a slip, not a request for nothing.
            # Ordering it is what the user meant and what every other tool does.
            return (low, high) if low <= high else (high, low)

        if not values:
            raise FilterRuleError(f"{spec.label} 'any of' needs at least one value")
        if spec.type == TYPE_TRACK and len(values) > MAX_TRACK_LIST:
            raise FilterRuleError(f"A list of tracks holds at most {MAX_TRACK_LIST}")
        return tuple(_coerce_one(v, spec, operator) for v in values)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for the API. A public shape; extend rather than rename."""
        payload: Dict[str, Any] = {"field": self.field, "operator": self.operator}
        if self.operator not in VALUELESS_OPERATORS:
            value = self.value
            payload["value"] = list(value) if isinstance(value, tuple) else value
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "FilterRule":
        """Build a rule from a decoded JSON object, unvalidated.

        Raises:
            FilterRuleError: If the payload is not an object with a field and
                an operator. Structure is checked here; meaning in
                :meth:`validated`.
        """
        if not isinstance(payload, Mapping):
            raise FilterRuleError(f"A filter rule must be an object, got {payload!r}")
        missing = [key for key in ("field", "operator") if not payload.get(key)]
        if missing:
            raise FilterRuleError(
                f"A filter rule needs {' and '.join(missing)}: {dict(payload)!r}"
            )
        return cls(
            field=str(payload["field"]),
            operator=str(payload["operator"]),
            value=payload.get("value"),
        )


@dataclass(frozen=True)
class RuleSet:
    """A flat, AND-only set of rules (DEC-016).

    ``match`` exists so Phase 6 can add ``"any"`` without changing this shape.
    It is validated against :data:`MATCH_MODES` and refused for anything but
    ``"all"`` today, with a message that says so rather than silently
    AND-ing an OR.
    """

    rules: Tuple[FilterRule, ...] = ()
    match: str = MATCH_ALL

    def __bool__(self) -> bool:
        """True when there is anything to filter by."""
        return bool(self.rules)

    def validated(self) -> "RuleSet":
        """Return a normalized copy, or raise.

        Raises:
            FilterRuleError: If ``match`` is not supported, or any rule is
                invalid. The first invalid rule stops it, and its message names
                the field, so a user is told which clause is wrong rather than
                that "the filter" is.
        """
        match = str(self.match or MATCH_ALL).strip().lower()
        if match == MATCH_ANY:
            raise FilterRuleError(
                "Matching any rule instead of all of them arrives with Smart "
                "Collections; today every rule has to match"
            )
        if match not in MATCH_MODES:
            raise FilterRuleError(
                f"match must be {' or '.join(repr(m) for m in MATCH_MODES)}, "
                f"not {self.match!r}"
            )
        return RuleSet(
            rules=tuple(rule.validated() for rule in self.rules), match=match
        )

    def without_field(self, field: str) -> "RuleSet":
        """Return a copy with every rule on ``field`` removed.

        What a facet is computed against: a genre facet that honoured the genre
        the user already chose would report that one genre and a count, and the
        list they need in order to choose a second would be empty.
        """
        name = str(field).strip()
        return RuleSet(
            rules=tuple(rule for rule in self.rules if rule.field != name),
            match=self.match,
        )

    def fields(self) -> Tuple[str, ...]:
        """Every field this set filters, in order, without repeats."""
        seen: List[str] = []
        for rule in self.rules:
            if rule.field not in seen:
                seen.append(rule.field)
        return tuple(seen)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for the API. A public shape; extend rather than rename."""
        return {"match": self.match, "rules": [rule.to_dict() for rule in self.rules]}

    @classmethod
    def from_dict(cls, payload: Optional[Mapping[str, Any]]) -> "RuleSet":
        """Build a rule set from a decoded JSON object.

        ``None`` and ``{}`` both mean "no filters", because a renderer that has
        never opened the filter bar and one that has cleared it are asking the
        same question.

        Raises:
            FilterRuleError: If the payload is not an object, or ``rules`` is
                not a list of rule objects.
        """
        if payload is None:
            return cls()
        if not isinstance(payload, Mapping):
            raise FilterRuleError(f"A filter must be an object, got {payload!r}")

        raw_rules = payload.get("rules", [])
        if raw_rules is None:
            raw_rules = []
        if isinstance(raw_rules, (str, bytes)) or not isinstance(
            raw_rules, (list, tuple)
        ):
            raise FilterRuleError(f"rules must be a list, got {raw_rules!r}")

        return cls(
            rules=tuple(FilterRule.from_dict(item) for item in raw_rules),
            match=str(payload.get("match") or MATCH_ALL),
        )


@dataclass(frozen=True)
class FacetValue:
    """One value a facetable field takes, and how many tracks have it.

    ``value`` is ``None`` for the tracks that have no value at all — null or
    blank, which Rekordbox writes interchangeably. It is counted rather than
    dropped, because "how many of my tracks have no genre" is one of the more
    useful things a library can tell you, and it is what the ``is_empty``
    operator filters by.

    ``value`` is always what a rule would carry, so a chip built from a facet
    matches exactly the rows the facet counted. For a tag that is its id, which
    is not something to show anyone — hence ``label``, which is the tag's name.
    Every other field is its own label and leaves it ``None``.
    """

    value: Optional[str]
    count: int
    label: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for the API."""
        payload: Dict[str, Any] = {"value": self.value, "count": self.count}
        if self.label is not None:
            payload["label"] = self.label
        return payload


@dataclass(frozen=True)
class Facet:
    """Every value of one field, with counts.

    Attributes:
        field: The field these values belong to.
        values: Most common first; the "no value" bucket last, whatever its
            count, because it is not a value.
        truncated: True when the field has more distinct values than were
            returned. A library can hold thousands of labels, and a filter list
            has to stay a list.
        total_values: How many distinct values exist, the returned page
            included.
    """

    field: str
    values: Tuple[FacetValue, ...] = ()
    truncated: bool = False
    total_values: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for the API."""
        return {
            "field": self.field,
            "values": [value.to_dict() for value in self.values],
            "truncated": self.truncated,
            "total_values": self.total_values,
        }


@dataclass(frozen=True)
class FacetRange:
    """The span of a numeric field, and how many tracks have no value.

    What a range control needs to draw itself: where to put its ends, and
    whether to offer "no value" as a separate choice.
    """

    field: str
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    missing: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for the API."""
        return {
            "field": self.field,
            "min": self.minimum,
            "max": self.maximum,
            "missing": self.missing,
        }


@dataclass(frozen=True)
class FacetSum:
    """How many tracks a view holds and what a numeric field adds up to.

    Attributes:
        total: Tracks in the view, whether or not they have a value.
        sum: The field's total over the view; a track with no value adds nothing.
        missing: Tracks in the view with no value for the field.
    """

    total: int = 0
    sum: float = 0.0
    missing: int = 0


#: How many values an operator takes. The renderer builds its controls from
#: this rather than from a table of its own: a operator that takes two values
#: and a control that offers one is a clause the engine will refuse, and the
#: only way to stop that is for arity to come from the same place the
#: refusal does (DEC-043).
ARITY_NONE = "none"
ARITY_SINGLE = "single"
ARITY_PAIR = "pair"
ARITY_LIST = "list"


def operator_arity(operator: str) -> str:
    """How many values an operator needs."""
    if operator in VALUELESS_OPERATORS:
        return ARITY_NONE
    if operator == OP_BETWEEN:
        return ARITY_PAIR
    if operator == OP_ANY_OF:
        return ARITY_LIST
    return ARITY_SINGLE


def describe_operators() -> Dict[str, Dict[str, Any]]:
    """Every operator, and how many values it takes.

    Sent with the field list so a renderer can build the right control for a
    clause without a second copy of this rule.
    """
    return {
        operator: {"arity": operator_arity(operator)}
        for operators in OPERATORS_BY_TYPE.values()
        for operator in operators
    }


def describe_fields() -> List[Dict[str, Any]]:
    """The filter vocabulary, as the renderer needs it (LIBUI-08).

    Sent rather than duplicated in TypeScript: the renderer must not be able to
    build a clause the engine will refuse, and the only way to guarantee that
    is for the list of what is buildable to come from the same place that
    refuses.
    """
    # Grouped in FIELD_GROUPS' order, each group in the registry's order (LIB-7):
    # the renderer draws what it is given, so the order is decided here.
    ordered = sorted(
        (spec for spec in FIELDS if spec.offered),
        key=lambda spec: FIELD_GROUPS.index(spec.group),
    )
    return [
        {
            "name": spec.name,
            "type": spec.type,
            "label": spec.label,
            # LIB-7: the group the Field list shows this under.
            "group": spec.group,
            "facetable": spec.facetable,
            "integer": spec.integer,
            # Always present, null included: a key a renderer has to test for
            # is a key a renderer forgets to test for.
            "unit": spec.unit,
            "operators": list(spec.operators),
            # CLEAN-13: the values a fixed-value field can hold, each with its
            # name, or null. Present always, for ``unit``'s reason.
            "choices": (
                [{"value": value, "label": label} for value, label in spec.choices]
                if spec.choices
                else None
            ),
        }
        for spec in ordered
    ]


def valueless(operator: str) -> bool:
    """True when an operator takes no value."""
    return operator in VALUELESS_OPERATORS


__all__: Sequence[str] = (
    "Facet",
    "FacetRange",
    "FacetValue",
    "FieldSpec",
    "FilterRule",
    "FilterRuleError",
    "LinkTable",
    "RuleSet",
    "FACETABLE_FIELDS",
    "FIELDS",
    "FIELD_GROUPS",
    "FIELD_TYPES",
    "SOURCE_COLLECTION",
    "SOURCE_KINDS",
    "SOURCE_PLAYLIST",
    "SOURCE_SET",
    "ARTWORK_ALIAS",
    "ARTWORK_VALUES",
    "DUPLICATE_SIGNALS_VIEW",
    "FILES_ALIAS",
    "FILE_CHECK_CURRENT",
    "KEY_BEATPORT_SQL",
    "GENRE_BEFORE_MATCH_SQL",
    "KEY_BEFORE_MATCH_SOURCE_SQL",
    "KEY_FILE_SQL",
    "KEY_BEFORE_MATCH_SQL",
    "KEY_HISTORY_FIELD",
    "KEY_JOINS",
    "KEY_LATEST_SOURCE_SQL",
    "KEY_RAW_SQL",
    "KEY_SHOWN_SQL",
    "KEY_SHOWN_WHEEL_SQL",
    "KEY_SOURCE_BEATPORT",
    "KEY_SOURCE_FILE",
    "KEY_SOURCE_YOURS",
    "KEY_SQL",
    "KEY_WHEEL_SQL",
    "MATCH_ALL",
    "MATCH_ANY",
    "MATCH_ALIAS",
    "MATCH_CANDIDATE_ALIAS",
    "METADATA_ALIAS",
    "OPERATORS_BY_TYPE",
    "TYPE_BEATPORT",
    "TYPE_BOOL",
    "TYPE_COLLECTION",
    "TYPE_DATE",
    "TYPE_NAME",
    "TYPE_NUMBER",
    "TYPE_SOURCE",
    "TYPE_MATCH_RUN",
    "TYPE_TRACK",
    "MAX_TRACK_LIST",
    "TYPE_TAG",
    "TYPE_TEXT",
    "UNIT_STARS",
    "describe_fields",
    "describe_operators",
    "field_spec",
    "operator_arity",
    "valueless",
)
