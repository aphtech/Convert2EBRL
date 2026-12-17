#  Copyright (c) 2026. American Printing House for the Blind.
#
# This file is part of Convert2EBRL.
# Convert2EBRL is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
# Convert2EBRL is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for more details.
# You should have received a copy of the GNU General Public License along with Convert2EBRL. If not, see <https://www.gnu.org/licenses/>.
"""Tests for the check that runs before converting with unfilled metadata."""
import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from brf2ebrl.utils.metadata import Title, Creator, Producer, DateCopyrighted
from convert2ebrl.brf_to_ebrf import describe_names, confirm_convert_with_unset_metadata
from convert2ebrl.tabs.metadata_tab import MetadataWidget


@pytest.fixture
def widget(app, tmp_path):
    return MetadataWidget(settings=QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))


def set_value(widget, item_type, value):
    model = widget._required_metadata.model
    row = next(i for i, e in enumerate(model.metadata_entries) if isinstance(e, item_type))
    model.setData(model.index(row, 0), value)


def test_new_metadata_lists_unset_fields(widget):
    assert [i.name for i in widget.unset_entries()] == ["Title", "Creator", "Producer", "Copyrighted"]


def test_filled_metadata_has_no_unset_fields(widget):
    for item_type, value in ((Title, "Book"), (Creator, "Author"), (Producer, "APH"), (DateCopyrighted, "2009")):
        set_value(widget, item_type, value)
    assert widget.unset_entries() == []


def test_metadata_found_in_the_input_is_not_unset(widget):
    unset = widget.unset_entries([Title("Issue"), Creator("NFB")])
    assert [i.name for i in unset] == ["Producer", "Copyrighted"]
    # The tab keeps its own items, so the row to edit can be found and the next input starts afresh.
    assert all(any(i is e for e in widget.metadata_entries) for i in unset)
    assert len(widget.unset_entries()) == 4


def test_focus_entry_selects_row(widget):
    widget.show()
    unset = widget.unset_entries()
    widget.focus_entry(unset[1])
    view = widget._required_metadata._table_view
    assert view.currentIndex().row() == 2  # Identifier, Title, Creator...
    # Offscreen windows are never active, so check where the window will put focus.
    assert widget.window().focusWidget() is view


@pytest.mark.parametrize("names,expected", [
    (["Title"], "Title"),
    (["Title", "Creator"], "Title and Creator"),
    (["Title", "Creator", "Producer"], "Title, Creator and Producer"),
])
def test_describe_names(names, expected):
    assert describe_names(names) == expected


def click_later(button_text, seen):
    def click():
        box = QApplication.activeModalWidget()
        assert isinstance(box, QMessageBox)
        seen.append((box.defaultButton().text(), box.text()))
        next(b for b in box.buttons() if b.text() == button_text).click()
    QTimer.singleShot(0, click)


@pytest.mark.parametrize("button,expected", [("Edit metadata", False), ("Convert anyway", True)])
def test_confirm_dialog(widget, button, expected):
    seen = []
    click_later(button, seen)
    assert confirm_convert_with_unset_metadata(widget, widget.unset_entries()) is expected
    default_button, text = seen[0]
    assert default_button == "Edit metadata"
    assert "Title, Creator, Producer and Copyrighted" in text
