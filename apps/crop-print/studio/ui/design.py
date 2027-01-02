"""Shared controls for both workspaces. Themes are local to Crop Print."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QToolButton, QWidget, QVBoxLayout, QSizePolicy, QTabWidget
from studio.data.storage import load_session, save_session
from studio.ui.theme import THEMES


def section(layout, key, title, body, default=True):
    """Collapsing a section never changes any processing option."""
    card = QWidget()
    card.setObjectName("card")
    box = QVBoxLayout(card)
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(0)
    toggle = QToolButton()
    toggle.setObjectName("section")
    toggle.setText(title)
    toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    toggle.setCheckable(True)
    toggle.setProperty("initial", default)
    preference = "section_" + key
    toggle.setChecked(bool(load_session().get(preference, default)))
    if hasattr(body, "setTitle"):
        body.setTitle("")
        body.setFlat(True)
    box.addWidget(toggle)
    box.addWidget(body)

    def display(on):
        toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        body.setVisible(on)

    display(toggle.isChecked())
    toggle.toggled.connect(display)
    toggle.toggled.connect(lambda on: save_session({preference: on}))
    layout.addWidget(card)
    return toggle


class AdvancedPages(QTabWidget):
    """Only the selected page contributes to the sidebar height."""

    def _fit_height(self, size, content):
        size.setHeight(content.height() + self.tabBar().sizeHint().height() + 6)
        return size

    def sizeHint(self):
        page = self.currentWidget()
        size = super().sizeHint()
        return self._fit_height(size, page.sizeHint()) if page else size

    def minimumSizeHint(self):
        page = self.currentWidget()
        size = super().minimumSizeHint()
        return self._fit_height(size, page.minimumSizeHint()) if page else size


def advanced_panel(owner, scroll, layout, key, pages):
    """Keep each workspace's live editors in one collapsible panel."""
    tabs = AdvancedPages()
    tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    tabs.setObjectName("advancedPages")
    tabs.setDocumentMode(True)
    tabs.tabBar().setExpanding(True)
    for label, page in pages:
        tabs.addTab(page, label)
    owner.advanced_pages = tabs
    owner.settings_scroll = scroll
    toggle = section(layout, key, "Thiết lập nâng cao", tabs, False)
    toggle.setToolTip("Thiết lập nâng cao (Ctrl+,) · " + " / ".join(name for name, _ in pages))
    def reveal():
        if toggle.isChecked() and tabs.isVisible():
            scroll.verticalScrollBar().setValue(toggle.parentWidget().y() - 6)

    def fit_page(*_):
        for index in range(tabs.count()):
            current = tabs.currentIndex() == index
            page = tabs.widget(index)
            page.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred if current else QSizePolicy.Ignored)
            page.updateGeometry()
        tabs.updateGeometry()
        QTimer.singleShot(0, toggle, reveal)

    fit_page()
    tabs.currentChanged.connect(fit_page)
    toggle.toggled.connect(fit_page)
    return toggle


def style(key):
    t = THEMES[key]
    return """
    QWidget {font-family:"Segoe UI","DejaVu Sans"; font-size:12px; color:%(text)s;
             selection-background-color:%(accent)s; selection-color:white;}
    QMainWindow, QWidget#workspace, QMenuBar, QStatusBar, QScrollArea, QWidget#settings,
    QDialog {background:%(bg)s;}
    QMenuBar::item {padding:5px 9px;}
    QMenuBar::item:selected, QMenu::item:selected {background:%(accent)s;color:white;}
    QMenu {background:%(input_bg)s; border:1px solid %(border)s; padding:5px;}
    QMenu::item {padding:6px 20px;}
    QMenu::separator {height:1px;background:%(border)s;margin:4px;}
    QToolTip {background:%(input_bg)s;color:%(text)s;border:1px solid %(border)s;padding:5px;}
    QWidget#bar,QWidget#sources,QWidget#card {background:%(input_bg)s;border-radius:7px;}
    QLabel#heading {font-size:14px;font-weight:600;}
    QLabel#brand {font-size:18px;font-weight:700;}
    QLabel#tag {font-weight:600; padding:5px 10px; background:%(titlebar)s;border-radius:5px;}
    QTabWidget::pane,QScrollArea,QGroupBox:flat {border:0;margin:0;padding:0;}
    QTabWidget#advancedPages QTabBar::tab {background:%(titlebar)s; color:%(text)s;
        padding:6px 5px; border-bottom:2px solid transparent;}
    QTabWidget#advancedPages QTabBar::tab:selected {border-bottom-color:%(accent)s;
        background:%(input_bg)s; font-weight:600;}
    QSplitter::handle {background:%(bg)s;width:7px;}
    QSplitter::handle:hover {background:%(accent)s;}
    QPushButton,QToolButton {background:%(titlebar)s;border:1px solid transparent;
        padding:5px 7px; border-radius:5px; min-height:16px;}
    QPushButton:hover,QToolButton:hover {background:%(titlebar_hover)s;border-color:%(accent)s;}
    QPushButton:pressed,QPushButton:checked,QPushButton#run:enabled {background:%(accent)s;color:white;font-weight:600;}
    QPushButton#run:hover {background:%(accent_hover)s;}
    QPushButton:disabled {background:%(disabled_bg)s;color:%(disabled_text)s;}
    QPushButton#mode {padding:7px 16px;font-size:13px;font-weight:600;}
    QToolButton#section {padding:7px 8px;font-size:13px;font-weight:600;text-align:left;}
    QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QAbstractItemView {
        background:%(input_bg)s;border:1px solid %(border)s; border-radius:4px; padding:4px;}
    QLineEdit:focus,QComboBox:focus {border:1px solid %(accent)s;}
    QHeaderView::section {background:%(titlebar)s;color:%(text)s;padding:5px;border:none;}
    QTableWidget,QListWidget {border:none;padding:0;}
    QTableWidget::item,QListWidget::item {padding:3px;border-bottom:1px solid %(border)s;}
    QAbstractItemView::item:selected {background:%(accent)s;color:white;}
    QProgressBar {background:%(titlebar)s;border:0;border-radius:4px;text-align:center;}
    QProgressBar::chunk {background:%(accent_hover)s;border-radius:4px;}
    QScrollBar:vertical {width:10px;background:%(bg)s;}
    QScrollBar::handle:vertical {background:%(border)s;border-radius:4px;min-height:24px;}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
    QStatusBar {border-top:1px solid %(border)s;}
    """ % t
