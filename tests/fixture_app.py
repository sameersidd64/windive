"""A small window the desktop test drives. Writes what happened to a JSON file."""

import json
import sys

from PySide6.QtWidgets import QApplication, QFormLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QWidget

out = sys.argv[1]
app = QApplication([])
w = QWidget()
w.setWindowTitle("WinDive Fixture")
name, password, notes = QLineEdit(), QLineEdit("hunter2-secret"), QPlainTextEdit()
password.setEchoMode(QLineEdit.EchoMode.Password)
for widget, label in ((name, "Title"), (password, "Password"), (notes, "Notes")):
    widget.setAccessibleName(label)
count, sent = QPushButton("Count up"), QPushButton("Send message")
label = QLabel("Count: 0")
state = {"count": 0, "sent": 0}


def save():
    state.update(name=name.text(), password=password.text(), notes=notes.toPlainText())
    with open(out, "w", encoding="utf-8") as f:
        json.dump(state, f)


def bump(key):
    state[key] += 1
    label.setText(f"Count: {state['count']}  Sent: {state['sent']}")
    save()


count.clicked.connect(lambda: bump("count"))
sent.clicked.connect(lambda: bump("sent"))
for widget in (name, password, notes):
    widget.textChanged.connect(save)
form = QFormLayout(w)
for widget in (name, password, notes, count, sent, label):
    form.addRow(widget)
w.resize(520, 420)
w.show()
w.activateWindow()
save()
app.exec()
