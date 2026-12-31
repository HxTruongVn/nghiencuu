from PySide6.QtCore import Qt,QPointF
from PySide6.QtGui import QColor,QPen,QPolygonF
from studio.detect.boundaries import ordered

def draw(p,result,pos,z,manual):
    def pt(q):
        return pos+QPointF(float(q[0]),float(q[1]))*z
    def pen(color,width=2,dashed=False):
        p.setPen(QPen(QColor(color),width,Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine))
    def polygon(points):
        return QPolygonF([pt(q) for q in points])
    for key,color in [('border','#ff554d'),('excluded','#e995ff')]:
        if result[key]:
            pen(color,4)
            p.drawPoints(polygon(result[key]))
    p.setRenderHint(p.RenderHint.Antialiasing,True)
    if result['quad']:
        pen('#ffd44d',2,True)
        p.drawPolygon(polygon(result['quad']))
    for item in result['lines']:
        pen('#25ee93' if item['support'] else '#50caff',3)
        p.drawLine(*[pt(q) for q in item['ends']])
    pen('#ffd44d',3)
    for q in result['corners']:
        p.drawEllipse(pt(q),5.,5.)
    if manual:
        pen('#ff82c2',3)
        if ordered(manual) is not None:p.drawPolygon(polygon(manual))
        else:p.drawPolyline(polygon(manual))
        for i,q in enumerate(manual):
            p.drawEllipse(pt(q),6.,6.)
            p.drawText(pt(q)+QPointF(9,-6),str(i+1))

