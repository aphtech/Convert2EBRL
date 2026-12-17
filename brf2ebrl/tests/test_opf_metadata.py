#  Copyright (c) 2026. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
import datetime

import pytest
from lxml import etree

from brf2ebrl.plugin import _create_opf_str
from brf2ebrl.utils.metadata import DateCopyrighted, PublicationDate, Identifier, Title
from brf2ebrl.utils.opf import OPF_NAMESPACE, DC_NAMESPACE

NS = {"opf": OPF_NAMESPACE, "dc": DC_NAMESPACE}


def meta_text(opf, prop: str) -> list[str]:
    return opf.xpath(f"/opf:package/opf:metadata/opf:meta[@property='{prop}']/text()", namespaces=NS)


def test_date_defaults_are_today():
    today = datetime.date.today().isoformat()
    assert PublicationDate().to_xml().text == today
    assert DateCopyrighted().to_xml().text == today


def test_date_formats():
    assert PublicationDate(datetime.date(2024, 5, 6)).to_xml().text == "2024-05-06"
    assert PublicationDate(datetime.datetime(2024, 5, 6, 13, 45)).to_xml().text == "2024-05-06"
    assert DateCopyrighted("2009").to_xml().text == "2009"
    assert DateCopyrighted(datetime.date(2009, 3, 4)).to_xml().text == "2009-03-04"


@pytest.mark.parametrize("value", [None, ""])
def test_copyright_date_starts_unset(value):
    item = DateCopyrighted(value)
    assert item.value is None
    # Still written as a valid date, as the property is required.
    assert item.to_xml().text == datetime.date.today().isoformat()


def test_opf_default_dates_are_valid():
    opf = etree.fromstring(_create_opf_str({}))
    today = datetime.date.today().isoformat()
    assert opf.xpath("/opf:package/opf:metadata/dc:date/text()", namespaces=NS) == [today]
    assert meta_text(opf, "dcterms:dateCopyrighted") == [today]


def test_unique_identifier_references_dc_identifier():
    opf = etree.fromstring(_create_opf_str({}, [Identifier("urn:uuid:1234"), Title("Book")]))
    unique_id = opf.get("unique-identifier")
    identifiers = opf.xpath(f"/opf:package/opf:metadata/dc:identifier[@id='{unique_id}']/text()", namespaces=NS)
    assert identifiers == ["urn:uuid:1234"]


def test_unique_identifier_with_default_metadata():
    opf = etree.fromstring(_create_opf_str({}))
    unique_id = opf.get("unique-identifier")
    assert len(opf.xpath(f"//dc:identifier[@id='{unique_id}']", namespaces=NS)) == 1


def test_each_package_gets_fresh_defaults():
    first = etree.fromstring(_create_opf_str({}))
    second = etree.fromstring(_create_opf_str({}))
    get_id = lambda opf: opf.xpath("//dc:identifier/text()", namespaces=NS)
    assert get_id(first) != get_id(second)


def test_find_unset_metadata_defaults():
    from brf2ebrl.utils.metadata import find_unset_metadata
    assert sorted(i.name for i in find_unset_metadata([])) == ["Copyrighted", "Creator", "Producer", "Title"]


def test_find_unset_metadata_filled():
    from brf2ebrl.utils.metadata import find_unset_metadata, Creator, Producer
    items = [Title("Book"), Creator("Author"), Producer("  -  "), DateCopyrighted("2009")]
    assert [i.name for i in find_unset_metadata(items)] == ["Producer"]


def test_fill_unset_metadata_keeps_what_the_user_entered():
    from brf2ebrl.utils.metadata import fill_unset_metadata, Creator, Producer
    title, creator, producer = Title("Mine"), Creator(), Producer()
    filled = fill_unset_metadata([title, creator, producer], [Title("Found"), Creator("NFB"), DateCopyrighted("2026")])
    assert [(type(i), i.value) for i in filled] == [(Title, "Mine"), (Creator, "NFB"), (Producer, "-"),
                                                    (DateCopyrighted, "2026")]
    assert creator.value == "-" and filled[2] is producer
