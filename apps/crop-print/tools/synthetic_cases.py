"""Ảnh nhân tạo, có nhãn góc chính xác; không đại diện cho ảnh người dùng."""
from __future__ import annotations
import cv2
import numpy as np


def cases():
    h,w=720,960
    rng=np.random.default_rng(42)
    shapes = [
        ("paper_clear", [[170,100],[780,120],[800,608],[150,590]], (230,232,237),(55,65,75)),
        ("portrait_perspective", [[350,50],[690,165],[780,660],[145,560]], (230,230,228),(65,75,78)),
        ("dark_card", [[155,160],[760,190],[800,565],[120,535]], (41,75,91),(215,212,207)),
        ("color_same_luma", [[210,105],[815,210],[740,610],[150,545]], (150,100,170),(95,155,95)),
        ("small_card", [[360,230],[650,250],[635,420],[340,400]], (225,230,235),(55,60,65)),
        ("strong_perspective", [[380,85],[590,95],[850,640],[90,630]], (233,235,232),(45,50,50)),
        ("low_contrast", [[170,100],[780,120],[800,608],[150,590]], (126,128,129),(116,118,119)),
    ]
    for name, pts, fg, bg in shapes:
        q=np.array(pts,np.float32)
        img=np.full((h,w,3),bg,np.uint8)
        cv2.fillConvexPoly(img,q.astype(np.int32),fg)
        # Project document text from canonical page into photograph.
        doc=np.full((420,660,3), fg,np.uint8)
        ink=(30,30,30) if sum(fg)>360 else (200,200,200)
        for i,y in enumerate(range(75,350,36)):
            cv2.putText(doc, "DOCUMENT "+str(i), (65,y), cv2.FONT_HERSHEY_SIMPLEX,.7,ink,2)
        source=np.float32([[0,0],[659,0],[659,419],[0,419]])
        H=cv2.getPerspectiveTransform(source,q)
        warped=cv2.warpPerspective(doc,H,(w,h))
        mask=cv2.warpPerspective(np.full((420,660),255,np.uint8),H,(w,h))>0
        img[mask]=warped[mask]
        img=np.clip(img.astype(np.int16)+rng.integers(-3,4,img.shape),0,255).astype(np.uint8)
        yield name,img,q
    # Ambiguous image: both documents are equally plausible.
    img=np.full((h,w,3),70,np.uint8)
    for x,y in [(75,140),(540,160)]:
        cv2.rectangle(img,(x,y),(x+320,y+400),(235,235,235),-1)
        for i in range(5):
            cv2.putText(img,"DATA",(x+40,y+65+i*55),cv2.FONT_HERSHEY_SIMPLEX,1,(40,40,40),2)
    yield "two_documents",img,None
    yield "blank",np.full((h,w,3),130,np.uint8),None
    # Image with matching CCCD ratio, no document visible; don't presume full.
    yield "ratio_only",np.full((540,856,3),125,np.uint8),None
    # Partial document, no complete boundary in the photo.
    img=np.full((h,w,3),65,np.uint8)
    cv2.rectangle(img,(0,100),(710,640),(230,230,230),-1)
    yield "clipped",img,None
