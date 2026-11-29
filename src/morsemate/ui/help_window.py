"""Offline searchable Help viewer (Markdown) with live keyword highlighting."""
from __future__ import annotations

import re
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QSplitter, QTextBrowser, QTextEdit, QVBoxLayout)

from ..paths import assets_dir


@dataclass
class HelpSection:
    title: str
    level: int
    body: str


def load_help_markdown() -> str:
    return (assets_dir() / "help" / "help.md").read_text(encoding="utf-8")


def index_sections(markdown: str) -> list[HelpSection]:
    sections: list[HelpSection] = []
    cur: HelpSection | None = None
    for line in markdown.splitlines():
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            cur = HelpSection(m.group(2).strip(), len(m.group(1)), "")
            sections.append(cur)
        elif cur is not None:
            cur.body += line + "\n"
    return sections


def search_sections(sections: list[HelpSection], query: str) -> list[HelpSection]:
    words = [w for w in query.lower().split() if w]
    if not words:
        return sections
    hits = []
    for s in sections:
        hay = (s.title + " " + s.body).lower()
        if all(w in hay for w in words):
            hits.append(s)
    return hits


class HelpWindow(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("VU3INI MorseMate - Help")
        self.resize(980, 680)
        self.markdown = load_help_markdown()
        self.sections = index_sections(self.markdown)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Search:"))
        self.search = QLineEdit()
        self.search.setObjectName("HelpSearch")
        self.search.setPlaceholderText("Type to search help (e.g. FTDX10 CAT, macro, ADIF, OOM)...")
        self.search.setClearButtonEnabled(True)
        top.addWidget(self.search, 1)
        self.count = QLabel("")
        top.addWidget(self.count)
        lay.addLayout(top)
        split = QSplitter(Qt.Horizontal)
        self.toc = QListWidget()
        self.toc.setObjectName("HelpToc")
        self.view = QTextBrowser()
        self.view.setObjectName("HelpView")
        self.view.setOpenExternalLinks(True)
        self.view.setMarkdown(self.markdown)
        split.addWidget(self.toc)
        split.addWidget(self.view)
        split.setSizes([260, 720])
        lay.addWidget(split, 1)
        self.search.textChanged.connect(self.apply_search)
        self.toc.itemClicked.connect(self._goto)
        self.apply_search("")

    def apply_search(self, text: str) -> None:
        hits = search_sections(self.sections, text)
        self.toc.clear()
        for s in hits:
            item = QListWidgetItem(("    " * (s.level - 1)) + s.title)
            item.setData(Qt.UserRole, s.title)
            self.toc.addItem(item)
        self._highlight(text)
        if text.strip():
            self.count.setText(f"{len(hits)} section(s)")
            if hits:
                self._scroll_to(hits[0].title)
        else:
            self.count.setText("")

    def _highlight(self, text: str) -> list:
        selections = []
        doc: QTextDocument = self.view.document()
        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#ffb347"))
        fmt.setForeground(QColor("#111111"))
        for word in [w for w in text.split() if len(w) >= 2]:
            cur = QTextCursor(doc)
            while True:
                cur = doc.find(word, cur)
                if cur.isNull():
                    break
                sel = QTextEdit.ExtraSelection()
                sel.cursor = cur
                sel.format = fmt
                selections.append(sel)
        self.view.setExtraSelections(selections)
        self.highlight_count = len(selections)
        return selections

    def _scroll_to(self, title: str) -> None:
        cur = self.view.document().find(title)
        if not cur.isNull():
            self.view.setTextCursor(cur)
            self.view.ensureCursorVisible()

    def _goto(self, item: QListWidgetItem) -> None:
        self._scroll_to(item.data(Qt.UserRole))
