"""User-selected desktop programs. No application-specific Python dependencies."""
from pathlib import Path
import subprocess

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QGridLayout,
                               QLabel, QLineEdit, QMenu, QPushButton)

from studio.data.storage import load_session, save_session


class ExternalApps(QMenu):
    def __init__(self, window):
        super().__init__("Ứng dụng ngoài", window)
        self.host = window
        self.aboutToShow.connect(self.refresh)

    def refresh(self):
        self.clear()
        self.addAction("Mở Photo Master và sao chép đường dẫn ảnh", self.open_master)
        self.addAction("Chọn PhotoMaster.exe…", lambda: self.choose("photo_master"))
        self.addSeparator()
        program = load_session().get("external_editor")
        name = Path(program).stem if program else "ứng dụng khác…"
        self.addAction(f"Mở ảnh bằng {name}", self.open_editor)
        self.addAction("Chọn ứng dụng khác…", lambda: self.choose("external_editor"))
        self.addSeparator()
        self.addAction("Quản lý liên kết…", self.manage)

    def manage(self):
        dialog = QDialog(self.host)
        dialog.setWindowTitle("Ứng dụng ngoài")
        dialog.setMinimumWidth(540)
        grid = QGridLayout(dialog)
        current = load_session()
        fields = {}

        def browse(edit, title):
            path, _ = QFileDialog.getOpenFileName(dialog, title, edit.text(), "Ứng dụng Windows (*.exe)")
            if path:
                edit.setText(path)

        for row, (key, label) in enumerate((("photo_master", "Photo Master"),
                                             ("external_editor", "Ứng dụng khác"))):
            field = QLineEdit(current.get(key, ""))
            field.setReadOnly(True)
            field.setPlaceholderText("Chưa liên kết")
            fields[key] = field
            button = QPushButton("Chọn…")
            button.clicked.connect(lambda checked=False, f=field, t=label: browse(f, t))
            clear = QPushButton("Bỏ")
            clear.clicked.connect(field.clear)
            for column, item in enumerate((QLabel(label), field, button, clear)):
                grid.addWidget(item, row, column)
        grid.addWidget(QLabel("Photo Master dùng đường dẫn sao chép. Ứng dụng khác nhận tệp qua dòng lệnh."), 2, 0, 1, 4)
        buttons = QDialogButtonBox()
        buttons.addButton("Lưu", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Hủy", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        grid.addWidget(buttons, 3, 0, 1, 4)
        if dialog.exec():
            save_session({key: field.text() for key, field in fields.items()})
        dialog.deleteLater()

    def choose(self, key):
        title = "Chọn PhotoMaster.exe" if key == "photo_master" else "Chọn chương trình mở ảnh"
        target, _ = QFileDialog.getOpenFileName(self.host, title, "", "Ứng dụng Windows (*.exe)")
        if target:
            save_session({key: target})
        return target

    def forget(self):
        save_session({"photo_master": "", "external_editor": ""})
        self.host.statusBar().showMessage("Đã bỏ liên kết ứng dụng ngoài.")

    def images(self):
        if self.host.tabs.currentIndex() == 0:
            item = self.host.crop_tab.cur
            files = [item.out or item.path] if item else []
        else:
            grid = self.host.grid_tab
            files = [grid.images[i] for i in grid.list_widget.rows()]
        return [str(p.resolve()) for p in files if p.is_file()]

    def launch(self, key, args):
        program = load_session().get(key)
        if not program or not Path(program).is_file():
            program = self.choose(key)
        if not program:
            return False
        try:
            subprocess.Popen([program, *args], cwd=str(Path(program).parent), shell=False)
        except OSError as exc:
            self.host.statusBar().showMessage(f"Không mở được ứng dụng: {exc}")
            return False
        return True

    def open_master(self):
        files = self.images()
        if not files:
            self.host.statusBar().showMessage("Hãy mở ảnh hoặc chọn ảnh nguồn trong Xếp phôi.")
            return
        # Photo Master accepts mode flags only. Its Open dialog accepts quoted paths.
        if self.launch("photo_master", ["--standalone"]):
            text = files[0] if len(files) == 1 else " ".join(f'"{p}"' for p in files)
            QGuiApplication.clipboard().setText(text)
            self.host.statusBar().showMessage("Trong Photo Master, nhấn Ctrl+O, Ctrl+V rồi Enter.")

    def open_editor(self):
        files = self.images()
        if not files:
            self.host.statusBar().showMessage("Hãy mở ảnh hoặc chọn ảnh nguồn trong Xếp phôi.")
        elif self.launch("external_editor", files):
            self.host.statusBar().showMessage(f"Đã gửi {len(files)} đường dẫn ảnh.")
