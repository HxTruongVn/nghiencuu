"""Source rows are selected for editing independently from the print filter."""
from PyQt6.QtCore import Qt, QSize, QPoint, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap, QImageReader
from PyQt6.QtWidgets import QApplication, QFrame, QListWidget, QListWidgetItem, QAbstractItemView

class SourceList(QListWidget):
    moved = pyqtSignal(list, int)

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._origin = None
        self._dragging = False
        self._marker = QFrame(self.viewport())
        self._marker.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._marker.setStyleSheet("background: #1672e3")
        self._marker.hide()
        self._scroll = QTimer(self)
        self._scroll.setInterval(100)
        self._scroll.timeout.connect(self._scroll_edge)
        self.setIconSize(QSize(54, 38))
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self._icons = QTimer(self)
        self._icons.setSingleShot(True)
        self._icons.timeout.connect(self.fill_visible)
        self.verticalScrollBar().valueChanged.connect(lambda _: self._icons.start(40))

    def populate(self, paths):
        self.cancel_move()
        self.clear()
        for i, path in enumerate(paths, 1):
            item = QListWidgetItem(f"{i:>3}   {path.name}")
            item.setSizeHint(QSize(120, 42))
            item.setToolTip(str(path))
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
            self.addItem(item)
        self._icons.start(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._icons.start(30)

    def fill_visible(self):
        first = max(0, self.indexAt(QPoint(2, 2)).row())
        for row in range(first, min(self.count(), first+self.viewport().height()//42+2)):
            item = self.item(row)
            if not item.icon().isNull():
                continue
            reader = QImageReader(item.data(Qt.ItemDataRole.UserRole))
            reader.setAutoTransform(True)
            if reader.size().isValid():
                reader.setScaledSize(reader.size().scaled(self.iconSize(), Qt.AspectRatioMode.KeepAspectRatio))
            image = reader.read()
            if not image.isNull():
                item.setIcon(QIcon(QPixmap.fromImage(image)))

    def rows(self):
        return sorted(x.row() for x in self.selectedIndexes())

    def mousePressEvent(self, event):
        self.cancel_move()
        point = event.position().toPoint()
        item = self.itemAt(point)
        if event.button() == Qt.MouseButton.LeftButton and item:
            self._origin = point
            self._held = item.isSelected() and len(self.rows()) > 1 and not event.modifiers()
            if self._held:
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._origin is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return super().mouseMoveEvent(event)
        pos = event.position().toPoint()
        if not self._dragging:
            if (pos-self._origin).manhattanLength() < QApplication.startDragDistance():
                return
            self._dragging = True
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            self._scroll.start()
        self._point = pos
        self._show_target()

    def _scroll_edge(self):
        bar = self.verticalScrollBar()
        y = self._point.y()
        if y < 18 or y > self.viewport().height()-18:
            bar.setValue(bar.value()+(-1 if y < 18 else 1))
            self._show_target()

    def _show_target(self):
        view = self.viewport()
        y = max(0, min(self._point.y(), view.height()-1))
        item = self.itemAt(QPoint(4,y))
        if item is None:
            self._target = self.count()
            top = self.visualItemRect(self.item(self.count()-1)).bottom()+1 if self.count() else 0
        else:
            rect = self.visualItemRect(item)
            below = y > rect.center().y()
            self._target = self.row(item) + int(below)
            top = rect.bottom()+1 if below else rect.top()
        self._marker.setGeometry(0,max(0,min(top-1,view.height()-3)),view.width(),3)
        self._marker.show()
        self._marker.raise_()

    def cancel_move(self):
        self._origin = None
        self._dragging = False
        self._scroll.stop()
        self._marker.hide()
        self.viewport().unsetCursor()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self._origin is not None:
            self.cancel_move()
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._origin is not None:
            if self._dragging:
                self._point = event.position().toPoint()
                self._show_target()
                rows, target = self.rows(), self._target
                self.cancel_move()
                if self.viewport().rect().contains(self._point):
                    self.moved.emit(rows, target)
                return
            if self._held:
                self.clearSelection()
                self.setCurrentItem(self.itemAt(self._origin))
            self.cancel_move()
        super().mouseReleaseEvent(event)
