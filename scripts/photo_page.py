"""Prepare one photographed PDF page for the existing slicer. Preserve source."""
import argparse
from pathlib import Path
import cv2
import fitz
import numpy as np

def prepare(gray,corners=None):
    if corners is not None:
        pts=np.array(corners,np.float32).reshape(4,2)
        if not cv2.isContourConvex(pts) or cv2.contourArea(pts,oriented=True)<=0:
            raise ValueError("Expected clockwise corners from top left")
        edges=np.linalg.norm(pts-np.roll(pts,-1,axis=0),axis=1)
        w,h=round(max(edges[::2])),round(max(edges[1::2]))
        if min(w,h)<200 or w*h>60000000:raise ValueError("Check page bounds")
        to=np.float32([[0,0],[w-1,0],[w-1,h-1],[0,h-1]])
        gray=cv2.warpPerspective(gray,cv2.getPerspectiveTransform(pts,to),(w,h),flags=cv2.INTER_CUBIC,borderValue=255)
    # Smooth the background only. Keep light marks and avoid binary thresholding.
    size=max(15,round(min(gray.shape)/70)|1)
    bg=cv2.morphologyEx(gray,cv2.MORPH_CLOSE,cv2.getStructuringElement(cv2.MORPH_RECT,(size,size)))
    bg=cv2.GaussianBlur(bg,(size,size),0)
    return cv2.divide(gray,np.maximum(bg,40),scale=250)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("pdf",type=Path)
    p.add_argument("page",type=int)
    p.add_argument("folder",type=Path)
    p.add_argument("--corners",nargs=8,type=float,help="Pixel pairs on source.png, TL TR BR BL")
    a=p.parse_args()
    with fitz.open(a.pdf) as doc:
        if not 1<=a.page<=len(doc):p.error("Invalid page")
        page=doc[a.page-1]
        zoom=min(5,5200/max(page.rect.width,page.rect.height))
        pix=page.get_pixmap(matrix=fitz.Matrix(zoom,zoom),colorspace=fitz.csGRAY,alpha=False)
        gray=np.frombuffer(pix.samples,dtype=np.uint8).reshape(pix.height,pix.width)
        folder=a.folder/f"page{a.page:03}"
        folder.mkdir(parents=True,exist_ok=True)
        for name,img in [('source',gray),('corrected',prepare(gray,a.corners))]:
            cv2.imencode('.png',img)[1].tofile(str(folder/(name+'.png')))
