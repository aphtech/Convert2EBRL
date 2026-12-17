#  Copyright (c) 2025. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""Classes for metadata in eBraille"""
import datetime
from typing import Any, Callable, Iterable
from uuid import uuid4

from lxml.etree import Element

from brf2ebrl.utils.opf import TITLE, IDENTIFIER, CREATOR, LANGUAGE, BRAILLE_SYSTEM, A11Y_PRODUCER, \
    DATE, DATE_COPYRIGHTED, CELL_TYPE, COMPLETE_TRANSCRIPTION


class MetadataItem:
    def __init__(self, name: str, value: Any, xml_func: Callable[[Any], Element]):
        self._name = name
        self._value = value
        self._xml_func = xml_func
    @property
    def name(self) -> str:
        return self._name
    @property
    def value(self) -> Any:
        return self._value
    @value.setter
    def value(self, new_value: Any):
        self._value = new_value
    def to_xml(self) -> Element:
        return self._xml_func(self.value)

class Title(MetadataItem):
    def __init__(self, value: Any="-"):
        super().__init__("Title", value, TITLE)

class Identifier(MetadataItem):
    def __init__(self, value: Any=None):
        super().__init__("Identifier", value if value else str(uuid4()), IDENTIFIER)

class AbstractBool(MetadataItem):
    def __init__(self, name: str, value: Any, to_xml_func: Callable[[Any], Element]):
        super().__init__(name, value, lambda x: to_xml_func(self.value_to_str(x)))
    def value_to_str(self, value: Any) -> str:
        match value:
            case bool(_):
                return str(value).lower()
            case _:
                return str(value)

def date_value_to_str(value: Any) -> str:
    """Format a date value as YYYY-MM-DD; other values (e.g. a year string) are passed through str()."""
    match value:
        case datetime.datetime():
            return value.date().isoformat()
        case datetime.date():
            return value.isoformat()
        case _:
            return str(value)

class AbstractDate(MetadataItem):
    def __init__(self, name: str, value: Any, to_xml_func: Callable[[Any], Element]):
        super().__init__(name, value if value else datetime.date.today(), lambda x: to_xml_func(self.value_to_str(x)))
    def value_to_str(self, value: Any) -> str:
        return date_value_to_str(value)

class DateCopyrighted(MetadataItem):
    """dcterms:dateCopyrighted of the source: YYYY, YYYY-MM or YYYY-MM-DD.

    Starts unset (None) because there is no sensible default. dcterms:dateCopyrighted is
    required, so an unset value is written as today's date to keep the package valid; callers
    should ask the user to fill it in first.
    """
    def __init__(self, value: Any=None):
        super().__init__("Copyrighted", value or None,
                         lambda x: DATE_COPYRIGHTED(date_value_to_str(x if x else datetime.date.today())))

class PublicationDate(AbstractDate):
    """Publication date of the eBraille publication itself (dc:date), not of the print source.

    eBraille 1.0 removed a11y:dateTranscribed (25-Feb-2025) as it was not distinct from dc:date.
    """
    def __init__(self, value: Any=None):
        super().__init__("Publication date", value, DATE)

class Creator(MetadataItem):
    def __init__(self, value: Any="-"):
        super().__init__("Creator", value, CREATOR)

class Language(MetadataItem):
    def __init__(self, value: Any = "en-Brai-US"):
        super().__init__("Language", value, LANGUAGE)

class BrailleSystem(MetadataItem):
    def __init__(self, value: str="ueb grade2"):
        super().__init__("Braille system",  value, BRAILLE_SYSTEM)

class CompleteTranscription(AbstractBool):
    def __init__(self, value: bool=True):
        super().__init__("Complete transcription", value, COMPLETE_TRANSCRIPTION)
class CellType(MetadataItem):
    def __init__(self, value: str="6"):
        super().__init__("Cell type", value, CELL_TYPE)

class Producer(MetadataItem):
    def __init__(self, value: str="-"):
        super().__init__("Producer", value, A11Y_PRODUCER)

DEFAULT_METADATA = [
    Creator(),
    Identifier(),
    Language(),
    Title(),
    DateCopyrighted(),
    PublicationDate(),
    BrailleSystem(),
    CellType(),
    CompleteTranscription(),
    Producer()
]

PLACEHOLDER_VALUES = (None, "", "-")


def is_unset(item: MetadataItem) -> bool:
    """True if the item still has a placeholder value rather than real data."""
    value = item.value
    return value in PLACEHOLDER_VALUES or (isinstance(value, str) and value.strip() in PLACEHOLDER_VALUES)


def find_unset_metadata(data: Iterable[MetadataItem]) -> list[MetadataItem]:
    """The items that would be written with placeholder values, including missing required items."""
    return [item for item in ensure_default_metadata(data) if is_unset(item)]


def fill_unset_metadata(data: Iterable[MetadataItem], found: Iterable[MetadataItem]) -> list[MetadataItem]:
    """The metadata with its unset items replaced by those found in the input files.

    Items with a value are kept, as the user entered them, and no item is changed: an item still
    unset is the same object, and a missing type is added."""
    found = list(found)
    filled = [next((f for f in found if type(f) is type(item)), item) if is_unset(item) else item for item in data]
    return filled + [f for f in found if not any(type(item) is type(f) for item in filled)]


def ensure_default_metadata(data: Iterable[MetadataItem]) -> Iterable[MetadataItem]:
    """Add a fresh default item for every default type missing from data.

    Fresh instances are made so each publication gets its own identifier and today's date,
    rather than values fixed when this module was imported.
    """
    data = list(data)
    return data + [type(d)() for d in DEFAULT_METADATA if not any(isinstance(v, type(d)) for v in data)]
