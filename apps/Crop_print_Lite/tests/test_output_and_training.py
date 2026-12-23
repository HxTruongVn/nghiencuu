import json
from PIL import Image
from studio.data.training import log_training_sample
from studio.detect.pipeline import gather_candidates
from studio.imaging.files import crop_and_warp, write_image
from studio.layout.settings import Settings, make_grid, canvas_px
from studio.layout.render import render_sheet, save_sheet
from tools.synthetic_cases import cases


def test_crop_to_grid_export(tmp_path):
    _,img,q=next(cases())
    result=crop_and_warp(img,q,"CCCD",150)
    source=tmp_path/"crop.jpg"
    write_image(source,result,dpi=150)
    s=Settings(dpi=150,count=2)
    g=make_grid(s)
    w,h=canvas_px(s)
    sheet=render_sheet([source,source],g,w,h,s.bg,s.fit)
    for fmt,ext in [("PNG","png"),("JPG","jpg"),("TIFF","tif")]:
        path=tmp_path/f"sheet.{ext}"
        save_sheet(sheet,path,fmt,s.dpi,s.quality)
        with Image.open(path) as saved:
            assert saved.size==(w,h)


def test_training_log(tmp_path):
    _,img,q=next(cases())
    cands,_=gather_candidates(img,"CCCD","auto")
    p=log_training_sample(tmp_path/"dataset",tmp_path/"photo.jpg",img,q,
                          template="CCCD",touched=True,cands=cands,model_key="auto")
    label=json.loads(p.read_text(encoding="utf-8"))
    assert label["schema_version"]==2 and label["candidates"]
    assert label["auto_iou"]>.95
    assert (tmp_path/"dataset"/label["image"]).is_file()
