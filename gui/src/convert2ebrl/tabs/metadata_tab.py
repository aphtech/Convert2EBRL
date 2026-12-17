#  Copyright (c) 2025. American Printing House for the Blind.
#
# This file is part of Convert2EBRL.
# Convert2EBRL is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
# Convert2EBRL is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for more details.
# You should have received a copy of the GNU General Public License along with Convert2EBRL. If not, see <https://www.gnu.org/licenses/>.
from collections.abc import Iterable, Callable

from PySide6.QtCore import QObject, Slot, QSettings
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget, QVBoxLayout, QTableView, QAbstractItemView, QGroupBox, QHBoxLayout, QPushButton, \
    QMenu
from brf2ebrl.utils.metadata import MetadataItem, Creator, Title, Identifier, Language, BrailleSystem, DateCopyrighted, \
    PublicationDate, Producer, CellType, CompleteTranscription, fill_unset_metadata, find_unset_metadata

from convert2ebrl.metadata.metadata_delegate import MetadataItemDelegate
from convert2ebrl.metadata.metadata_model import MetadataTableModel
from convert2ebrl.settings.keys import METADATA_PRODUCER as METADATA_PRODUCER_KEY

REQUIRED_METADATA_TYPES = (Identifier, Title, Creator, Producer, Language, BrailleSystem, CellType, CompleteTranscription, DateCopyrighted, PublicationDate)
ADDITIONAL_METADATA_TYPES = {Title().name: Title, Creator().name: Creator, Producer().name: Producer, Language().name: Language, BrailleSystem().name: BrailleSystem}

class MetadataTableWidget(QGroupBox):
    def __init__(self, title: str, metadata_entries: Iterable[MetadataItem]=(), editable: bool=False, parent: QObject|None=None):
        super().__init__(title, parent)
        self._table_model = MetadataTableModel(metadata_entries=metadata_entries)
        layout = QVBoxLayout(self)
        self._table_view = QTableView()
        self._table_view.setAccessibleDescription("Press F2 to edit a item.")
        self._table_view.horizontalHeader().hide()
        self._table_view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table_view.setTabKeyNavigation(False)
        self._table_view.setModel(self._table_model)
        self._table_view.setItemDelegate(MetadataItemDelegate(self._table_view))
        layout.addWidget(self._table_view)
        if editable:
            def create_add_metadata_action(metadata_name: str, metadata_factory: Callable[[], MetadataItem]) -> QAction:
                action = QAction(metadata_name, self)
                action.triggered.connect(lambda x: self.add_metadata_item(metadata_factory()))
                return action
            add_menu = QMenu(parent=self)
            for name, metadata_type in ADDITIONAL_METADATA_TYPES.items():
                add_menu.addAction(create_add_metadata_action(name, metadata_type))
            button_layout = QHBoxLayout()
            add_button = QPushButton("Add")
            add_button.setMenu(add_menu)
            button_layout.addWidget(add_button)
            remove_button = QPushButton("Remove")
            button_layout.addWidget(remove_button)
            layout.addLayout(button_layout)
            remove_button.clicked.connect(self.remove_current_selection)
    @property
    def metadata_entries(self) -> Iterable[MetadataItem]:
        return self._table_model.metadata_entries
    @property
    def model(self) -> MetadataTableModel:
        return self._table_model
    def focus_item(self, item: MetadataItem) -> bool:
        """Select the row holding this item and give the table focus. False if the item is not in this table."""
        row = next((r for r, e in enumerate(self._table_model.metadata_entries) if e is item), -1)
        if row < 0:
            return False
        self._table_view.setCurrentIndex(self._table_model.index(row, 0))
        self._table_view.setFocus()
        return True
    def add_metadata_item(self, item: MetadataItem):
        index = self._table_view.currentIndex()
        self._table_model.insertRows(row=(index.row() + 1), data=[item])
        index = self._table_model.index(index.row() + 1, 0)
        self._table_view.setCurrentIndex(index)
        self._table_view.edit(index)
    @Slot()
    def remove_current_selection(self):
        index = self._table_view.currentIndex()
        self._table_model.removeRows(index.row())


class MetadataWidget(QWidget):
    def __init__(self, parent: QObject | None = None, settings: QSettings | None = None):
        super().__init__(parent)
        self._settings = settings if settings is not None else QSettings()
        layout = QVBoxLayout(self)
        self._required_metadata = MetadataTableWidget("Required metadata", metadata_entries=[x() for x in REQUIRED_METADATA_TYPES], editable=False)
        layout.addWidget(self._required_metadata)
        self._additional_metadata = MetadataTableWidget("Additional metadata", metadata_entries=(), editable=True)
        layout.addWidget(self._additional_metadata)
        self._restore_producer()
        self._required_metadata.model.dataChanged.connect(self._remember_producer)
    @property
    def metadata_entries(self) -> Iterable[MetadataItem]:
        return *self._required_metadata.metadata_entries, *self._additional_metadata.metadata_entries
    def unset_entries(self, found: Iterable[MetadataItem] = ()) -> list[MetadataItem]:
        """Metadata that would be written with placeholder values, as it is neither entered nor found in the input."""
        return find_unset_metadata(fill_unset_metadata(self.metadata_entries, found))
    def focus_entry(self, item: MetadataItem):
        """Move keyboard focus to the row for item, so the user can press F2 to edit it."""
        if not self._required_metadata.focus_item(item) and not self._additional_metadata.focus_item(item):
            self._required_metadata.setFocus()
    def _producer_item(self) -> Producer | None:
        return next((e for e in self._required_metadata.metadata_entries if isinstance(e, Producer)), None)
    def _restore_producer(self):
        """Fill in the producer used last time, so it only has to be typed once."""
        remembered = self._settings.value(METADATA_PRODUCER_KEY, "")
        if remembered and (producer := self._producer_item()) is not None:
            producer.value = str(remembered)
    @Slot()
    def _remember_producer(self):
        producer = self._producer_item()
        if producer is not None and (value := str(producer.value).strip()) and value != "-":
            self._settings.setValue(METADATA_PRODUCER_KEY, value)