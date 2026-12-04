#  Copyright (c) 2026. American Printing House for the Blind.
#
# This file is part of Convert2EBRL.
# Convert2EBRL is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
# Convert2EBRL is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for more details.
# You should have received a copy of the GNU General Public License along with Convert2EBRL. If not, see <https://www.gnu.org/licenses/>.
import pytest
from PySide6.QtWidgets import QComboBox, QLineEdit, QStyleOptionViewItem, QWidget

from brf2ebrl.utils.metadata import CellType, BrailleSystem, Language, Title, DateCopyrighted
from convert2ebrl.metadata.metadata_delegate import MetadataItemDelegate, CELL_TYPE_CHOICES
from convert2ebrl.metadata.metadata_model import MetadataTableModel


@pytest.fixture
def setup(app):
    model = MetadataTableModel([CellType("8"), BrailleSystem(), Language(), Title("Book")])
    parent = QWidget()
    return model, MetadataItemDelegate(), parent


def edit(setup, row):
    model, delegate, parent = setup
    index = model.index(row, 0)
    editor = delegate.createEditor(parent, QStyleOptionViewItem(), index)
    delegate.setEditorData(editor, index)
    return model, delegate, index, editor


def test_cell_type_is_fixed_choice(setup):
    model, delegate, index, editor = edit(setup, 0)
    assert isinstance(editor, QComboBox) and not editor.isEditable()
    assert [editor.itemText(i) for i in range(editor.count())] == list(CELL_TYPE_CHOICES)
    assert editor.currentText() == "8"
    editor.setCurrentIndex(editor.findText("6, 8"))
    delegate.setModelData(editor, model, index)
    assert model.metadata_entries[0].value == "6, 8"


def test_braille_system_offers_registry_values_and_free_text(setup):
    model, delegate, index, editor = edit(setup, 1)
    assert isinstance(editor, QComboBox) and editor.isEditable()
    assert editor.findText("ueb grade1") >= 0
    assert editor.currentText() == "ueb grade2"
    editor.setEditText("Custom grade2")
    delegate.setModelData(editor, model, index)
    assert model.metadata_entries[1].value == "Custom grade2"


@pytest.mark.parametrize("text,expected", [
    ("fr-Brai-FR", "fr-Brai-FR"),
    ("it-Brai", "it-Brai"),
    ("en-US", "en-Brai-US"),   # rejected: no Brai script subtag, old value kept
    ("english", "en-Brai-US"),
])
def test_language_requires_brai(setup, text, expected):
    model, delegate, index, editor = edit(setup, 2)
    assert isinstance(editor, QLineEdit)
    editor.setText(text)
    delegate.setModelData(editor, model, index)
    assert model.metadata_entries[2].value == expected


def test_other_items_use_default_editor(setup):
    model, delegate, index, editor = edit(setup, 3)
    assert not isinstance(editor, QComboBox)
    assert not (isinstance(editor, QLineEdit) and editor.validator() is not None)


@pytest.mark.parametrize("text,expected", [
    ("2009", "2009"),
    ("2009-03", "2009-03"),
    ("2009-03-04", "2009-03-04"),
    ("March 2009", None),   # rejected: stays unset
    ("2009-13", None),
])
def test_copyright_date_editor(app, text, expected):
    model = MetadataTableModel([DateCopyrighted()])
    delegate = MetadataItemDelegate()
    index = model.index(0, 0)
    parent = QWidget()  # keep a reference: the editor is deleted with its parent
    editor = delegate.createEditor(parent, QStyleOptionViewItem(), index)
    delegate.setEditorData(editor, index)
    assert isinstance(editor, QLineEdit) and editor.text() == ""
    editor.setText(text)
    delegate.setModelData(editor, model, index)
    assert model.metadata_entries[0].value == expected
