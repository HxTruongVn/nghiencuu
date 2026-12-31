from pathlib import Path
from threading import Event
from PySide6.QtCore import QThread,Signal
from PySide6.QtWidgets import (QDialog,QLabel,QVBoxLayout,QGridLayout,QPushButton,
                             QProgressBar,QMessageBox,QFileDialog)
from studio.detect import models
from studio.resources import manager as store

class InstallThread(QThread):
    progress=Signal(int,str)
    def __init__(self,model,local):
        super().__init__()
        self.model,self.local=model,local
        self.stop=Event()
        self.error=''

    def run(self):
        try:
            if self.model is None:
                store.ensure_ai(self.progress.emit,self.stop)
            else:
                store.install(self.model,self.progress.emit,self.stop,self.local)
        except Exception as exc:
            self.error=str(exc) or type(exc).__name__

class ModelManager(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.job=None
        self.changed=False
        self.setWindowTitle('Quản lý mô hình nhận diện')
        self.resize(670,310)
        layout=QVBoxLayout(self)
        hint=QLabel('Tài liệu: YOLO11 tìm từng tờ, DocAligner tìm góc. Cài cả hai để đối chiếu. Chỉ tải khi bạn chọn.\n'
                    'Ảnh được xử lý tại máy. Có thể dùng Cắt thủ công và Xếp phôi khi chưa cài mô hình.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.grid=QGridLayout()
        layout.addLayout(self.grid)
        self.bar=QProgressBar()
        self.bar.hide()
        layout.addWidget(self.bar)
        self.note=QLabel(str(store.WEIGHTS))
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.engine=QPushButton('Chỉ cài ONNX Runtime để thử tệp ONNX riêng')
        self.engine.clicked.connect(lambda:self.start(None))
        layout.addWidget(self.engine)
        self.stop=QPushButton('Hủy tải')
        self.stop.clicked.connect(self.cancel)
        self.stop.hide()
        layout.addWidget(self.stop)
        self.done_button=QPushButton('Đóng')
        self.done_button.clicked.connect(self.accept)
        layout.addWidget(self.done_button)
        self.refresh()

    def refresh(self):
        self.engine.setVisible(not store.has_ai())
        g=self.grid
        while g.count():
            w=g.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        for j,text in enumerate(['Mô hình','Gói tải','Trạng thái','Thao tác']):
            g.addWidget(QLabel('<b>'+text+'</b>'),0,j)
        available = [m for m in (*models.DOCUMENT_MODELS, *models.REGISTRY) if m.key in store.CATALOG]
        for row,m in enumerate(available,1):
            spec=store.CATALOG[m.key]
            valid=store.installed(m)
            ready=store.ready(m)
            status=('Đang bật' if ready else 'Đã tắt' if store.has_ai() else 'Thiếu thư viện') if valid else ('Sai phiên bản' if m.path.exists() else 'Chưa cài')
            for col,text in enumerate([spec['name'],f"{spec.get('display_mb', spec['bytes']/1e6):.1f} MB",status]):
                label=QLabel(text)
                label.setToolTip(spec['url'])
                g.addWidget(label,row,col)
            def button(col,text,fn):
                b=QPushButton(text)
                b.setAutoDefault(False)
                b.clicked.connect(lambda checked=False,fn=fn,m=m:fn(m))
                g.addWidget(b,row,col)
            if valid and store.has_ai():
                button(3,'Tắt' if ready else 'Bật',self.toggle)
            else:
                button(3,'Cài thư viện' if valid else 'Tải',self.start)
                if not valid:
                    button(4,'Từ tệp…',self.pick)
            if m.path.exists():
                button(5,'Gỡ',self.remove)

    def toggle(self,m):
        try:
            store.enable(m,store.disabled(m))
            self.changed=True
            self.refresh()
        except OSError as exc:
            self.note.setText(str(exc))

    def remove(self,m):
        if QMessageBox.question(self,'Gỡ mô hình',f'Xóa tệp {m.path} trên máy?',defaultButton=QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        try:
            store.remove(m)
            self.changed=True
            self.refresh()
        except OSError as exc:
            self.note.setText(str(exc))

    def pick(self,m):
        file,_=QFileDialog.getOpenFileName(self,'Chọn mô hình đúng phiên bản trong danh mục','','ONNX (*.onnx)')
        if file:self.start(m,Path(file))

    def start(self,m,local=None):
        if self.job:return
        if m and m.path.exists() and not store.installed(m):
            if QMessageBox.question(self,'Thay mô hình',f'Thay tệp không khớp {m.path} sau khi kiểm tra bản mới?',defaultButton=QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
                return
        self.job=InstallThread(m,local)
        self.job.progress.connect(self.progress)
        self.job.finished.connect(self.finish)
        self.engine.setEnabled(False)
        self.done_button.setEnabled(False)
        for i in range(self.grid.count()):
            self.grid.itemAt(i).widget().setEnabled(False)
        self.stop.setEnabled(True)
        self.stop.show()
        self.bar.show()
        self.job.start()

    def progress(self,n,text):
        self.bar.setRange(0,100 if n>=0 else 0)
        if n>=0:self.bar.setValue(n)
        if not self.job or not self.job.stop.is_set():self.note.setText(text)

    def cancel(self):
        if self.job:
            self.job.stop.set()
            self.stop.setEnabled(False)
            self.note.setText('Đang hủy sau khi bước hiện tại kết thúc…')

    def finish(self):
        job=self.job
        self.job=None
        self.engine.setEnabled(True)
        self.done_button.setEnabled(True)
        self.stop.hide()
        self.bar.hide()
        self.changed=True
        self.refresh()
        self.note.setText(job.error or ('Đã cài, kiểm tra và bật '+store.CATALOG[job.model.key]['name'] if job.model else 'Đã cài ONNX Runtime.'))
        job.deleteLater()

    def reject(self):
        if self.job:self.cancel()
        else:super().reject()

    def closeEvent(self,event):
        if self.job:
            self.cancel()
            event.ignore()
        else:super().closeEvent(event)
