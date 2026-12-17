#  Copyright (c) 2026. American Printing House for the Blind.
#
# This file is part of Convert2EBRL.
# Convert2EBRL is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
# Convert2EBRL is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for more details.
# You should have received a copy of the GNU General Public License along with Convert2EBRL. If not, see <https://www.gnu.org/licenses/>.
"""Editors that keep metadata values within what eBraille 1.0 allows."""
from PySide6.QtCore import QRegularExpression, Qt, QModelIndex
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import QStyledItemDelegate, QComboBox, QLineEdit, QWidget

from brf2ebrl.utils.metadata import CellType, BrailleSystem, Language, MetadataItem, DateCopyrighted, \
    date_value_to_str

# a11y:brailleCellType allowed values (eBraille 1.0, section 5.3.3).
CELL_TYPE_CHOICES = ("6", "8", "6, 8", "8, 6")
# English codes proposed in the eBraille Braille Codes Registry (draft, 17 October 2024).
BRAILLE_SYSTEM_CHOICES = (
    "ueb grade2", "ueb grade1", "EBAE grade2", "EBAE grade1", "Nemeth no-grade math",
    "CBC 6dot no-grade comp6", "CBC 8dot no-grade comp8", "NABCC no-grade comp8", "Braille-music no-grade music",
)
# dc:language must be a language tag that includes the Brai script subtag, e.g. en-Brai-US.
LANGUAGE_PATTERN = QRegularExpression(r"^[A-Za-z]{2,3}-Brai(-[A-Za-z0-9]{1,8})*$")
# dcterms:dateCopyrighted must be YYYY-MM-DD, YYYY-MM or YYYY.
COPYRIGHT_DATE_PATTERN = QRegularExpression(r"^\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?$")


class MetadataItemDelegate(QStyledItemDelegate):
    """Item delegate choosing an editor from the type of the metadata item being edited."""

    @staticmethod
    def _item(index: QModelIndex) -> MetadataItem | None:
        entries = getattr(index.model(), "metadata_entries", None)
        if entries is not None and 0 <= index.row() < len(entries):
            return entries[index.row()]
        return None

    def createEditor(self, parent: QWidget, option, index: QModelIndex) -> QWidget:
        match self._item(index):
            case CellType():
                editor = QComboBox(parent)
                editor.addItems(CELL_TYPE_CHOICES)
                editor.setAccessibleName("Cell type")
                return editor
            case BrailleSystem():
                editor = QComboBox(parent)
                editor.setEditable(True)
                editor.addItems(BRAILLE_SYSTEM_CHOICES)
                editor.setAccessibleName("Braille system")
                editor.setAccessibleDescription("Choose a code from the eBraille Braille Codes Registry, or type one.")
                return editor
            case Language():
                editor = QLineEdit(parent)
                editor.setValidator(QRegularExpressionValidator(LANGUAGE_PATTERN, editor))
                editor.setAccessibleName("Language")
                editor.setAccessibleDescription("A language tag including Brai, for example en-Brai-US.")
                return editor
            case DateCopyrighted():
                editor = QLineEdit(parent)
                editor.setValidator(QRegularExpressionValidator(COPYRIGHT_DATE_PATTERN, editor))
                editor.setPlaceholderText("YYYY")
                editor.setAccessibleName("Copyright date")
                editor.setAccessibleDescription("The year, or YYYY-MM, or YYYY-MM-DD.")
                return editor
        return super().createEditor(parent, option, index)

    def setEditorData(self, editor: QWidget, index: QModelIndex):
        if isinstance(item := self._item(index), DateCopyrighted) and isinstance(editor, QLineEdit):
            editor.setText(date_value_to_str(item.value) if item.value else "")
            return
        if isinstance(editor, QComboBox):
            value = str(index.data(Qt.ItemDataRole.EditRole) or "")
            if editor.isEditable():
                editor.setEditText(value)
            else:
                editor.setCurrentIndex(max(editor.findText(value), 0))
            return
        super().setEditorData(editor, index)

    def setModelData(self, editor: QWidget, model, index: QModelIndex):
        if isinstance(editor, QComboBox):
            text = editor.currentText().strip()
            if text:
                model.setData(index, text)
            return
        if isinstance(editor, QLineEdit) and editor.validator() is not None:
            if editor.hasAcceptableInput():
                model.setData(index, editor.text())
            return  # Otherwise keep the previous, valid value.
        super().setModelData(editor, model, index)
