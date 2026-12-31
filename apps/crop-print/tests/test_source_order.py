import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PIL import Image
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt,QPoint
from studio.ui.grid_tab import SlotGridTabWidget, make_grid
import pytest

@pytest.fixture
def grid(tmp_path,monkeypatch):
    monkeypatch.setenv('APPDATA',str(tmp_path))
    app=QApplication.instance() or QApplication([])
    tab=SlotGridTabWidget()
    tab.resize(1420,930)
    tab.show()
    tab._set_val('dpi','72')
    tab.ed_out_dir.setText(str(tmp_path/'out'))
    paths=[]
    for i in range(1,16):
        p=tmp_path/f'{i:02}.png'
        Image.new('RGB',(120,80),(i*15,45,85)).save(p)
        paths.append(p)
    tab.load_images(paths)
    QTest.qWait(100)
    yield tab
    tab.close()

def drag(w,start,end,below=False):
    v=w.viewport()
    src=w.visualItemRect(w.item(start)).center()
    box=w.visualItemRect(w.item(end))
    dest=QPoint(src.x(),box.bottom()-3 if below else box.top()+3)
    assert v.rect().contains(src) and v.rect().contains(dest)
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=src)
    QTest.mouseMove(v,dest)
    QTest.mouseRelease(v,Qt.MouseButton.LeftButton,pos=dest)
    QTest.qWait(20)

def nums(items):
    return [int(p.stem) for p in items]

def test_drag_preview_and_export(grid):
    w=grid.list_widget
    assert not w.item(0).icon().isNull()
    drag(w,1,0)
    drag(w,5,2)
    drag(w,5,3)
    assert nums(grid.images)[:6]==[2,1,6,5,3,4]
    assert not grid.ed_pages.text() and len(grid.selected_images())==15
    w.clearSelection()
    for row in [0,1,2,3,9,10,11,12,13,14]:
        w.item(row).setSelected(True)
    grid.only_selected()
    expected=[2,1,6,5,10,11,12,13,14,15]
    assert nums(grid.selected_images())==expected
    preview=grid.pv_widget
    for i,(x,y,r,b) in enumerate(preview._slot_boxes):
        assert preview._pixmap.toImage().pixelColor((x+r)//2,(y+b)//2).red()==15*expected[i]
    grid.start_export()
    for _ in range(200):
        if not grid.working:break
        QTest.qWait(20)
    assert len(grid.last_saved)==2
    g=make_grid(grid.settings())
    for i,n in enumerate(expected):
        with Image.open(grid.last_saved[i//8]) as im:
            x,y,r,b=g.rect(i%8)
            assert im.getpixel(((x+r)//2,(y+b)//2))[0]==15*n

def test_group_undo_append(grid):
    w=grid.list_widget
    w.item(0).setSelected(True)
    w.item(2).setSelected(True)
    drag(w,0,4,True)
    assert nums(grid.images)[:5]==[2,4,5,1,3]
    assert w.rows()==[3,4]
    grid.undo_order()
    assert nums(grid.images)==list(range(1,16))
    grid.nudge(1)
    assert nums(grid.images)[:4]==[2,4,1,3]
    grid.load_images([grid.images[0]],append=True)
    assert nums(grid.images)[:4]==[2,4,1,3]

def test_filter_follows_photos(grid):
    grid.ed_pages.setText('2,4,4,9')
    grid.apply_filter()
    drag(grid.list_widget,3,0)
    assert nums(grid.selected_images())==[4,4,2,9]
    grid.undo_order()
    assert nums(grid.selected_images())==[2,4,4,9]
    grid.all_sources()
    assert len(grid.selected_images())==15

def test_scroll_and_cancel(grid):
    # Ensure the list actually overflows, even with compact source controls.
    grid.list_widget.setFixedHeight(300)
    QApplication.processEvents()
    assert grid.list_widget.verticalScrollBar().maximum() > 0
    w=grid.list_widget
    v=w.viewport()
    pos=w.visualItemRect(w.item(0)).center()
    dst=QPoint(pos.x(),v.height()-3)
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=pos)
    QTest.mouseMove(v,dst)
    QTest.qWait(350)
    assert w.verticalScrollBar().value()>0
    QTest.keyClick(w,Qt.Key.Key_Escape)
    QTest.mouseRelease(v,Qt.MouseButton.LeftButton,pos=dst)
    assert nums(grid.images)==list(range(1,16))
    assert not w._scroll.isActive()

