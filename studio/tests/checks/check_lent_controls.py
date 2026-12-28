"""Lent to the headset's controls and back, the page's controls draw as before (user, 2026-12-28: "leaving my headset the
controls look like this now": the dials without their arcs, the filled buttons without a face). Studio's real dial, filled
and outline button go from one window to another (glass there, or none as in the headset's) and back, drawn by Direct3D 11
into memory: QQuickRenderControl on the offscreen platform, so NO window is ever shown. Needs a graphics card."""
import os,sys,time
os.environ.update(QT_QPA_PLATFORM="offscreen",QSG_RHI_BACKEND="d3d11",QT_QUICK_BACKEND="rhi",CUDA_VISIBLE_DEVICES="-1")
from pathlib import Path
R=Path(__file__).resolve().parents[3].as_posix(); os.chdir(R); sys.path[:0]=[R+"/studio/tests/checks",R]
import _fixtures  # noqa
import tempfile; from pathlib import Path; tmp=Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR=tmp/"config"
import core.ui.job_handoff as jh; jh._RECORD_PATH=str(tmp/"last_jobs.json")
import json; (tmp/"config").mkdir(); (tmp/"config/studio.json").write_text(json.dumps(dict(liquid_glass=True,preview_10bit=False,ui_scale="1.0",language="en")))
from PySide6.QtCore import QUrl,QCoreApplication,Property,QSize,Signal
from PySide6.QtGui import QGuiApplication,QImage
from PySide6.QtQuick import QQuickWindow,QQuickItem,QQuickRenderControl,QQuickRenderTarget,QQuickGraphicsDevice,QSGRendererInterface
from PySide6.QtQml import QQmlComponent
from PySide6.QtQuickControls2 import QQuickStyle
from studio import app as A, quest_render as QR
QQuickStyle.setStyle("Basic")
QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Direct3D11)
app=QGuiApplication(sys.argv); engine,objs=A.build(app)
W,H=640,150
import ctypes,shiboken6,PySide6
import numpy as np
_dll=Path(PySide6.__file__).parent/"Qt6Quick.dll"; _q=ctypes.WinDLL(str(_dll))
_n={"fromD3D11Texture":"?fromD3D11Texture@QQuickRenderTarget@@SA?AV1@PEAXAEBVQSize@@H@Z","fromDeviceAndContext":"?fromDeviceAndContext@QQuickGraphicsDevice@@SA?AV1@PEAX0@Z"}
def direct(cls,fn,*args):
    """a pimpl value class's static maker, called in the DLL: its d pointer put in a Python-made object"""
    f=getattr(_q,_n[fn]); f.restype=ctypes.c_void_p; out=(ctypes.c_void_p*2)(); f(ctypes.byref(out),*args)
    o=cls(); ctypes.c_void_p.from_address(shiboken6.getCppPointer(o)[0]).value=out[0]; return o
class Win(QQuickWindow):
    ch=Signal()
    def __init__(s,rc,plain): super().__init__(rc); s._p=plain; s._b=None
    glassBackdrop=Property(QQuickItem,lambda s:s._b,notify=ch)
    plainGlass=Property(bool,lambda s:s._p,notify=ch)
def rt(tex):
    s=(ctypes.c_int*2)(W,H); return direct(QQuickRenderTarget,"fromD3D11Texture",ctypes.c_void_p(tex),ctypes.byref(s),ctypes.c_int(1))
def mk(plain):
    dev,ctx=QR.offscreen(); rc=QQuickRenderControl(); w=Win(rc,plain); w.resize(W,H); w.contentItem().setSize(QSize(W,H).toSizeF())
    v=lambda p:int(getattr(p,'value',p) or 0)
    w.setGraphicsDevice(direct(QQuickGraphicsDevice,"fromDeviceAndContext",ctypes.c_void_p(v(dev)),ctypes.c_void_p(v(ctx)))); ok=rc.initialize()
    t=QR.target_texture(dev,W,H,28); tex=t[0] if isinstance(t,tuple) else t
    w.setRenderTarget(rt(v(tex)))
    print("window",plain,"init",ok); return dict(dev=dev,ctx=ctx,rc=rc,w=w,t=t)
def pump(n=.15):
    e=time.time()+n
    while time.time()<e: QCoreApplication.processEvents(); time.sleep(.004)
def draw(a,n=3):
    for _ in range(n):
        pump(.05); a['rc'].polishItems(); a['rc'].beginFrame(); a['rc'].sync(); a['rc'].render(); a['rc'].endFrame()
def shot(a):
    draw(a); im=QR.read_back(a['dev'],a['ctx'],a['t'],W,H); import numpy as np
    return np.asarray(im)[...,:3].astype(float)
a,b=mk(False),mk(True)
gb=QQmlComponent(engine); gb.setData(b'import QtQuick\nimport Studio\nItem { width: 640; height: 150; Rectangle { anchors.fill: parent; color: "#556070" } GlassBackdrop { id: b } }',QUrl.fromLocalFile(R+"/studio/qml/Studio/_t.qml"))
c=QQmlComponent(engine); c.setData(b'''import QtQuick
import Studio
Item { width: 640; height: 150
  Row { x: 10; y: 30; spacing: 12
    DialField { label: "Dilate X"; from: 0; to: 10; shown: 6 }
    DialField { label: "Gamma"; from: 0; to: 10; shown: 3 }
    AccentButton { text: "Fill Reach"; kind: "filled" }
    AccentButton { text: "Outline"; kind: "outline" }
    AccentButton { text: "End"; kind: "danger" }
    AnimCheck { } } }''',QUrl.fromLocalFile(R+"/studio/qml/Studio/_t.qml"))
hub=objs["Quest"]
def flip(on): hub._state="on" if on else "idle"; hub.changed.emit()
fails=[]
def back(x):
    g=gb.create(); g.setParentItem(x['w'].contentItem()); x['w']._b=g.childItems()[1]; x['w'].ch.emit(); return g
keep=[back(a)]
for liquid in (True,False):
    objs["Shell"].setProperty("liquidGlass",liquid); pump(.6)
    for glass in (False,True):
        name="Full Preview's kind of window" if glass else "the headset's kind of window (no glass)"
        b['w']._p=not glass
        if glass: keep.append(back(b))
        b['w'].ch.emit()
        it=c.create(); assert it, c.errorString()
        it.setParentItem(a['w'].contentItem()); before=shot(a)
        it.setParentItem(b['w'].contentItem()); flip(not glass); away=shot(b); draw(a)
        flip(False); shot(b)                                  # the headset off: the colours turn back out there
        it.setParentItem(a['w'].contentItem()); shot(a); after=shot(a)
        d=np.abs(after-before).max(axis=2); off=float((d>40).mean())
        ok=off<0.004 and before.std()>5
        print(f"  [{'OK ' if ok else 'FAIL'}] {'Liquid Glass' if liquid else 'no Liquid Glass'}: to {name} and back: drawn as before ({off:.2%} of the pixels differ)",flush=True)
        if not ok: fails.append((liquid,name))
        if os.environ.get("LENT_SHOTS"):
            from PySide6.QtGui import QImage
            im=np.vstack([before,away,after]).clip(0,255).astype(np.uint8).copy()
            QImage(im.data,W,im.shape[0],3*W,QImage.Format.Format_RGB888).save(f"{os.environ['LENT_SHOTS']}/lent_{int(liquid)}{int(glass)}.png")
        it.setParentItem(None); it.deleteLater(); draw(a); draw(b)
print("FAILS",len(fails),fails,flush=True)
_fixtures.exit_now(1 if fails else 0)
