"""A full-screen sample app for live_model.py. Writes its state to a JSON file."""

import json
import sys

from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

SITES = (
    "Abu Nuhas, Blue Hole, Brothers, Cape Kri, Daedalus, Darwin Arch, Elphinstone, Gordon Rocks, Jackson Reef, "
    "Manta Point, Navy Pier, Panorama Reef, Ras Mohammed, Richelieu Rock, Sail Rock, Shark Point, Silfra, Sipadan, "
    "Thistlegorm, Tubbataha, USAT Liberty, Yongala, Zabargad, Zenobia"
).split(", ")

app = QApplication([])
app.setStyleSheet("* { font-size: 17px } QListWidget { max-height: 230px }")
w = QWidget()
w.setWindowTitle("Dive report")
state = {"saved": 0, "sent": 0}
title, priority, urgent, sites, notes = QLineEdit(), QComboBox(), QCheckBox("Urgent"), QListWidget(), QPlainTextEdit()
priority.addItems(["Low", "Normal", "High"])
sites.addItems(SITES)
for widget, name in ((title, "Title"), (priority, "Priority"), (sites, "Dive sites"), (notes, "Notes")):
    widget.setAccessibleName(name)
status = QLabel("Nothing saved yet")


def save() -> None:
    item = sites.currentItem()
    state.update(
        title=title.text(),
        priority=priority.currentText(),
        urgent=urgent.isChecked(),
        site=item.text() if item else "",
        notes=notes.toPlainText(),
    )
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(state, f)


def bump(key: str) -> None:
    state[key] += 1
    status.setText(f"Draft saved {state['saved']} times. Report sent {state['sent']} times.")
    save()


details = QWidget()
form = QFormLayout(details)
for name, widget in (("Title", title), ("Priority", priority), ("", urgent), ("Dive site", sites)):
    form.addRow(name, widget)
tabs = QTabWidget()
tabs.addTab(details, "Details")
tabs.addTab(notes, "Notes")
draft, send = QPushButton("Save draft"), QPushButton("Send report")
draft.clicked.connect(lambda: bump("saved"))
send.clicked.connect(lambda: bump("sent"))
title.textChanged.connect(save)
priority.currentIndexChanged.connect(save)
urgent.toggled.connect(save)
sites.currentItemChanged.connect(save)
notes.textChanged.connect(save)
row = QHBoxLayout()
row.addWidget(status, 1)
row.addWidget(draft)
row.addWidget(send)
page = QVBoxLayout(w)
page.setContentsMargins(160, 60, 160, 60)
page.addWidget(QLabel("Dive report"))
page.addWidget(tabs, 1)
page.addLayout(row)
w.showFullScreen()
save()
app.exec()
