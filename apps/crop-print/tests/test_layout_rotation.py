import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from studio.ui.grid_tab import SlotGridTabWidget, SlotPreviewWidget, pil_to_qpixmap
from studio.layout.render import compose_preview, render_sheet, render_template
from studio.layout.settings import Grid, BG_WHITE, FIT_COVER

@pytest.mark.parametrize("angle",[0,90,180,270])
@pytest.mark.parametrize("size",[(240,360),(360,240)])
def test_positions(tmp_path,angle,size):
    app=QApplication.instance() or QApplication([])
    grid=Grid(80,48,2,8,8,12,8)
    paths=[]
    for i in range(8):
        p=tmp_path/f"{i}.png"
        Image.new("RGB",(80,48),(20*i,90,50)).save(p)
        paths.append(p)
    paths[5]=None
    preview,boxes=compose_preview(paths,grid,*size,1,FIT_COVER,BG_WHITE,{},lambda p:Image.open(p).copy(),layout_rot_deg=angle)
    sheet=render_sheet(paths,grid,*size,BG_WHITE,FIT_COVER,layout_rot_deg=angle)
    template=render_template(grid,*size,angle)
    assert sheet.size==preview.size==template.size==(size[::-1] if angle%180 else size)
    widget=SlotPreviewWidget()
    widget.resize(512,553)
    widget.set_preview(pil_to_qpixmap(preview),boxes,[bool(p) for p in paths])
    ox=(widget.width()-preview.width)//2
    oy=(widget.height()-preview.height)//2
    hits=[]
    widget.slotClicked.connect(lambda i,d:hits.append(i))
    widget.emptySlotClicked.connect(hits.append)
    for i,(x,y,r,b) in enumerate(boxes):
        center=((x+r)//2,(y+b)//2)
        assert template.getpixel(center)==(220,38,38)
        if paths[i]:
            assert sheet.getpixel(center)==preview.getpixel(center)==(20*i,90,50)
        else:
            assert sheet.getpixel(center)==(255,255,255)
        for a,c in [(x,y),(r-1,b-1),center]:
            assert widget._hit_slot(QPoint(a+ox,c+oy))==i
        assert widget._hit_slot(QPoint(r+ox,b+oy))==-1
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton,pos=QPoint(center[0]+ox,center[1]+oy))
    assert hits==list(range(8))
    widget.close()

def test_full_turn(tmp_path,monkeypatch):
    monkeypatch.setenv('APPDATA',str(tmp_path))
    app=QApplication.instance() or QApplication([])
    tab=SlotGridTabWidget()
    tab.resize(1320,840)
    tab.show()
    app.processEvents()
    p=tmp_path/'sample.png'
    Image.new('RGB',(140,90),'green').save(p)
    tab.load_images([p])
    tab.slot_rotations={(0,0):90}
    tab.sheet_rotations={1:180}
    tab.redraw()
    initial=tab.pv_widget._slot_boxes.copy()
    for angle in [90,180,270,0]:
        QTest.mouseClick(tab.pv_widget,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,QPoint(3,3))
        assert tab.sheet_rotations.get(0,0)==angle
        assert tab.sheet_rotations[1]==180
        assert tab.slot_rotations=={(0,0):90}
        pm=tab.pv_widget._pixmap
        assert pm.width()<=tab.pv_widget.width() and pm.height()<=tab.pv_widget.height()
    assert tab.pv_widget._slot_boxes==initial
    tab.close()

