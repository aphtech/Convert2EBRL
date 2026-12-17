#  Copyright (c) 2026. American Printing House for the Blind.
#
# This file is part of Convert2EBRL.
# Convert2EBRL is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
# Convert2EBRL is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for more details.
# You should have received a copy of the GNU General Public License along with Convert2EBRL. If not, see <https://www.gnu.org/licenses/>.
import pytest
from PySide6.QtCore import QSettings

from brf2ebrl.utils.metadata import Producer
from convert2ebrl.tabs.metadata_tab import MetadataWidget


@pytest.fixture
def settings(app, tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


def producer_value(widget):
    return next(e.value for e in widget.metadata_entries if isinstance(e, Producer))


def set_producer(widget, value):
    model = widget._required_metadata.model
    row = next(i for i, e in enumerate(model.metadata_entries) if isinstance(e, Producer))
    model.setData(model.index(row, 0), value)


def test_producer_placeholder_without_saved_value(settings):
    assert producer_value(MetadataWidget(settings=settings)) == "-"


def test_producer_remembered_for_next_time(settings):
    set_producer(MetadataWidget(settings=settings), "American Printing House for the Blind")
    assert producer_value(MetadataWidget(settings=settings)) == "American Printing House for the Blind"


@pytest.mark.parametrize("value", ["-", "", "   "])
def test_placeholder_or_blank_producer_not_saved(settings, value):
    set_producer(MetadataWidget(settings=settings), "APH")
    set_producer(MetadataWidget(settings=settings), value)
    assert producer_value(MetadataWidget(settings=settings)) == "APH"
