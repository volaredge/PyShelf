"""Exercise table edits, comments, file I/O and handoff to other pages."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QComboBox, QFileDialog, QLineEdit, QMessageBox

from pyshelf.app import make_app
from pyshelf.ui.pages.projects import send
from tests.full_profile import full_window as Window


def run():
    app = make_app()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        w = Window(QSettings(str(root / "ui.ini"), QSettings.IniFormat), paths=[])
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        app.processEvents()
        w.navigate(11)
        e = w.editor
        text = "# 示例\nrequests>=2.0,<3  # HTTP\n# PySide6==6.5.0\n"
        source = root / "requirements.txt"
        source.write_text(text, encoding="utf-8-sig")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")):
            e.open_file()
        assert e.t.rowCount() == 2 and e.text() == text
        e.t.item(1, 0).setCheckState(Qt.Checked)
        e.t.item(1, 2).setText("6.8.1")
        assert "PySide6==6.8.1" in e.text()
        e.input.setText("foo[bar]")
        e.append()
        e.t.item(2, 2).setText("1.0")
        assert "foo[bar]==1.0" in e.text()
        e.t.editItem(e.t.item(2, 1))
        app.processEvents()
        combo = e.t.findChild(QComboBox)
        assert combo is not None
        combo.setCurrentText(">=")
        combo.activated.emit(combo.currentIndex())
        e.t.setFocus()
        app.processEvents()
        assert "foo[bar]>=1.0" in e.text()
        e.search.setText("foo")
        assert e.t.isRowHidden(0) and not e.t.isRowHidden(2)
        e.t.selectRow(2)
        e.remove()
        assert len(e.rows) == 2
        e.revert()
        e.search.clear()
        e.switch()
        e.raw.appendPlainText("requests>=2.0,<3")
        e.switch()
        e.batch("dedup")
        assert len(e.rows) == 3
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            assert not e.replace("")
            assert not w.close()
        new = root / "new.txt"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(new), "")):
            assert e.save(True)
        assert new.read_text(encoding="utf8") == e.text()
        assert source.read_text(encoding="utf-8-sig") == text
        e.t.setCurrentCell(0, 5)
        e.t.editItem(e.t.item(0, 5))
        app.processEvents()
        field = e.t.findChild(QLineEdit)
        assert field is not None
        field.setText("保存时提交")
        field.setFocus()
        assert e.save()
        assert "保存时提交" in new.read_text(encoding="utf8")
        e.forward("repository")
        assert w.stack.currentIndex() == 7 and "foo[bar]" in w.repository.specs.toPlainText()
        send(w.projects, "editor", "abc==1")
        assert w.stack.currentIndex() == 11 and e.text() == "abc==1"
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            assert w.close()
        print("Editor UI passed.")


if __name__ == "__main__":
    run()
