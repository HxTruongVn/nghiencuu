"""Small pinned SVG subset with Qt theme colors and live shortcut tooltips."""
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractButton

from studio.ui.theme import THEMES

try:
    from PySide6.QtSvg import QSvgRenderer
except ImportError:  # keep text controls usable if a distribution lost QtSvg
    QSvgRenderer = None

ASSETS = Path(__file__).resolve().parent / "assets" / "lucide"


@lru_cache(maxsize=160)
def themed_icon(name: str, theme: str, size: int = 18, primary: bool = False) -> QIcon:
    result = QIcon()
    if QSvgRenderer is None or not name.replace("-", "").isalnum():
        return result
    try:
        source = (ASSETS / f"{name}.svg").read_bytes()
    except OSError:
        return result
    palette = THEMES.get(theme, THEMES["light"])
    colors = (
        (QIcon.Mode.Normal, QIcon.State.Off, palette["btn_text"] if primary else palette["text"]),
        (QIcon.Mode.Normal, QIcon.State.On, palette["btn_text"]),
        (QIcon.Mode.Disabled, QIcon.State.Off, palette["disabled_text"]),
        (QIcon.Mode.Disabled, QIcon.State.On, palette["disabled_text"]),
    )
    for mode, state, color in colors:
        svg = QSvgRenderer(QByteArray(source.replace(b"currentColor", color.encode("ascii"))))
        if not svg.isValid():
            return QIcon()
        for ratio in (1, 2):
            px = size * ratio
            pixmap = QPixmap(px, px)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            svg.render(painter, QRectF(0, 0, px, px))
            painter.end()
            pixmap.setDevicePixelRatio(ratio)
            result.addPixmap(pixmap, mode, state)
    return result


def _keys_for(button, dispatcher):
    """Resolve by actual command label(s), never invent a shortcut."""
    if dispatcher is None:
        return tuple(button.property("uiIconFallbackKeys") or ())
    refs = set(button.property("uiIconRefs") or ())
    tab = button.property("uiIconTab")
    result = []
    for key, bindings in dispatcher.by_key.items():
        for binding in bindings:
            if tab is not None and tab >= 0 and binding.tab is not None and binding.tab != tab:
                continue
            label = (binding.target.property("commandTitle")
                     or binding.target.property("commandLabel"))
            if label in refs and key not in result:
                result.append(key)
                break
    return tuple(result)


def _refresh_button(button, theme, dispatcher=None):
    name = button.property("uiIconName")
    if not name:
        return
    size = int(button.property("uiIconSize") or 18)
    icon = themed_icon(name, theme, size, bool(button.property("uiIconPrimary")))
    button.setIcon(icon)
    button.setIconSize(QSize(size, size))
    caption = button.property("uiIconCaption")
    keys = _keys_for(button, dispatcher)
    button.setProperty("uiIconKeys", list(keys))
    shown = {"PgUp": "Page Up", "PgDown": "Page Down", "Return": "Enter", "Esc": "Esc"}
    display_keys = list(dict.fromkeys(shown.get(k, k) for k in keys))
    title = caption + (" (" + " / ".join(display_keys) + ")" if display_keys else "")
    description = button.property("uiIconDescription") or ""
    button.setToolTip(title + ("\n" + description if description else ""))
    if button.property("uiIconOnly"):
        # Keep a visible fallback label when QtSvg or the asset is absent.
        button.setText(button.property("uiIconFallbackText") if icon.isNull() else "")


def set_icon(button, name, caption, *, refs=(), fallback_keys=(), description="",
             only=False, primary=False, size=18, tab=None):
    button.setProperty("uiIconName", name)
    button.setProperty("uiIconCaption", caption)
    button.setProperty("uiIconDescription", description)
    button.setProperty("uiIconRefs", [refs] if isinstance(refs, str) else list(refs))
    button.setProperty("uiIconFallbackKeys", list(fallback_keys))
    button.setProperty("uiIconOnly", only)
    button.setProperty("uiIconPrimary", primary)
    button.setProperty("uiIconSize", size)
    button.setProperty("uiIconTab", -1 if tab is None else tab)
    if only:
        button.setAccessibleName(caption)
        button.setProperty("uiIconFallbackText", button.text() or caption)
    _refresh_button(button, "light")
    return button


def refresh_icons(window, theme):
    dispatcher = getattr(window, "shortcut_mode", None)
    for button in window.findChildren(QAbstractButton):
        _refresh_button(button, theme, dispatcher)
