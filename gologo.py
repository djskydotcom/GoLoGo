import sys, random, os, math, json, base64, hashlib, tempfile, threading, uuid, io
from pathlib import Path
from dataclasses import dataclass
from functools import lru_cache
from PySide6.QtCore import Qt, Signal, QRect, QRectF, QPointF, QSize, QTimer, QByteArray, QBuffer, QIODevice, QThread, QStandardPaths, QSettings, QMimeData, QLockFile
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QPainter, QPainterPath, QTransform, QBrush, QPen, QLinearGradient, QPixmap, QImage, QShortcut, QKeySequence
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QFrame,QLabel,QPushButton,QLineEdit,QComboBox,QScrollArea,QVBoxLayout,QHBoxLayout,QGridLayout,QSplitter,QSlider,QColorDialog,QGraphicsView,QGraphicsScene,QGraphicsTextItem,QGraphicsItem,QToolButton,QDialog,QListWidget,QListWidgetItem,QFileDialog,QSpinBox,QCheckBox,QMessageBox,QSizePolicy,QInputDialog,QProgressDialog)

APP_VERSION='0.0.8'
BG='#141311'; PANEL='#1c1a17'; PANEL2='#25211c'; INK='#e9e1d1'; MUTED='#958c7d'; AMBER='#f3a62a'; CYAN='#70d7d1'
RETRO=['#287f9c','#d94b3d','#e37727','#e7b63a']
OBJECT_MIME='application/x-gologo-object'
SHORTCUT_KEYS=[
    ('Ctrl+Z','Undo','undo'),('Ctrl+Y','Redo','redo'),
    ('Ctrl+S','Save project','save_project'),('Ctrl+Shift+S','Save project as','save_project_as'),
    ('Ctrl+O','Open project','open_project'),('Delete','Delete active object','delete_object'),
    ('Ctrl+C','Copy selected objects','copy_to_clipboard'),('Ctrl+V','Paste objects','paste_from_clipboard'),
]
MOUSE_SHORTCUTS=[
    ('Wheel','Zoom view'),('Ctrl+wheel','Scale active object'),
    ('Left drag','Move selection'),('Shift+left drag','Move on one axis'),
    ('Right drag','Rotate selection'),('Ctrl+right drag','Skew selection'),
    ('Alt+left drag','3D plane turn'),('Alt+right drag','Quad warp'),
    ('Ctrl+Alt+right drag','Extrude active text'),('Ctrl+Alt+Shift+right drag','Extrusion taper'),
    ('Middle click','Reset active transform'),('Double-click artwork','Select object'),
    ('Ctrl+click object stack','Add or remove from selection'),
    ('Click or drag minimap','Pan the view'),
]
EFFECT_PRESET_FIELDS=(
    'fill1','fill2','gradient','angle','face_surface','material',
    'outline','outline_color','shadow','shadow_color','glow','glow_color',
    'echo','echo_dist','echo1','echo2','echo_colorway',
    'bevel','bevel_style','bevel_highlight','bevel_shadow','bevel_softness',
    'gloss','gloss_size','gloss_strength','gloss_profile',
    'drips','drip_color','drip_amount','drip_length','drip_width','drip_variation','drip_roundness',
    'ice','ice_color','ice_amount','ice_length','ice_width','ice_cluster',
    'snow','snow_color','snow_coverage','snow_depth','snow_lumpiness','snow_overhang',
    'fire','electric','smoke','glass','balloon','edge_seed',
    'extrude_depth','extrude_angle','extrude_shade','extrude_outline','extrude_taper',
    'extrude_contrast','extrude_opacity','extrude_rear_outline','extrude_rear_width',
    'extrude_surface','extrude_gradient_dir','extrude_color','extrude_color2',
    'extrude_texture','extrude_texture_dir','extrude_texture_spacing',
    'extrude_texture_strength','extrude_texture_color','extrude_outline_color',
)
STARTER_EFFECT_PRESETS={
    'NEON GLOW':dict(face_surface='GRADIENT',fill1='#ff4cc9',fill2='#56dfff',angle=30,glow=10,glow_color='#3bdaff',outline=2,outline_color='#ffffff',shadow=5),
    'BLAZING':dict(face_surface='GRADIENT',fill1='#fff16b',fill2='#f04a16',angle=90,fire=80,smoke=35,shadow=4),
    'FROZEN':dict(face_surface='GRADIENT',fill1='#f2ffff',fill2='#70c9ed',angle=90,ice=45,snow=40,bevel=4,gloss=45),
    'PARTY BALLOON':dict(face_surface='GRADIENT',fill1='#ff6caa',fill2='#ffb4e1',angle=90,balloon=80,gloss=85,gloss_profile='LATEX',bevel=5,bevel_softness=85),
}

def pack_project_assets(data):
    assets={}; image_ids={}
    for state in data['objects']:
        model=state['model']
        if model.get('object_type')=='image':
            raw=model.pop('image_data')
            key=image_ids.get(raw)
            if key is None:
                key=hashlib.sha256(raw.encode('ascii')).hexdigest(); image_ids[raw]=key
            assets[key]=raw
            model['image_ref']=key
    data['assets']=assets
    data['version']='0.0.14'
    return data

def unpack_project_assets(data):
    assets=data.get('assets',{})
    if not isinstance(assets,dict): raise ValueError('Project image assets are invalid.')
    states=data.get('objects')
    if not isinstance(states,list): return data
    unpacked=dict(data); unpacked['objects']=[]; images={}
    for state in states:
        if not isinstance(state,dict): raise ValueError('Project object is invalid.')
        state=dict(state); model=state.get('model',{})
        if not isinstance(model,dict): raise ValueError('Project object model is invalid.')
        model=dict(model)
        if 'image_ref' in model:
            key=model.pop('image_ref')
            if not isinstance(key,str) or key not in assets or not isinstance(assets[key],str):
                raise ValueError('Project image asset is missing.')
            raw=assets[key]; model['image_data']=images.setdefault(raw,raw)
        elif isinstance(model.get('image_data'),str):
            raw=model['image_data']; model['image_data']=images.setdefault(raw,raw)
        state['model']=model; unpacked['objects'].append(state)
    return unpacked

def atomic_write(target,payload):
    target=Path(target); temp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',newline='\n',dir=str(target.parent),prefix=target.name+'.',suffix='.tmp',delete=False) as handle:
            temp=Path(handle.name); handle.write(payload); handle.flush(); os.fsync(handle.fileno())
        os.replace(temp,target); temp=None
    finally:
        if temp is not None and temp.exists(): temp.unlink()

class ExportCancelled(Exception):
    pass

def alpha_bounds(image,cancel=None):
    rgba=image.convertToFormat(QImage.Format_RGBA8888)
    w,h=rgba.width(),rgba.height(); stride=rgba.bytesPerLine(); bits=memoryview(rgba.constBits()).cast('B')
    left=w; top=h; right=-1; bottom=-1
    for y in range(h):
        if cancel is not None and cancel.is_set(): raise ExportCancelled()
        alpha=bytes(bits[y*stride:y*stride+w*4])[3::4]
        content=alpha.strip(b'\0')
        if not content:continue
        top=min(top,y); bottom=y
        left=min(left,len(alpha)-len(alpha.lstrip(b'\0')))
        right=max(right,len(alpha.rstrip(b'\0'))-1)
    return left,top,right,bottom

def prepare_export_image(image,trim,cancel=None):
    left,top,right,bottom=alpha_bounds(image,cancel)
    if right<left or bottom<top:
        raise ValueError('The export render was transparent. Try RESET VIEW, then export again.')
    if trim:
        w,h=image.width(),image.height(); pad=max(2,round(min(w,h)*.006))
        left=max(0,left-pad); top=max(0,top-pad); right=min(w-1,right+pad); bottom=min(h-1,bottom+pad)
        image=image.copy(left,top,right-left+1,bottom-top+1)
    return image

def qimage_to_pil(image):
    from PIL import Image
    rgba=image.convertToFormat(QImage.Format_RGBA8888)
    return Image.frombytes('RGBA',(rgba.width(),rgba.height()),bytes(rgba.constBits()),'raw','RGBA',rgba.bytesPerLine())

def write_layered_psd(handle,layers,canvas_size,trim,cancel):
    try:
        from psd_tools import PSDImage
    except ModuleNotFoundError as exc:
        if exc.name=='psd_tools':raise RuntimeError('PSD export requires Python 3.11 or newer and psd-tools 1.29 or newer.') from exc
        raise
    width,height=canvas_size.width(),canvas_size.height(); content=QRect()
    for _,_,image,x,y in layers:
        left,top,right,bottom=alpha_bounds(image,cancel)
        if right>=left and bottom>=top:
            bounds=QRect(x+left,y+top,right-left+1,bottom-top+1)
            content=bounds if content.isNull() else content.united(bounds)
    if content.isNull():raise ValueError('The export render was transparent. Try RESET VIEW, then export again.')
    if trim:
        pad=max(2,round(min(width,height)*.006))
        crop=content.adjusted(-pad,-pad,pad,pad).intersected(QRect(0,0,width,height))
    else:crop=QRect(0,0,width,height)
    merged=QImage(crop.width(),crop.height(),QImage.Format_ARGB32_Premultiplied)
    if merged.isNull():raise MemoryError('Could not allocate the PSD composite.')
    merged.fill(Qt.transparent); clipped=[]
    painter=QPainter(merged)
    try:
        for name,visible,image,x,y in layers:
            if cancel.is_set():raise ExportCancelled()
            intersection=QRect(x,y,image.width(),image.height()).intersected(crop)
            if intersection.isEmpty():
                part=QImage(1,1,QImage.Format_ARGB32_Premultiplied); part.fill(Qt.transparent); left=top=0
            else:
                part=image.copy(intersection.x()-x,intersection.y()-y,intersection.width(),intersection.height())
                left=intersection.x()-crop.x(); top=intersection.y()-crop.y()
            clipped.append((name,visible,part,left,top))
            if visible:painter.drawImage(left,top,part)
    finally:painter.end()
    psd=PSDImage.frompil(qimage_to_pil(merged))
    for name,visible,image,left,top in clipped:
        if cancel.is_set():raise ExportCancelled()
        if len(name)>255:raise ValueError('A layer name exceeds Photoshop’s 255-character limit.')
        layer=psd.create_pixel_layer(qimage_to_pil(image),name=name,left=left,top=top)
        layer.visible=visible
    if cancel.is_set():raise ExportCancelled()
    if not hasattr(psd,'low_level'):raise RuntimeError('PSD export requires psd-tools 1.29 or newer.')
    # Preserve the Qt-rendered composite instead of recompositing with psd-tools.
    psd.low_level.write(handle)
    return crop.width(),crop.height()

class ExportWorker(QThread):
    result=Signal(str,str,int,int,float)
    def __init__(self,image,path,kind,trim,factor,parent=None,layers=None,canvas_size=None,background=None):
        super().__init__(parent); self.image=image; self.path=path; self.kind=kind; self.trim=trim; self.factor=factor; self.layers=layers; self.canvas_size=canvas_size; self.background=background or QColor('white'); self.cancel_event=threading.Event()
    def cancel(self):
        self.cancel_event.set()
    def run(self):
        temp=None
        try:
            target=Path(self.path)
            with tempfile.NamedTemporaryFile(mode='wb',dir=str(target.parent),prefix=target.name+'.',suffix='.tmp',delete=False) as handle:
                temp=Path(handle.name)
                if self.kind=='PSD':
                    w,h=write_layered_psd(handle,self.layers,self.canvas_size,self.trim,self.cancel_event)
                else:
                    image=prepare_export_image(self.image,self.trim,self.cancel_event)
                    if self.kind=='JPEG':
                        opaque=QImage(image.size(),QImage.Format_RGB32); opaque.fill(self.background)
                        painter=QPainter(opaque); painter.drawImage(0,0,image); painter.end(); image=opaque
                    data=QByteArray(); buffer=QBuffer(data)
                    fmt='JPEG' if self.kind=='JPEG' else 'PNG'
                    if not buffer.open(QIODevice.WriteOnly) or not image.save(buffer,fmt,95 if fmt=='JPEG' else -1):
                        raise OSError('Could not encode the export image.')
                    buffer.close()
                    if self.cancel_event.is_set(): raise ExportCancelled()
                    w=image.width(); h=image.height()
                    if self.kind=='SVG':
                        encoded=bytes(data.toBase64()).decode('ascii')
                        payload=(f'<?xml version="1.0" encoding="UTF-8"?>\n'
                                 f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}" height="{h}" viewBox="0 0 {w} {h}">\n'
                                 f'<title>Go!LoGo flattened export</title>\n<image width="{w}" height="{h}" xlink:href="data:image/png;base64,{encoded}"/>\n</svg>\n').encode('utf-8')
                    else: payload=bytes(data)
                    handle.write(payload)
                handle.flush(); os.fsync(handle.fileno())
            if self.cancel_event.is_set(): raise ExportCancelled()
            os.replace(temp,target); temp=None
            result=('ok','',w,h,self.factor)
        except ExportCancelled:
            result=('cancelled','',0,0,self.factor)
        except Exception as exc:
            result=('error',str(exc),0,0,self.factor)
        finally:
            if temp is not None:
                try: temp.unlink(missing_ok=True)
                except OSError as exc: result=('error',f'Could not remove temporary export: {exc}',0,0,self.factor)
        self.result.emit(*result)

def read_psd_layers(path,cancel):
    if cancel.is_set():raise ExportCancelled()
    try:
        from psd_tools import PSDImage
        from psd_tools.constants import BlendMode, ColorMode
    except ModuleNotFoundError as exc:
        if exc.name=='psd_tools':raise RuntimeError('PSD import requires Python 3.11 or newer and psd-tools 1.29 or newer.') from exc
        raise
    psd=PSDImage.open(path,max_alloc_bytes=512*1024*1024)
    if not hasattr(psd,'low_level'):raise RuntimeError('PSD import requires psd-tools 1.29 or newer.')
    warnings=set(); layers=[]; total_pixels=0
    if psd.color_mode!=ColorMode.RGB:warnings.add('Non-RGB color modes may lose transparency or color accuracy.')
    if psd.depth!=8:warnings.add('Higher-bit-depth layers are converted to 8 bits per channel.')
    def append_image(name,image,left,top,visible,opacity):
        nonlocal total_pixels
        if image is None:
            warnings.add('Some layers have no raster pixels and were skipped.')
            return
        total_pixels+=image.width*image.height
        if total_pixels>120_000_000:raise MemoryError('PSD layers are too large to import together.')
        image=image.convert('RGBA')
        if opacity<255:
            alpha=image.getchannel('A').point(lambda value:(value*opacity+127)//255)
            image.putalpha(alpha)
        output=io.BytesIO(); image.save(output,format='PNG')
        layers.append((name,visible,base64.b64encode(output.getvalue()).decode('ascii'),left,top,image.width,image.height))
    def visit(group,prefix='',parent_opacity=255):
        for layer in group:
            if cancel.is_set():raise ExportCancelled()
            name=(prefix+' / ' if prefix else '')+(layer.name or 'Layer')
            if layer.has_mask() or layer.has_vector_mask():warnings.add('Layer and group masks are not applied.')
            if layer.has_effects():warnings.add('Photoshop layer effects are not applied.')
            if layer.clipping:warnings.add('Clipping masks are not applied.')
            if layer.fill_opacity!=255:warnings.add('Fill opacity is not applied.')
            opacity=(parent_opacity*layer.opacity+127)//255
            if layer.is_group():
                warnings.add('Layer groups are flattened into named layers.')
                if layer.blend_mode not in (BlendMode.NORMAL,BlendMode.PASS_THROUGH):warnings.add('Unsupported blend modes are imported as normal.')
                if layer.opacity!=255:warnings.add('Group opacity is approximated on each child layer.')
                visit(layer,name,opacity)
            else:
                if layer.blend_mode!=BlendMode.NORMAL:warnings.add('Unsupported blend modes are imported as normal.')
                if layer.width*layer.height>120_000_000-total_pixels:raise MemoryError('PSD layers are too large to import together.')
                image=layer.topil()
                append_image(name,image,layer.left,layer.top,layer.is_visible(),opacity)
    if len(psd):visit(psd)
    else:
        warnings.add('The PSD has no separate layers; its merged image was imported.')
        if psd.width*psd.height>120_000_000:raise MemoryError('The PSD image is too large to import.')
        append_image(Path(path).stem,psd.topil(),0,0,True,255)
    if cancel.is_set():raise ExportCancelled()
    if not layers:raise ValueError('The PSD contains no importable raster layers.')
    return layers,psd.size,sorted(warnings)

class PSDImportWorker(QThread):
    result=Signal(str,str,object,object,object)
    def __init__(self,path,parent=None):
        super().__init__(parent); self.path=path; self.cancel_event=threading.Event()
    def cancel(self):
        self.cancel_event.set()
    def run(self):
        try:
            layers,size,warnings=read_psd_layers(self.path,self.cancel_event)
            if self.cancel_event.is_set():raise ExportCancelled()
            result=('ok','',layers,size,warnings)
        except ExportCancelled:
            result=('cancelled','',None,None,None)
        except Exception as exc:
            result=('error',str(exc),None,None,None)
        self.result.emit(*result)

@lru_cache(maxsize=8)
def decode_project_pixmap(raw):
    pixmap=QPixmap()
    if isinstance(raw,str) and not pixmap.loadFromData(base64.b64decode(raw,validate=True)):
        return QPixmap()
    return pixmap

@dataclass
class Model:
    text:str='Go!LoGo'; family:str='Arial'; fill1:str='#f3a62a'; fill2:str='#70d7d1'; gradient:bool=False; angle:int=0
    outline:int=0; outline_color:str='#f3efe2'; shadow:int=0; shadow_color:str='#281811'; glow:int=0; glow_color:str='#20d6d0'; echo:int=0; echo_dist:int=7; echo1:str='#e8357a'; echo2:str='#f3a62a'; echo_colorway:bool=False; material:str='normal'; bevel:int=0
    fire:int=0; electric:int=0; smoke:int=0; glass:int=0; balloon:int=0

class LogoObject:
    # Phase 1 object bundle: one model plus all scene render components that belong to it.
    def __init__(self,name,model,item,extrude_item,edge_overlay,visible=True):
        self.name=name; self.model=model; self.item=item; self.extrude_item=extrude_item; self.edge_overlay=edge_overlay; self.visible=visible
    def setVisible(self,visible):
        self.visible=bool(visible); self.item.setVisible(self.visible)
    def snapshot(self):
        t=self.item.transform()
        return {'name':self.name,'visible':self.visible,'model':dict(self.model.__dict__),'object':{'x':round(self.item.pos().x(),5),'y':round(self.item.pos().y(),5),'rotation':round(self.item.rotation(),5),'scale':round(self.item.scale(),5),'transform':[round(v,7) for v in (t.m11(),t.m12(),t.m13(),t.m21(),t.m22(),t.m23(),t.m31(),t.m32(),t.m33())]}}
class ImageItem(QGraphicsItem):
    def __init__(self,model):
        super().__init__(); self.model=model; self.pixmap=QPixmap(); self.setFlag(QGraphicsItem.ItemIsSelectable,True)
        raw=getattr(model,'image_data','')
        if raw:self.pixmap=QPixmap(decode_project_pixmap(raw))
    def boundingRect(self):
        if self.pixmap.isNull():return QRectF(-50,-50,100,100)
        return QRectF(-self.pixmap.width()/2,-self.pixmap.height()/2,self.pixmap.width(),self.pixmap.height())
    def paint(self,painter,option,widget=None):
        if self.pixmap.isNull():return
        painter.setRenderHint(QPainter.SmoothPixmapTransform,True); painter.drawPixmap(self.boundingRect(),self.pixmap,QRectF(self.pixmap.rect()))
        if self.isSelected() and not getattr(self.model,'exporting',False):
            pen=QPen(QColor('#e7b63a'),2,Qt.DashLine); painter.setPen(pen); painter.setBrush(Qt.NoBrush); painter.drawRect(self.boundingRect())

class LogoItem(QGraphicsItem):
    def __init__(self,m): super().__init__(); self.m=m; self.setFlags(QGraphicsItem.ItemIsMovable|QGraphicsItem.ItemIsSelectable); self.rect=QRectF(-320,-120,640,240); self._path_cache_key=None; self._path_cache=None
    def boundingRect(self):
        try:
            br=self.textPath().boundingRect(); m=self.m
            extra=40+max(getattr(m,'outline',0)*2,getattr(m,'glow',0)*3,getattr(m,'shadow',0)*2,getattr(m,'echo',0)*getattr(m,'echo_dist',0)+20,getattr(m,'extrude_depth',0)+40)
            return br.adjusted(-extra,-extra,extra,extra)
        except Exception:
            return self.rect.adjusted(-120,-120,220,220)
    def textPath(self):
        m=self.m; key=(m.text,m.family,bool(m.bold),bool(m.italic),bool(m.underline),bool(m.strike),int(m.tracking))
        if self._path_cache_key==key and self._path_cache is not None:return self._path_cache
        f=QFont(m.family,84,QFont.Bold); f.setBold(m.bold); f.setItalic(m.italic); f.setUnderline(m.underline); f.setStrikeOut(m.strike); f.setLetterSpacing(QFont.AbsoluteSpacing,m.tracking)
        path=QPainterPath(); path.addText(-300,45,f,m.text); br=path.boundingRect(); path.translate(-br.center().x(),-br.center().y()); self._path_cache_key=key; self._path_cache=path
        return path
    def paint(self,p,o,w=None):
        m=self.m; path=self.textPath()
        # echo
        for n in range(m.echo,0,-1):
            if m.echo_colorway and m.echo>1:
                a=QColor(m.echo1); b=QColor(m.echo2); t=(m.echo-n)/(m.echo-1); c=QColor(round(a.red()*(1-t)+b.red()*t),round(a.green()*(1-t)+b.green()*t),round(a.blue()*(1-t)+b.blue()*t))
            else:c=QColor(m.echo1)
            p.save(); p.translate(n*m.echo_dist,n*m.echo_dist); p.fillPath(path,c); p.restore()
        if m.shadow: p.save(); p.translate(m.shadow,m.shadow); p.fillPath(path,QColor(m.shadow_color)); p.restore()
        if m.glow:
            pen=QPen(QColor(m.glow_color)); pen.setWidth(m.glow*2); pen.setJoinStyle(Qt.RoundJoin); p.setPen(pen); p.drawPath(path)
        if m.outline:
            pen=QPen(QColor(m.outline_color)); pen.setWidth(m.outline*2); pen.setJoinStyle(Qt.RoundJoin); p.setPen(pen); p.drawPath(path)
        p.setPen(Qt.NoPen)
        face=getattr(m,'face_surface','SOLID'); br=path.boundingRect(); r=math.radians(m.angle); c=br.center(); span=max(br.width(),br.height(),1); g=QLinearGradient(c.x()-math.cos(r)*span*.5,c.y()-math.sin(r)*span*.5,c.x()+math.cos(r)*span*.5,c.y()+math.sin(r)*span*.5)
        if face=='SOLID': brush=QBrush(QColor(m.fill1))
        elif face=='GRADIENT': g.setColorAt(0,QColor(m.fill1)); g.setColorAt(1,QColor(m.fill2)); brush=QBrush(g)
        else:
            if face=='CHROME': stops=[(0,QColor('#111820')),(.15,QColor('#dcecff')),(.29,QColor('#4b6677')),(.43,QColor('#ffffff')),(.58,QColor('#263b49')),(.76,QColor('#a9c5d5')),(1,QColor('#0d151c'))]
            elif face=='LIQUID METAL': stops=[(0,QColor('#17232b')),(.2,QColor('#829aa5')),(.38,QColor('#ffffff')),(.52,QColor('#40545d')),(.7,QColor('#d9edf3')),(1,QColor('#1b282e'))]
            else: stops=[(0,QColor('#ff5ca8')),(.18,QColor('#ffb14a')),(.36,QColor('#e8f65b')),(.54,QColor('#4ee3c1')),(.72,QColor('#54a8ff')),(.88,QColor('#a272ff')),(1,QColor('#ff5ca8'))]
            for pos,col in stops:g.setColorAt(pos,col)
            brush=QBrush(g)
        glass=max(0,min(100,getattr(m,'glass',0)))/100.0
        p.save(); p.setOpacity(1-.55*glass); p.fillPath(path,brush); p.restore()
        if glass:
            p.save(); p.setClipPath(path)
            sheen=QLinearGradient(br.topLeft(),br.bottomRight())
            sheen.setColorAt(0,QColor(230,255,255,round(155*glass))); sheen.setColorAt(.42,QColor(150,225,255,round(20*glass))); sheen.setColorAt(.7,QColor(255,255,255,round(95*glass))); sheen.setColorAt(1,QColor(60,150,210,round(45*glass)))
            p.fillPath(path,QBrush(sheen))
            pen=QPen(QColor(220,250,255,round(220*glass)),3); pen.setJoinStyle(Qt.RoundJoin); p.setPen(pen); p.setBrush(Qt.NoBrush); p.drawPath(path); p.restore()
        balloon=max(0,min(100,getattr(m,'balloon',0)))/100.0
        if balloon:
            p.save(); p.setClipPath(path)
            shade=QLinearGradient(br.topLeft(),br.bottomLeft())
            shade.setColorAt(0,QColor(255,255,255,round(150*balloon))); shade.setColorAt(.28,QColor(255,255,255,round(20*balloon))); shade.setColorAt(.72,QColor(30,10,40,round(35*balloon))); shade.setColorAt(1,QColor(20,5,30,round(130*balloon)))
            p.fillPath(path,QBrush(shade))
            rim=QPen(QColor(255,255,255,round(100*balloon)),max(2,br.height()*.06)); rim.setJoinStyle(Qt.RoundJoin); p.setPen(rim); p.setBrush(Qt.NoBrush); p.drawPath(path); p.restore()
        if m.bevel:
            size=max(1,int(m.bevel)); softness=max(0,min(100,getattr(m,'bevel_softness',35))); hs=max(0,min(100,getattr(m,'bevel_highlight',55))); ss=max(0,min(100,getattr(m,'bevel_shadow',45))); style=getattr(m,'bevel_style','OUTER')
            p.save(); p.setBrush(Qt.NoBrush); p.setClipPath(path)
            hi=QColor(255,250,230,int(25+hs*2.15)); sh=QColor(8,12,16,int(20+ss*2.0))
            if style=='INNER':
                # Preserve the approved crisp inset profile.
                off=max(.6,size*(.16+.22*(1-softness/100))); width=max(1.0,size*1.25)
                hp=QPen(hi,width); sp=QPen(sh,width); hp.setJoinStyle(Qt.RoundJoin); sp.setJoinStyle(Qt.RoundJoin)
                p.save(); p.translate(-off,-off); p.setPen(hp); p.drawPath(path); p.restore()
                p.save(); p.translate(off,off); p.setPen(sp); p.drawPath(path); p.restore()
                rim=QPen(QColor(255,255,255,int(18+hs*.55)),max(.7,size*.38)); rim.setJoinStyle(Qt.RoundJoin); p.setPen(rim); p.drawPath(path)
            else:
                # OUTER morphs from chiseled to rounded/domed as softness rises.
                dome=softness/100.0
                layers=max(3,round(3+dome*9)); broad=size*(1.5+dome*3.4)
                for i in range(layers,0,-1):
                    t=i/layers; w=max(1.0,broad*t); alpha_scale=(1-t*.58)*(0.35+dome*.65)
                    offset=size*((1-dome)*.26+dome*.08)*t
                    hc=QColor(255,252,238,max(0,min(255,int((18+hs*1.35)*alpha_scale))))
                    sc=QColor(8,12,18,max(0,min(255,int((16+ss*1.25)*alpha_scale))))
                    hp=QPen(hc,w); sp=QPen(sc,w); hp.setJoinStyle(Qt.RoundJoin); sp.setJoinStyle(Qt.RoundJoin)
                    p.save(); p.translate(-offset,-offset); p.setPen(hp); p.drawPath(path); p.restore()
                    p.save(); p.translate(offset,offset); p.setPen(sp); p.drawPath(path); p.restore()
                if dome>.35:
                    sheen=QPen(QColor(255,255,255,int((dome-.35)*120+hs*.35)),max(1.0,size*(.45+dome*.5))); sheen.setJoinStyle(Qt.RoundJoin)
                    p.save(); p.translate(-size*.12*dome,-size*.16*dome); p.setPen(sheen); p.drawPath(path); p.restore()
            p.restore()
        # Gloss repair: reflections are white source-over overlays only.
        gloss=max(0,min(100,getattr(m,'gloss',0)))
        if gloss>0:
            br=path.boundingRect(); profile=getattr(m,'gloss_profile','SOFT'); size=max(5,min(100,getattr(m,'gloss_size',35)))/100.0; strength=max(0,min(100,getattr(m,'gloss_strength',70)))
            p.save(); p.setClipPath(path); p.setCompositionMode(QPainter.CompositionMode_SourceOver); p.setPen(Qt.NoPen)
            alpha=max(1,min(210,int(18+gloss*strength*.018)))
            # Small reflections scale with glyph height, preventing the old giant mask/blob behavior.
            unit=max(2.0,min(br.width(),br.height()))
            if profile=='SOFT':
                p.setBrush(QColor(255,255,255,max(1,int(alpha*.42)))); p.drawEllipse(QRectF(br.left()+br.width()*.18,br.top()+br.height()*.14,unit*(.18+.24*size),unit*(.055+.10*size)))
            elif profile=='GEL':
                p.setBrush(QColor(255,255,255,alpha)); d=unit*(.045+.075*size); p.drawEllipse(QRectF(br.left()+br.width()*.22,br.top()+br.height()*.16,d,d*.72))
                p.setBrush(QColor(255,255,255,max(1,int(alpha*.26)))); p.drawEllipse(QRectF(br.left()+br.width()*.17,br.top()+br.height()*.11,unit*(.22+.16*size),unit*(.055+.055*size)))
            elif profile=='WET':
                p.setBrush(QColor(255,255,255,alpha)); d=unit*(.035+.06*size); x=br.left()+br.width()*.21; y=br.top()+br.height()*.15; p.drawEllipse(QRectF(x,y,d,d*.76)); p.drawEllipse(QRectF(x+d*1.15,y+d*.42,d*.32,d*.32))
            else: # LATEX
                p.setBrush(QColor(255,255,255,max(1,int(alpha*.35)))); p.drawEllipse(QRectF(br.left()+br.width()*.16,br.top()+br.height()*.12,unit*(.24+.20*size),unit*(.05+.055*size)))
                pen=QPen(QColor(255,255,255,alpha),max(1.2,unit*(.012+.018*size))); pen.setCapStyle(Qt.RoundCap); p.setPen(pen); p.setBrush(Qt.NoBrush)
                x=br.left()+br.width()*.20; y=br.top()+br.height()*.18; streak=QPainterPath(); streak.moveTo(x,y); streak.cubicTo(x+unit*.08,y-unit*.045,x+unit*.20,y-unit*.035,x+unit*(.25+.10*size),y+unit*.015); p.drawPath(streak)
            p.restore()
        if self.isSelected() and not getattr(self.m,'exporting',False):
            p.save()
            selection_pen = QPen(QColor('#E7B63A'), 2, Qt.DashLine)
            selection_pen.setCosmetic(True)
            p.setPen(selection_pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(path.boundingRect().adjusted(-10, -10, 10, 10))
            p.restore()

class ColorStation(QDialog):
    colorChosen=Signal(str)
    def __init__(self,color,parent=None):
        super().__init__(parent); self.setWindowTitle('Go!LoGo // COLOR STATION'); self.c=QColor(color); self.setMinimumWidth(520)
        v=QVBoxLayout(self); self.preview=QFrame(); self.preview.setFixedHeight(62); v.addWidget(self.preview)
        stripe=QHBoxLayout();
        for c in RETRO: f=QFrame(); f.setFixedHeight(6); f.setStyleSheet('background:'+c); stripe.addWidget(f)
        v.addLayout(stripe)
        h=QHBoxLayout(); self.hex=QLineEdit(); self.r=QLineEdit(); self.g=QLineEdit(); self.b=QLineEdit()
        for name,w in [('HEX',self.hex),('R',self.r),('G',self.g),('B',self.b)]: w.setReadOnly(True); q=QVBoxLayout(); q.addWidget(QLabel(name)); q.addWidget(w); h.addLayout(q)
        v.addLayout(h); v.addWidget(QLabel('QUICK COLORS'))
        q=QHBoxLayout(); quick=['#000000','#ffffff','#e9e1d1','#d94b3d','#e37727','#e7b63a','#20d6d0','#287f9c','#2a9fff','#7c3aed','#e8357a','#00e676']
        for hx in quick:
            b=QPushButton(); b.setFixedSize(28,28); b.setStyleSheet(f'background:{hx};border:1px solid #5b5041'); b.clicked.connect(lambda _,x=hx:self.setc(QColor(x))); q.addWidget(b)
        v.addLayout(q); pick=QPushButton('OPEN QT PICKER / SCREEN EYEDROPPER'); pick.clicked.connect(self.qt_pick); v.addWidget(pick)
        done=QPushButton('USE COLOR'); done.clicked.connect(self.accept); v.addWidget(done); self.sync()
    def setc(self,c): self.c=c; self.sync()
    def sync(self): self.preview.setStyleSheet('background:'+self.c.name()); self.hex.setText(self.c.name().upper()); self.r.setText(str(self.c.red())); self.g.setText(str(self.c.green())); self.b.setText(str(self.c.blue()))
    def qt_pick(self):
        d=QColorDialog(self.c,self); d.setOption(QColorDialog.DontUseNativeDialog,True)
        if d.exec(): self.setc(d.selectedColor())

class FontPreview(QWidget):
    clicked=Signal(str)
    doubleClicked=Signal(str)
    def __init__(self,family,text,parent=None):
        super().__init__(parent); self.family=family; self.sample=text; self.setMinimumHeight(66); self.setCursor(Qt.PointingHandCursor)
    def paintEvent(self,e):
        p=QPainter(self); p.setRenderHint(QPainter.TextAntialiasing,True); p.fillRect(self.rect(),QColor('#2b2119')); p.setPen(QPen(QColor('#60482e'),1)); p.drawRect(self.rect().adjusted(0,0,-1,-1))
        p.setPen(QColor('#e9a23b')); p.setFont(QFont('Segoe UI',10,QFont.Bold)); p.drawText(16,0,245,self.height(),Qt.AlignVCenter|Qt.AlignLeft,self.family)
        f=QFont(self.family,24); f.setStyleStrategy(QFont.PreferQuality); p.setFont(f); p.setPen(QColor('#f0dec0')); p.drawText(275,0,max(10,self.width()-290),self.height(),Qt.AlignVCenter|Qt.AlignLeft,self.sample)
    def mousePressEvent(self,e): self.clicked.emit(self.family); super().mousePressEvent(e)
    def mouseDoubleClickEvent(self,e): self.doubleClicked.emit(self.family); super().mouseDoubleClickEvent(e)

class GoView(QGraphicsView):
    viewChanged=Signal()
    def __init__(self,scene,item,model=None,extrude_item=None,parent=None):
        super().__init__(scene,parent); self.logo=item; self.model=model; self.extrude_item=extrude_item; self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse); self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.mode=None; self.last=None; self.start_scene=None; self.start_pos=None; self.base_transform=QTransform(); self.base_rotation=0; self.base_scale=1; self.drag_origin=None; self.start_extrude_angle=45; self.start_extrude_depth=0; self.start_extrude_taper=0; self.snap_enabled=False; self.grid_spacing=25; self.selection_handler=None; self.selected_items=[]; self.group_start_positions={}; self.group_transform_states={}; self.group_center=QPointF()
    def _solve_linear(self,a,b):
        n=len(b); m=[list(map(float,a[i]))+[float(b[i])] for i in range(n)]
        for col in range(n):
            pivot=max(range(col,n),key=lambda r:abs(m[r][col]))
            if abs(m[pivot][col])<1e-12:return None
            m[col],m[pivot]=m[pivot],m[col]; div=m[col][col]
            m[col]=[v/div for v in m[col]]
            for row in range(n):
                if row==col:continue
                factor=m[row][col]
                if factor:m[row]=[m[row][j]-factor*m[col][j] for j in range(n+1)]
        return [m[i][n] for i in range(n)]
    def _quad_transform(self,source,dest):
        a=[]; b=[]
        for (x,y),(u,v) in zip(source,dest):
            a.append([x,y,1,0,0,0,-u*x,-u*y]); b.append(u)
            a.append([0,0,0,x,y,1,-v*x,-v*y]); b.append(v)
        h=self._solve_linear(a,b)
        if h is None:return QTransform()
        # Qt: x'=(m11*x+m21*y+m31)/(m13*x+m23*y+m33)
        #     y'=(m12*x+m22*y+m32)/(m13*x+m23*y+m33)
        return QTransform(h[0],h[3],h[6],h[1],h[4],h[7],h[2],h[5],1.0)
    def _perspective_quad_delta(self,item,dx,dy):
        r=item.boundingRect(); l,t,rr,bb=r.left(),r.top(),r.right(),r.bottom(); w=max(1.0,r.width()); h=max(1.0,r.height())
        # Smooth normalized controls. 0.985 allows an edge to become extremely small
        # without ever creating a zero-area or singular destination quad.
        hx=math.tanh(dx/260.0)*0.985; vy=math.tanh(dy/260.0)*0.985
        src=[(l,t),(rr,t),(rr,bb),(l,bb)]
        dst=[[l,t],[rr,t],[rr,bb],[l,bb]]
        if hx>=0:
            inset=h*hx*0.49; dst[1][1]+=inset; dst[2][1]-=inset
        else:
            inset=h*(-hx)*0.49; dst[0][1]+=inset; dst[3][1]-=inset
        if vy>=0:
            inset=w*vy*0.49; dst[2][0]-=inset; dst[3][0]+=inset
        else:
            inset=w*(-vy)*0.49; dst[0][0]+=inset; dst[1][0]-=inset
        return self._quad_transform(src,[tuple(p) for p in dst])
    def _plane_turn_delta(self,item,dx,dy):
        r=item.boundingRect(); cx=r.center().x(); cy=r.center().y(); half_w=max(1.0,r.width()/2.0); half_h=max(1.0,r.height()/2.0)
        yaw=math.radians(dx*0.55); pitch=math.radians(-dy*0.55)
        cosy,siny=math.cos(yaw),math.sin(yaw); cosx,sinx=math.cos(pitch),math.sin(pitch)
        camera=max(half_w,half_h)*2.8
        source=[]; dest=[]
        for x,y in [(-half_w,-half_h),(half_w,-half_h),(half_w,half_h),(-half_w,half_h)]:
            # Rotate the rigid plane around Y (yaw), then X (pitch).
            x1=x*cosy; z1=-x*siny
            y2=y*cosx-z1*sinx; z2=y*sinx+z1*cosx
            denominator=max(0.06,camera+z2); scale=camera/denominator
            source.append((cx+x,cy+y)); dest.append((cx+x1*scale,cy+y2*scale))
        return self._quad_transform(source,dest)
    def _safe_projective_transform(self,item,transform):
        rect=item.boundingRect(); points=[rect.topLeft(),rect.topRight(),rect.bottomLeft(),rect.bottomRight(),rect.center()]; denominators=[]
        # A projective denominator is linear over the rectangle. If corner signs differ,
        # a zero horizon crosses the item even when no sampled corner itself is near zero.
        for point in points:
            denominator=transform.m13()*point.x()+transform.m23()*point.y()+transform.m33(); denominators.append(denominator)
            if not math.isfinite(denominator) or abs(denominator)<0.003:return False
            mapped=transform.map(point)
            if not math.isfinite(mapped.x()) or not math.isfinite(mapped.y()) or abs(mapped.x())>5000000 or abs(mapped.y())>5000000:return False
        return all(v>0 for v in denominators) or all(v<0 for v in denominators)
    def wheelEvent(self,e):
        delta=e.angleDelta().y()
        # On Windows, Alt+wheel can arrive as a horizontal-scroll event with Y == 0.
        # Previously that zero was treated as a negative wheel step, causing endless zoom-out.
        if delta==0:
            e.accept(); return
        if e.modifiers() & Qt.ControlModifier:
            factor=1.08 if delta>0 else 1/1.08
            self.logo.setScale(max(.12,min(8,self.logo.scale()*factor)))
        else:
            factor=1.12 if delta>0 else 1/1.12; current=self.transform().m11(); target=current*factor
            if 0.15 <= target <= 8.0: self.scale(factor,factor)
        self.viewChanged.emit()
        e.accept()
    def resizeEvent(self,event):
        super().resizeEvent(event); self.viewChanged.emit()
    def scrollContentsBy(self,dx,dy):
        super().scrollContentsBy(dx,dy); self.viewChanged.emit()
    def mouseDoubleClickEvent(self,e):
        if e.button()==Qt.LeftButton and self.selection_handler:
            scene_pos=self.mapToScene(e.position().toPoint())
            # Pick the topmost selectable composition item under the cursor. Child render items
            # resolve back to their selectable parent LogoItem/ImageItem.
            for hit in self.scene().items(scene_pos):
                item=hit
                while item is not None and not (item.flags() & QGraphicsItem.ItemIsSelectable): item=item.parentItem()
                if item is not None and item.isVisible():
                    self.selection_handler(item,False); e.accept(); return
        super().mouseDoubleClickEvent(e)
    def mousePressEvent(self,e):
        # Selection authority lives in the OBJECTS stack. The canvas manipulates that selection only.
        hit=True
        if e.button()==Qt.MiddleButton:
            self.logo.setTransform(QTransform()); self.logo.setRotation(0); self.logo.setScale(1); e.accept(); return
        if hit and e.button()==Qt.LeftButton:
            if e.modifiers() & Qt.AltModifier:
                self.mode='plane3d'; self.last=e.position(); self.drag_origin=e.position()
                group=[item for item in self.selected_items if item.isVisible()] or [self.logo]
                anchors=[QPointF(item.pos()) for item in group]; self.group_center=QPointF(sum(p.x() for p in anchors)/len(anchors),sum(p.y() for p in anchors)/len(anchors))
                self.group_transform_states={item:{'pos':QPointF(item.pos()),'anchor':QPointF(item.pos()),'rotation':item.rotation(),'transform':QTransform(item.transform())} for item in group}
            else:
                self.mode='move'; self.start_scene=self.mapToScene(e.position().toPoint()); self.start_pos=QPointF(self.logo.pos()); self.group_start_positions={item:QPointF(item.pos()) for item in self.selected_items if item.isVisible()}
            e.accept(); return
        if hit and e.button()==Qt.RightButton:
            self.logo.setSelected(True)
            mods=e.modifiers(); self.mode='turn3d' if (mods&Qt.ControlModifier and mods&Qt.AltModifier) else 'perspective' if mods&Qt.AltModifier else 'skew' if mods&Qt.ControlModifier else 'rotate'
            self.last=e.position(); self.drag_origin=e.position(); self.base_transform=self.logo.transform(); self.base_rotation=self.logo.rotation(); self.base_scale=self.logo.scale(); self.start_extrude_angle=getattr(self.model,'extrude_angle',45) if self.model else 45; self.start_extrude_depth=getattr(self.model,'extrude_depth',0) if self.model else 0; self.start_extrude_taper=getattr(self.model,'extrude_taper',0) if self.model else 0
            # Geometry gestures use the current stack selection. Extrude/taper remain active-object only.
            group=[item for item in self.selected_items if item.isVisible()] if self.mode!='turn3d' else [self.logo]
            if not group: group=[self.logo]
            anchors=[QPointF(item.pos()) for item in group]; self.group_center=QPointF(sum(p.x() for p in anchors)/len(anchors),sum(p.y() for p in anchors)/len(anchors))
            self.group_transform_states={item:{'pos':QPointF(item.pos()),'anchor':QPointF(item.pos()),'rotation':item.rotation(),'transform':QTransform(item.transform())} for item in group}
            e.accept(); return
        super().mousePressEvent(e)
    def mouseMoveEvent(self,e):
        if self.mode=='move':
            delta=self.mapToScene(e.position().toPoint())-self.start_scene
            if e.modifiers() & Qt.ShiftModifier:
                if abs(delta.x())>=abs(delta.y()): delta.setY(0)
                else: delta.setX(0)
            target=self.start_pos+delta
            if self.snap_enabled:
                g=max(1,self.grid_spacing); target.setX(round(target.x()/g)*g); target.setY(round(target.y()/g)*g)
            applied=target-self.start_pos
            movers=self.group_start_positions or {self.logo:self.start_pos}
            for item,start in movers.items(): item.setPos(start+applied)
            e.accept(); return
        if self.mode and self.last is not None:
            dx=e.position().x()-self.last.x(); dy=e.position().y()-self.last.y()
            total_dx=e.position().x()-self.drag_origin.x(); total_dy=e.position().y()-self.drag_origin.y()
            if self.mode=='rotate':
                angle=total_dx*.45; rad=math.radians(angle); cs=math.cos(rad); sn=math.sin(rad)
                for item,state in self.group_transform_states.items():
                    rel=state['anchor']-self.group_center; mapped=QPointF(rel.x()*cs-rel.y()*sn,rel.x()*sn+rel.y()*cs); item.setPos(self.group_center+mapped); item.setRotation(state['rotation']+angle)
            elif self.mode=='skew':
                sx=total_dx/180.0; sy=total_dy/180.0; group_tx=QTransform(); group_tx.shear(sx,sy)
                for item,state in self.group_transform_states.items():
                    rel=state['anchor']-self.group_center; mapped=group_tx.map(rel); item.setPos(self.group_center+mapped); item.setTransform(state['transform']*group_tx)
            elif self.mode=='plane3d':
                # Rigid invisible plane: every selected object shares one 3D orientation while
                # retaining its independent layer identity and composition position.
                for item,state in self.group_transform_states.items():
                    delta=self._plane_turn_delta(item,total_dx,total_dy); candidate=state['transform']*delta
                    item.setPos(state['pos']); item.setTransform(candidate)
            elif self.mode=='perspective':
                # Build a finite destination quadrilateral from the drag instead of editing raw
                # projective coefficients. Left/right and up/down now have symmetric ranges.
                proposals={}
                for item,state in self.group_transform_states.items():
                    quad_delta=self._perspective_quad_delta(item,total_dx,total_dy)
                    candidate=state['transform']*quad_delta
                    if self._safe_projective_transform(item,candidate): proposals[item]=candidate
                    else: proposals[item]=state['transform']
                for item,state in self.group_transform_states.items():
                    item.setPos(state['pos']); item.setTransform(proposals[item])
            elif self.mode=='turn3d' and self.model is not None:
                total_dx=e.position().x()-self.drag_origin.x(); total_dy=e.position().y()-self.drag_origin.y()
                if e.modifiers() & Qt.ShiftModifier:
                    self.model.extrude_taper=max(-45,min(65,round(self.start_extrude_taper-total_dy*.35)))
                else:
                    if self.extrude_item:self.extrude_item.prepareGeometryChange()
                    if self.logo:self.logo.prepareGeometryChange()
                    self.model.extrude_angle=round((self.start_extrude_angle+total_dx*.65)%360); self.model.extrude_depth=max(0,min(100,round(self.start_extrude_depth-total_dy*.45)))
                if self.extrude_item: self.extrude_item.update()
            e.accept(); return
        super().mouseMoveEvent(e)
    def mouseReleaseEvent(self,e):
        if self.mode:
            self.mode=None; self.last=None; self.group_transform_states={}; e.accept(); return
        super().mouseReleaseEvent(e)

class ShortcutLabel(QLabel):
    doubleClicked=Signal()
    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.LeftButton:self.doubleClicked.emit(); event.accept(); return
        super().mouseDoubleClickEvent(event)

class CanvasMinimap(QWidget):
    def __init__(self,view,objects,parent=None):
        super().__init__(parent); self.view=view; self.objects=objects
        self.setMinimumSize(180,120); self.setToolTip('Click or drag to pan the canvas')
        view.scene().changed.connect(lambda _:self.update()); view.viewChanged.connect(self.update)
    def map_rect(self):
        scene=self.view.sceneRect(); area=QRectF(self.rect()).adjusted(4,4,-4,-4)
        if scene.isEmpty() or area.isEmpty():return QRectF()
        scale=min(area.width()/scene.width(),area.height()/scene.height())
        w=scene.width()*scale; h=scene.height()*scale
        return QRectF(area.center().x()-w/2,area.center().y()-h/2,w,h)
    def paintEvent(self,event):
        p=QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.fillRect(self.rect(),QColor('#151310'))
        scene=self.view.sceneRect(); target=self.map_rect()
        if target.isEmpty():return
        p.fillRect(target,QColor('#35312a')); p.save(); p.setClipRect(target)
        tx=QTransform(); tx.translate(target.left(),target.top()); tx.scale(target.width()/scene.width(),target.height()/scene.height()); tx.translate(-scene.left(),-scene.top()); p.setTransform(tx)
        for obj in self.objects():
            if not obj.visible:continue
            if isinstance(obj.item,ImageItem):
                p.save(); p.setTransform(obj.item.sceneTransform(),True); p.drawPixmap(obj.item.boundingRect(),obj.item.pixmap,QRectF(obj.item.pixmap.rect())); p.restore()
            else:
                p.fillPath(obj.item.sceneTransform().map(obj.item.textPath()),QColor(getattr(obj.model,'fill1','#f3a62a')))
        viewport=self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        pen=QPen(QColor('#70d7d1'),2); pen.setCosmetic(True); p.setPen(pen); p.setBrush(Qt.NoBrush); p.drawRect(viewport); p.restore()
        p.setPen(QPen(QColor('#87602b'),1)); p.drawRect(target)
    def pan(self,pos):
        target=self.map_rect(); scene=self.view.sceneRect()
        if target.isEmpty():return
        x=max(target.left(),min(target.right(),pos.x())); y=max(target.top(),min(target.bottom(),pos.y()))
        self.view.centerOn(scene.left()+(x-target.left())/target.width()*scene.width(),scene.top()+(y-target.top())/target.height()*scene.height())
        self.update()
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:self.pan(event.position()); event.accept(); return
        super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if event.buttons() & Qt.LeftButton:self.pan(event.position()); event.accept(); return
        super().mouseMoveEvent(event)

class CropPreview(QWidget):
    cropChanged=Signal(QRect)
    def __init__(self,image,crop,parent=None):
        super().__init__(parent); self.image=image; self.crop=QRect(crop); self.start=None
        self.setMinimumSize(400,280); self.setMouseTracking(True)
    def image_rect(self):
        area=QRectF(self.rect()).adjusted(4,4,-4,-4)
        scale=min(area.width()/self.image.width(),area.height()/self.image.height())
        w=self.image.width()*scale; h=self.image.height()*scale
        return QRectF(area.center().x()-w/2,area.center().y()-h/2,w,h)
    def set_crop(self,crop):
        self.crop=QRect(crop); self.update()
    def paintEvent(self,event):
        p=QPainter(self); p.fillRect(self.rect(),QColor('#151310')); target=self.image_rect()
        p.fillRect(target,QColor('#b5b5b5')); p.save(); p.setClipRect(target)
        cell=12
        for y in range(int(target.top()),int(target.bottom())+cell,cell):
            for x in range(int(target.left()),int(target.right())+cell,cell):
                if ((x-int(target.left()))//cell+(y-int(target.top()))//cell)%2:p.fillRect(x,y,cell,cell,QColor('#777777'))
        p.drawImage(target,self.image)
        sx=target.width()/self.image.width(); sy=target.height()/self.image.height()
        selected=QRectF(target.left()+self.crop.x()*sx,target.top()+self.crop.y()*sy,self.crop.width()*sx,self.crop.height()*sy)
        p.setPen(QPen(QColor('#70d7d1'),2)); p.setBrush(Qt.NoBrush); p.drawRect(selected); p.restore()
    def image_point(self,pos):
        target=self.image_rect()
        x=round((pos.x()-target.left())/target.width()*self.image.width())
        y=round((pos.y()-target.top())/target.height()*self.image.height())
        return max(0,min(self.image.width(),x)),max(0,min(self.image.height(),y))
    def drag_to(self,pos):
        x,y=self.image_point(pos); x0,y0=self.start
        left=min(x0,x); top=min(y0,y)
        if left>=self.image.width():left=self.image.width()-1
        if top>=self.image.height():top=self.image.height()-1
        crop=QRect(left,top,max(1,abs(x-x0)),max(1,abs(y-y0)))
        self.set_crop(crop); self.cropChanged.emit(crop)
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:self.start=self.image_point(event.position()); self.drag_to(event.position()); event.accept(); return
        super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self.start is not None and event.buttons() & Qt.LeftButton:self.drag_to(event.position()); event.accept(); return
        super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):
        if self.start is not None and event.button()==Qt.LeftButton:self.drag_to(event.position()); self.start=None; event.accept(); return
        super().mouseReleaseEvent(event)

class ExportPreviewDialog(QDialog):
    def __init__(self,image,crop,parent=None):
        super().__init__(parent); self.setWindowTitle('EXPORT PREVIEW / CROP'); self.resize(760,600)
        layout=QVBoxLayout(self); layout.addWidget(QLabel('Drag to crop, or enter coordinates in canvas pixels.'))
        self.preview=CropPreview(image,crop); layout.addWidget(self.preview,1)
        row=QHBoxLayout(); self.fields=[]
        for name,maximum in [('X',image.width()-1),('Y',image.height()-1),('WIDTH',image.width()),('HEIGHT',image.height())]:
            row.addWidget(QLabel(name)); spin=QSpinBox(); spin.setRange(0 if name in ('X','Y') else 1,maximum); row.addWidget(spin); self.fields.append(spin)
            spin.valueChanged.connect(self.fields_changed)
        layout.addLayout(row); self.preview.cropChanged.connect(self.set_crop); self.set_crop(crop)
        buttons=QHBoxLayout(); reset=QPushButton('FULL CANVAS'); reset.clicked.connect(lambda:self.set_crop(QRect(0,0,image.width(),image.height()))); buttons.addWidget(reset); buttons.addStretch()
        cancel=QPushButton('CANCEL'); cancel.clicked.connect(self.reject); buttons.addWidget(cancel)
        accept=QPushButton('USE CROP'); accept.clicked.connect(self.accept); buttons.addWidget(accept); layout.addLayout(buttons)
    def set_crop(self,crop):
        for spin,value in zip(self.fields,(crop.x(),crop.y(),crop.width(),crop.height())):
            spin.blockSignals(True); spin.setValue(value); spin.blockSignals(False)
        self.preview.set_crop(crop)
    def fields_changed(self,value):
        x,y,w,h=(spin.value() for spin in self.fields)
        w=min(w,self.preview.image.width()-x); h=min(h,self.preview.image.height()-y)
        self.set_crop(QRect(x,y,w,h))

class MotifGlyph(QLabel):
    def __init__(self, glyph, parent=None):
        super().__init__('', parent); self.glyph=glyph; self.angle=0; self.active=False
        self.setFixedSize(18,24); self.setAttribute(Qt.WA_TransparentForMouseEvents,True)
    def setState(self, active, rotated):
        self.active=active; self.angle=90 if rotated else 0; self.update()
    def paintEvent(self,event):
        p=QPainter(self); p.setRenderHint(QPainter.Antialiasing,True)
        p.setPen(QColor('#ff6b52' if self.active else '#a94a3d'))
        f=self.font(); f.setFamily('Consolas'); f.setBold(self.active); f.setPointSize(10); p.setFont(f)
        p.translate(self.width()/2,self.height()/2); p.rotate(self.angle)
        p.drawText(QRectF(-10,-10,20,20),Qt.AlignCenter,self.glyph)

class MotifStrip(QWidget):
    def __init__(self,glyph,count=3,parent=None):
        super().__init__(parent); h=QHBoxLayout(self); h.setContentsMargins(0,0,0,0); h.setSpacing(0); self.glyphs=[]
        for _ in range(count):
            g=MotifGlyph(glyph,self); self.glyphs.append(g); h.addWidget(g)
    def setState(self,active,rotated):
        for g in self.glyphs: g.setState(active,rotated)

class ReactiveModuleHeader(QWidget):
    toggled=Signal(bool)
    def __init__(self,title,glyph,opened=False,parent=None):
        super().__init__(parent); self.opened=opened; self.setCursor(Qt.PointingHandCursor)
        h=QHBoxLayout(self); h.setContentsMargins(4,2,4,2); h.setSpacing(4)
        self.outer=MotifStrip(glyph,3,self); h.addWidget(self.outer)
        self.button=QToolButton(self); self.button.setText(title); self.button.setObjectName('moduleButton'); self.button.setAttribute(Qt.WA_TransparentForMouseEvents,True); h.addWidget(self.button)
        self.inner=MotifStrip(glyph,3,self); h.addWidget(self.inner)
        self.applyState()
    def applyState(self):
        # Collapsed: native orientation. Expanded: each individual glyph rotates 90 degrees,
        # but the three glyph positions remain in a horizontal strip.
        self.outer.setState(self.opened,self.opened)
        self.inner.setState(self.opened,self.opened)
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.opened=not self.opened; self.applyState(); self.toggled.emit(self.opened); event.accept(); return
        super().mousePressEvent(event)

class ExtrudeItem(QGraphicsItem):
    def __init__(self,parent=None,model=None):
        super().__init__(parent); self.m=model; self.setZValue(-20); self.setFlag(QGraphicsItem.ItemStacksBehindParent,True); self.setAcceptedMouseButtons(Qt.NoButton)
        self._faces_cache_key=None; self._faces_cache=[]; self._resolved_cache_key=None; self._resolved_cache=None
    def boundingRect(self):
        if self.parentItem() and hasattr(self.parentItem(),'textPath'):
            d=getattr(self.m,'extrude_depth',0); return self.parentItem().textPath().boundingRect().adjusted(-d-40,-d-40,d+40,d+40)
        return QRectF(-450,-250,900,500)
    def setEffect(self,name,value): self.prepareGeometryChange(); setattr(self.m,name,int(value)); self.update()
    def setColor(self,name,color): setattr(self.m,name+'_color',color.name()); self.update()
    def _mix(self,a,b,t):
        return QColor(round(a.red()*(1-t)+b.red()*t),round(a.green()*(1-t)+b.green()*t),round(a.blue()*(1-t)+b.blue()*t))
    def _rear_point(self,pt,center,depth_vec,taper):
        scale=max(.35,1.0-taper); return QPointF(center.x()+(pt.x()-center.x())*scale+depth_vec.x(),center.y()+(pt.y()-center.y())*scale+depth_vec.y())
    def _quad_path(self,a,b,rb,ra):
        q=QPainterPath(); q.moveTo(a); q.lineTo(b); q.lineTo(rb); q.lineTo(ra); q.closeSubpath(); return q
    def _quad_brush(self,quad_br,a,b,ra,rb):
        c1=QColor(getattr(self.m,'extrude_color','#287f9c')); c2=QColor(getattr(self.m,'extrude_color2','#70d7d1')); material=getattr(self.m,'extrude_surface','SOLID'); direction=getattr(self.m,'extrude_gradient_dir','ALONG DEPTH')
        front=QPointF((a.x()+b.x())*.5,(a.y()+b.y())*.5); rear=QPointF((ra.x()+rb.x())*.5,(ra.y()+rb.y())*.5)
        if material in ('SOLID','HAMMERED','CHROME','LIQUID METAL','IRIDESCENT'): return QBrush(c1)
        if material=='GRADIENT':
            if direction=='ALONG DEPTH': g=QLinearGradient(front,rear)
            elif direction=='HORIZONTAL': g=QLinearGradient(a,b)
            else:
                tangent=QPointF(b.x()-a.x(),b.y()-a.y()); length=max(.001,math.hypot(tangent.x(),tangent.y())); normal=QPointF(-tangent.y()/length,tangent.x()/length); c=quad_br.center(); span=max(8,quad_br.width()+quad_br.height()); g=QLinearGradient(c.x()-normal.x()*span*.5,c.y()-normal.y()*span*.5,c.x()+normal.x()*span*.5,c.y()+normal.y()*span*.5)
            g.setColorAt(0,c1); g.setColorAt(1,c2); return QBrush(g)
        g=QLinearGradient(front,rear)
        if material=='CHROME':
            stops=[(0.00,QColor('#111820')),(0.16,QColor('#dcecff')),(0.28,QColor('#4b6677')),(0.43,QColor('#f8fdff')),(0.58,QColor('#263b49')),(0.76,QColor('#a9c5d5')),(1.00,QColor('#0d151c'))]
        elif material=='LIQUID METAL':
            stops=[(0.00,QColor('#17232b')),(0.20,QColor('#829aa5')),(0.38,QColor('#ffffff')),(0.52,QColor('#40545d')),(0.70,QColor('#d9edf3')),(1.00,QColor('#1b282e'))]
        else:
            stops=[(0.00,QColor('#ff5ca8')),(0.18,QColor('#ffb14a')),(0.36,QColor('#e8f65b')),(0.54,QColor('#4ee3c1')),(0.72,QColor('#54a8ff')),(0.88,QColor('#a272ff')),(1.00,QColor('#ff5ca8'))]
        for pos,col in stops:g.setColorAt(pos,col)
        return QBrush(g)
    def _draw_material_overlay(self,p,quad,br,material):
        if material not in ('LIQUID METAL','HAMMERED'): return
        p.save(); p.setClipPath(quad)
        if material=='LIQUID METAL':
            # Soft specular ribbons make the banded metal feel less mechanically linear.
            pen=QPen(QColor(255,255,255,48),1.2); pen.setCosmetic(True); p.setPen(pen)
            y=br.top()-8
            while y<br.bottom()+8:
                wave=QPainterPath(); wave.moveTo(br.left()-10,y); wave.cubicTo(br.center().x()-.25*br.width(),y-5,br.center().x()+.1*br.width(),y+6,br.right()+10,y-2); p.drawPath(wave); y+=11
        else:
            # Deterministic hammered dimples, clipped to each visible side plane.
            base=max(5.0,float(getattr(self.m,'extrude_texture_spacing',5))*1.6); x=br.left()-base; row=0
            while x<br.right()+base:
                y=br.top()-base+(row%2)*base*.45
                while y<br.bottom()+base:
                    r=1.2+((int(x*7+y*11)&7)/7.0)*2.1; p.setPen(QPen(QColor(0,0,0,42),.7)); p.setBrush(QColor(255,255,255,24)); p.drawEllipse(QPointF(x,y),r,r*.72); y+=base
                x+=base; row+=1
        p.restore()
    def _draw_unified_material(self,p,mask,bounds,depth_vec,material,opacity):
        if material not in ('CHROME','LIQUID METAL','IRIDESCENT','HAMMERED') or mask.isEmpty(): return
        direction=getattr(self.m,'extrude_gradient_dir','ALONG DEPTH'); c=bounds.center(); span=max(8.0,bounds.width()+bounds.height())
        if direction=='HORIZONTAL': start=QPointF(bounds.left(),c.y()); end=QPointF(bounds.right(),c.y())
        elif direction=='VERTICAL': start=QPointF(c.x(),bounds.top()); end=QPointF(c.x(),bounds.bottom())
        else:
            length=max(.001,math.hypot(depth_vec.x(),depth_vec.y())); un=QPointF(depth_vec.x()/length,depth_vec.y()/length); start=QPointF(c.x()-un.x()*span*.5,c.y()-un.y()*span*.5); end=QPointF(c.x()+un.x()*span*.5,c.y()+un.y()*span*.5)
        p.save(); p.setOpacity(opacity); p.setClipPath(mask)
        if material=='HAMMERED':
            base=QColor(getattr(self.m,'extrude_color','#287f9c')); p.fillPath(mask,QBrush(base)); cell=max(7.0,float(getattr(self.m,'extrude_texture_spacing',5))*1.8); x=bounds.left()-cell; row=0
            while x<bounds.right()+cell:
                y=bounds.top()-cell+(row%2)*cell*.45
                while y<bounds.bottom()+cell:
                    r=1.5+((int(x*7+y*11)&7)/7.0)*2.5; p.setPen(QPen(QColor(0,0,0,45),.8)); p.setBrush(QColor(255,255,255,28)); p.drawEllipse(QPointF(x,y),r,r*.72); y+=cell
                x+=cell; row+=1
            p.restore(); return
        g=QLinearGradient(start,end)
        if material=='CHROME': stops=[(0,QColor('#101820')),(0.12,QColor('#cfdeea')),(0.22,QColor('#526873')),(0.36,QColor('#ffffff')),(0.50,QColor('#263640')),(0.66,QColor('#dcecf4')),(0.80,QColor('#718994')),(1,QColor('#111a20'))]
        elif material=='LIQUID METAL': stops=[(0,QColor('#17242b')),(0.16,QColor('#78919c')),(0.31,QColor('#f8ffff')),(0.47,QColor('#40545d')),(0.64,QColor('#d8edf3')),(0.82,QColor('#5b717a')),(1,QColor('#19272d'))]
        else: stops=[(0,QColor('#ff5ca8')),(.17,QColor('#ffb14a')),(.34,QColor('#e8f65b')),(.51,QColor('#4ee3c1')),(.68,QColor('#54a8ff')),(.85,QColor('#a272ff')),(1,QColor('#ff5ca8'))]
        for pos,col in stops:g.setColorAt(pos,col)
        p.fillPath(mask,QBrush(g))
        if material=='LIQUID METAL':
            pen=QPen(QColor(255,255,255,38),1.1); pen.setCosmetic(True); p.setPen(pen); y=bounds.top()-10
            while y<bounds.bottom()+10:
                wave=QPainterPath(); wave.moveTo(bounds.left()-10,y); wave.cubicTo(bounds.center().x()-.3*bounds.width(),y-4,bounds.center().x()+.15*bounds.width(),y+5,bounds.right()+10,y-2); p.drawPath(wave); y+=13
        p.restore()
    def _draw_local_texture(self,p,quad,a,b,ra,rb):
        mode=getattr(self.m,'extrude_texture','NONE'); strength=getattr(self.m,'extrude_texture_strength',35)
        if mode=='NONE' or strength<=0:return
        direction=getattr(self.m,'extrude_texture_dir','HORIZONTAL'); spacing=max(1.0,float(getattr(self.m,'extrude_texture_spacing',5))); base=QColor(getattr(self.m,'extrude_texture_color','#111111')); alpha=max(8,min(175,int(strength*1.65)))
        u=QPointF(b.x()-a.x(),b.y()-a.y()); v=QPointF(ra.x()-a.x(),ra.y()-a.y()); lu=max(.001,math.hypot(u.x(),u.y())); lv=max(.001,math.hypot(v.x(),v.y())); un=QPointF(u.x()/lu,u.y()/lu); vn=QPointF(v.x()/lv,v.y()/lv)
        p.save(); p.setClipPath(quad)
        def draw_segment(p0,p1,color,width): pen=QPen(color,width); pen.setCosmetic(True); p.setPen(pen); p.drawLine(p0,p1)
        if direction=='HORIZONTAL':
            # Contour-U mapping: every groove uses the same normalized depth V.
            # Shared quad edges therefore meet at identical points, including taper.
            nominal=max(1.0,(math.hypot(ra.x()-a.x(),ra.y()-a.y())+math.hypot(rb.x()-b.x(),rb.y()-b.y()))*.5)
            gap=max(.8,spacing*(.32 if mode=='BRUSHED' else 1.0)); step=min(1.0,gap/nominal); t=0.0; i=0
            while t<=1.0001:
                p0=QPointF(a.x()+(ra.x()-a.x())*t,a.y()+(ra.y()-a.y())*t); p1=QPointF(b.x()+(rb.x()-b.x())*t,b.y()+(rb.y()-b.y())*t)
                r=((i*37)%13)/12
                if mode=='BRUSHED':
                    col=QColor(255,255,255,int(alpha*(.08+.16*r))) if i%4==0 else QColor(base.red(),base.green(),base.blue(),int(alpha*(.16+.28*r))); draw_segment(p0,p1,col,.45 if i%5 else .7)
                else:
                    dark=QColor(base); dark.setAlpha(alpha); draw_segment(p0,p1,dark,1)
                    t2=min(1.0,t+max(.7,min(1.8,spacing*.18))/nominal); q0=QPointF(a.x()+(ra.x()-a.x())*t2,a.y()+(ra.y()-a.y())*t2); q1=QPointF(b.x()+(rb.x()-b.x())*t2,b.y()+(rb.y()-b.y())*t2); light=QColor(255,255,255,max(8,int(alpha*.38))); draw_segment(q0,q1,light,.7)
                t+=step; i+=1
            p.restore(); return
        if mode=='BRUSHED':
            gap=max(.8,spacing*.32); i=0
            # HORIZONTAL follows the contour tangent; VERTICAL follows extrusion depth.
            if direction=='VERTICAL':
                d=0.0
                while d<=lu+gap:
                    r=((i*37)%13)/12; c=QColor(255,255,255,int(alpha*(.08+.16*r))) if i%4==0 else QColor(base.red(),base.green(),base.blue(),int(alpha*(.16+.28*r)))
                    p0=QPointF(a.x()+un.x()*d,a.y()+un.y()*d); p1=QPointF(p0.x()+vn.x()*lv,p0.y()+vn.y()*lv); draw_segment(p0,p1,c,.45 if i%5 else .7); d+=gap; i+=1
            else:
                d=0.0
                while d<=lv+gap:
                    r=((i*37)%13)/12; c=QColor(255,255,255,int(alpha*(.08+.16*r))) if i%4==0 else QColor(base.red(),base.green(),base.blue(),int(alpha*(.16+.28*r)))
                    p0=QPointF(a.x()+vn.x()*d,a.y()+vn.y()*d); p1=QPointF(p0.x()+un.x()*lu,p0.y()+un.y()*lu)
                    if direction=='ALONG DEPTH': p1=QPointF(p1.x()+vn.x()*min(3,lv*.2),p1.y()+vn.y()*min(3,lv*.2))
                    draw_segment(p0,p1,c,.45 if i%5 else .7); d+=gap; i+=1
        else:
            dark=QColor(base); dark.setAlpha(alpha); light=QColor(255,255,255,max(8,int(alpha*.38))); off=max(.7,min(1.8,spacing*.18))
            if direction=='VERTICAL':
                d=0.0
                while d<=lu+spacing:
                    p0=QPointF(a.x()+un.x()*d,a.y()+un.y()*d); p1=QPointF(p0.x()+vn.x()*lv,p0.y()+vn.y()*lv); draw_segment(p0,p1,dark,1); draw_segment(QPointF(p0.x()+un.x()*off,p0.y()+un.y()*off),QPointF(p1.x()+un.x()*off,p1.y()+un.y()*off),light,.7); d+=spacing
            else:
                d=0.0
                while d<=lv+spacing:
                    p0=QPointF(a.x()+vn.x()*d,a.y()+vn.y()*d); p1=QPointF(p0.x()+un.x()*lu,p0.y()+un.y()*lu); draw_segment(p0,p1,dark,1); draw_segment(QPointF(p0.x()+vn.x()*off,p0.y()+vn.y()*off),QPointF(p1.x()+vn.x()*off,p1.y()+vn.y()*off),light,.7); d+=spacing
        p.restore()
    def _draw_continuous_texture(self,p,mask,bounds,depth_vec):
        mode=getattr(self.m,'extrude_texture','NONE'); strength=getattr(self.m,'extrude_texture_strength',35); direction=getattr(self.m,'extrude_texture_dir','HORIZONTAL')
        if mode=='NONE' or strength<=0 or direction!='ALONG DEPTH': return
        spacing=max(1.0,float(getattr(self.m,'extrude_texture_spacing',5))); base=QColor(getattr(self.m,'extrude_texture_color','#111111')); alpha=max(8,min(175,int(strength*1.65)))
        length=max(.001,math.hypot(depth_vec.x(),depth_vec.y())); un=QPointF(depth_vec.x()/length,depth_vec.y()/length); nn=QPointF(-un.y(),un.x()); c=bounds.center(); span=bounds.width()+bounds.height()+length*2
        p.save(); p.setClipPath(mask)
        def pen(col,w): q=QPen(col,w); q.setCosmetic(True); return q
        gap=max(.8,spacing*(.32 if mode=='BRUSHED' else 1.0)); k=-span
        while k<=span:
            origin=QPointF(c.x()+nn.x()*k,c.y()+nn.y()*k); a=QPointF(origin.x()-un.x()*span,origin.y()-un.y()*span); b=QPointF(origin.x()+un.x()*span,origin.y()+un.y()*span)
            dark=QColor(base); dark.setAlpha(alpha if mode=='MILLED' else int(alpha*.28)); p.setPen(pen(dark,1 if mode=='MILLED' else .5)); p.drawLine(a,b)
            if mode=='MILLED':
                light=QColor(255,255,255,max(8,int(alpha*.38))); off=max(.7,min(1.8,spacing*.18)); p.setPen(pen(light,.7)); p.drawLine(QPointF(a.x()+nn.x()*off,a.y()+nn.y()*off),QPointF(b.x()+nn.x()*off,b.y()+nn.y()*off))
            k+=gap
        p.restore()
    def paint(self,p,option,widget=None):
        parent=self.parentItem(); depth=getattr(self.m,'extrude_depth',0)
        if not parent or not hasattr(parent,'textPath') or depth<=0:return
        path=parent.textPath(); center=path.boundingRect().center(); ang=math.radians(getattr(self.m,'extrude_angle',45)); depth_vec=QPointF(math.cos(ang)*depth,math.sin(ang)*depth); taper=getattr(self.m,'extrude_taper',0)/100
        shade=getattr(self.m,'extrude_shade',35); contrast=getattr(self.m,'extrude_contrast',35); overlay=QColor(0,0,0,max(0,min(105,int(shade*.65+contrast*.2))))
        p.setRenderHint(QPainter.Antialiasing,True)
        faces_key=(getattr(parent,'_path_cache_key',None),depth,round(depth_vec.x(),6),round(depth_vec.y(),6),round(taper,6))
        if faces_key!=self._faces_cache_key:
            polygons=path.toSubpathPolygons(QTransform()); faces=[]
            for poly in polygons:
                pts=list(poly)
                if len(pts)<2: continue
                for i in range(len(pts)-1):
                    a,b=pts[i],pts[i+1]
                    if math.hypot(b.x()-a.x(),b.y()-a.y())<.35: continue
                    ra=self._rear_point(a,center,depth_vec,taper); rb=self._rear_point(b,center,depth_vec,taper)
                    cross=(b.x()-a.x())*depth_vec.y()-(b.y()-a.y())*depth_vec.x()
                    if abs(cross)<.05: continue
                    quad=self._quad_path(a,b,rb,ra); faces.append((cross,quad,a,b,ra,rb))
            faces.sort(key=lambda f:f[0])
            self._faces_cache_key=faces_key; self._faces_cache=faces
        faces=list(self._faces_cache)
        # Back-facing strips first; front-facing strips last.
        opacity=max(0.0,min(1.0,getattr(self.m,'extrude_opacity',100)/100.0))
        opaque=opacity>=.999
        resolved_key=(faces_key,opaque)
        if self._resolved_cache_key!=resolved_key:
            covered=QPainterPath(); resolved=[]
            if opaque:
                for cross,quad,a,b,ra,rb in reversed(faces):
                    visible=quad.subtracted(covered)
                    if not visible.isEmpty(): resolved.append((cross,visible,a,b,ra,rb))
                    covered=covered.united(quad)
                render_faces=list(reversed(resolved))
            else:
                render_faces=faces
                for _,quad,_,_,_,_ in faces: covered=covered.united(quad)
            self._resolved_cache_key=resolved_key; self._resolved_cache=(render_faces,covered)
        render_faces,texture_mask=self._resolved_cache
        if opaque:
            # An opaque union undercoat prevents antialias seams from revealing
            # the grid or rear geometry between neighboring contour planes.
            undercoat=QColor(getattr(self.m,'extrude_color','#287f9c')); undercoat.setAlpha(255)
            p.save(); p.setOpacity(1.0); p.setPen(Qt.NoPen); p.fillPath(texture_mask,QBrush(undercoat)); p.restore()
        material=getattr(self.m,'extrude_surface','SOLID'); special=material in ('CHROME','LIQUID METAL','IRIDESCENT','HAMMERED')
        p.save(); p.setOpacity(opacity)
        for cross,quad,a,b,ra,rb in render_faces:
            br=quad.boundingRect(); p.setPen(Qt.NoPen); p.fillPath(quad,QBrush(QColor(getattr(self.m,'extrude_color','#287f9c'))) if special else self._quad_brush(br,a,b,ra,rb))
        p.restore()
        self._draw_unified_material(p,texture_mask,texture_mask.boundingRect(),depth_vec,material,opacity)
        p.save(); p.setOpacity(opacity)
        if overlay.alpha()>0: p.fillPath(texture_mask,QBrush(overlay))
        for cross,quad,a,b,ra,rb in render_faces:
            if getattr(self.m,'extrude_texture_dir','HORIZONTAL')!='ALONG DEPTH': self._draw_local_texture(p,quad,a,b,ra,rb)
        p.restore()
        self._draw_continuous_texture(p,texture_mask,texture_mask.boundingRect(),depth_vec)
        if getattr(self.m,'extrude_rear_outline',False):
            t=QTransform(); scale=max(.35,1.0-taper); t.translate(depth_vec.x(),depth_vec.y()); t.translate(center.x(),center.y()); t.scale(scale,scale); t.translate(-center.x(),-center.y()); rear=t.map(path); pen=QPen(QColor(getattr(self.m,'extrude_outline_color','#17120f')),max(1,getattr(self.m,'extrude_rear_width',2))); pen.setJoinStyle(Qt.RoundJoin); p.setPen(pen); p.setBrush(Qt.NoBrush); p.drawPath(rear)

class EdgeOverlayItem(QGraphicsItem):
    def __init__(self,parent=None,model=None):
        super().__init__(parent); self.m=model; self.setZValue(20); self.setAcceptedMouseButtons(Qt.NoButton)
        self._outline_cache_key=None; self._outline_samples=[]; self._outline_runs=[]; self._candidate_cache=None; self._choice_cache={}
    def boundingRect(self):
        if self.parentItem() and hasattr(self.parentItem(),'textPath'):
            return self.parentItem().textPath().boundingRect().adjusted(-90,-135,90,145)
        return QRectF(-400,-220,800,440)
    def setEffect(self,name,value): self.prepareGeometryChange(); setattr(self.m,name,int(value)); self.update()
    def setColor(self,name,color): setattr(self.m,name+'_color',color.name()); self.update()
    def _seeded(self,n,seed=0):
        x=((n+seed*97)*1103515245+12345)&0x7fffffff; return (x%1000)/1000.0
    def _samples(self,path,step=3.0):
        br=path.boundingRect(); result=[]; x=br.left()+1; dy=1.5
        while x<br.right():
            ys=[]; y=br.top()-1
            while y<=br.bottom()+1:
                if path.contains(QPointF(x,y)): ys.append(y)
                y+=dy
            if ys: result.append((x,min(ys),max(ys)))
            x+=step
        return result
    def _runs(self,samples,max_gap=5.0):
        if not samples:return []
        runs=[[samples[0]]]
        for s in samples[1:]:
            if s[0]-runs[-1][-1][0] <= max_gap: runs[-1].append(s)
            else: runs.append([s])
        return [r for r in runs if len(r)>=2]
    def _bottom_candidates(self,runs):
        candidates=[]
        for run in runs:
            local=[]
            for i in range(1,len(run)-1):
                prev,cur,nxt=run[i-1],run[i],run[i+1]
                if cur[2]>=prev[2]-1 and cur[2]>=nxt[2]-1: local.append(cur)
            candidates.extend(local or [max(run,key=lambda s:s[2])])
        return candidates
    def _choose(self,candidates,count,seed,min_space=10):
        ranked=sorted(candidates,key=lambda s:self._seeded(round(s[0]*10),seed),reverse=True); chosen=[]
        for c in ranked:
            if all(abs(c[0]-q[0])>min_space for q in chosen): chosen.append(c)
            if len(chosen)>=count: break
        return sorted(chosen,key=lambda s:s[0])
    def _cached_choice(self,runs,kind,count,seed,spacing):
        key=(count,seed,spacing)
        cached=self._choice_cache.get(kind)
        if cached is None or cached[0]!=key:
            if self._candidate_cache is None:self._candidate_cache=self._bottom_candidates(runs)
            cached=(key,self._choose(self._candidate_cache,count,seed,spacing)); self._choice_cache[kind]=cached
        return cached[1]
    def _liquid_drip(self,x,bottom,width,length,roundness,p):
        # Wide merged root, tapered neck, rounded liquid bulb.
        root=width*1.35; neck=max(1.5,width*(.28+.18*(1-roundness)))
        q=QPainterPath(); q.moveTo(x-root,bottom-1)
        q.cubicTo(x-root*.55,bottom+4,x-root*.25,bottom+5,x-neck,bottom+8)
        q.lineTo(x-neck,bottom+max(8,length-width))
        q.cubicTo(x-neck,bottom+length,x-width*.55,bottom+length+width*.7,x,bottom+length+width*.82)
        q.cubicTo(x+width*.55,bottom+length+width*.7,x+neck,bottom+length,x+neck,bottom+max(8,length-width))
        q.lineTo(x+neck,bottom+8); q.cubicTo(x+root*.25,bottom+5,x+root*.55,bottom+4,x+root,bottom-1); q.closeSubpath(); p.drawPath(q)
    def paint(self,p,option,widget=None):
        parent=self.parentItem()
        if not parent or not hasattr(parent,'textPath'): return
        drips=getattr(self.m,'drips',0); ice=getattr(self.m,'ice',0); snow=getattr(self.m,'snow',0)
        fire=getattr(self.m,'fire',0); electric=getattr(self.m,'electric',0); smoke=getattr(self.m,'smoke',0)
        if drips<=0 and ice<=0 and snow<=0 and fire<=0 and electric<=0 and smoke<=0:return
        path=parent.textPath(); path_key=getattr(parent,'_path_cache_key',None)
        if path_key is None:
            samples=self._samples(path); runs=self._runs(samples); self._candidate_cache=None; self._choice_cache.clear()
        else:
            cache_key=(id(parent),path_key)
            if self._outline_cache_key!=cache_key:
                self._outline_samples=self._samples(path)
                self._outline_runs=self._runs(self._outline_samples)
                self._outline_cache_key=cache_key
                self._candidate_cache=None; self._choice_cache.clear()
            samples=self._outline_samples; runs=self._outline_runs
        p.setRenderHint(QPainter.Antialiasing,True); seed=getattr(self.m,'edge_seed',7)
        if samples and smoke>0:
            count=min(24,max(1,round(smoke*.24))); step=max(1,len(samples)//count)
            p.save(); p.setPen(Qt.NoPen)
            for i,(x,top,_) in enumerate(samples[::step][:count]):
                for j in range(3):
                    drift=(self._seeded(i*7+j,seed)-.5)*(12+j*8)
                    size=5+j*3+smoke*.06; y=top-8-j*(10+smoke*.12)
                    p.setBrush(QColor(160,165,170,max(10,round((85-j*17)*min(smoke,100)/100))))
                    p.drawEllipse(QRectF(x+drift-size/2,y-size/2,size,size))
            p.restore()
        if samples and fire>0:
            count=min(36,max(1,round(fire*.36))); step=max(1,len(samples)//count)
            p.save(); p.setPen(Qt.NoPen)
            for i,(x,top,_) in enumerate(samples[::step][:count]):
                height=8+fire*.47*(.5+self._seeded(i+20,seed)); width=4+fire*.06
                flame=QPainterPath(); flame.moveTo(x-width,top+2); flame.cubicTo(x-width,top-height*.35,x+width*.2,top-height*.55,x+(self._seeded(i+80,seed)-.5)*width,top-height); flame.cubicTo(x+width,top-height*.55,x+width,top-height*.2,x+width,top+2); flame.closeSubpath()
                gradient=QLinearGradient(x,top-height,x,top+2); gradient.setColorAt(0,QColor(255,60,0,180)); gradient.setColorAt(.55,QColor(255,130,0,230)); gradient.setColorAt(1,QColor(255,235,80,240)); p.fillPath(flame,QBrush(gradient))
            p.restore()
        if len(samples)>1 and electric>0:
            count=min(12,max(1,round(electric*.12))); p.save(); p.setBrush(Qt.NoBrush)
            for i in range(count):
                a=samples[min(len(samples)-1,int(self._seeded(i+41,seed)*len(samples)))]; b=samples[min(len(samples)-1,int(self._seeded(i+141,seed)*len(samples)))]
                bolt=QPainterPath(); bolt.moveTo(a[0],a[1])
                for j in range(1,5):
                    t=j/5; jitter=(self._seeded(i*7+j,seed)-.5)*(8+electric*.25)
                    bolt.lineTo(a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t-6+jitter)
                bolt.lineTo(b[0],b[1]); glow=QPen(QColor(60,160,255,90),5); glow.setJoinStyle(Qt.RoundJoin); p.setPen(glow); p.drawPath(bolt); p.setPen(QPen(QColor(225,250,255,240),1.3)); p.drawPath(bolt)
            p.restore()
        if drips>0:
            amount=max(1,getattr(self.m,'drip_amount',5)); length_ctl=getattr(self.m,'drip_length',35); width_ctl=getattr(self.m,'drip_width',45); var=getattr(self.m,'drip_variation',55)/100; roundness=getattr(self.m,'drip_roundness',70)/100
            points=self._cached_choice(runs,'drips',amount,seed,11)
            p.setPen(Qt.NoPen); p.setBrush(QColor(getattr(self.m,'drip_color','#19c9dc')))
            for i,(x,top,bottom) in enumerate(points):
                rv=self._seeded(i+31,seed); width=2.3+width_ctl*.065*(.6+rv*var); length=5+length_ctl*(.30+.70*self._seeded(i+7,seed)*var)
                self._liquid_drip(x,bottom,width,length,roundness,p)
                # Occasional tiny satellite drip close to a major one.
                if self._seeded(i+301,seed)<.38*var:
                    sx=x+(6 if self._seeded(i+401,seed)>.5 else -6); sw=max(1.5,width*.42); sl=max(5,length*(.22+.2*self._seeded(i+501,seed)))
                    self._liquid_drip(sx,bottom,sw,sl,roundness,p)
        if ice>0:
            amount=max(1,getattr(self.m,'ice_amount',7)); length_ctl=getattr(self.m,'ice_length',30); width_ctl=getattr(self.m,'ice_width',35); cluster=getattr(self.m,'ice_cluster',45)/100
            base=self._cached_choice(runs,'ice',amount,seed+11,12); points=[]
            for i,c in enumerate(base):
                points.append((c[0],c[1],c[2],1.0))
                if self._seeded(i+70,seed)<cluster: points.append((c[0]+5,c[1],c[2],.42))
                if self._seeded(i+170,seed)<cluster*.55: points.append((c[0]-5,c[1],c[2],.27))
            p.setPen(QPen(QColor('#efffff'),1)); p.setBrush(QColor(getattr(self.m,'ice_color','#bfefff')))
            # Frost shelf at attachment runs.
            for run in runs:
                if any(run[0][0]-5 <= q[0] <= run[-1][0]+5 for q in points):
                    shelf=QPainterPath(); shelf.moveTo(run[0][0],run[0][2]-2)
                    for x,top,bottom in run: shelf.lineTo(x,bottom+2+self._seeded(round(x),seed)*2)
                    for x,top,bottom in reversed(run): shelf.lineTo(x,bottom-2)
                    shelf.closeSubpath(); p.drawPath(shelf)
            for i,(x,top,bottom,scale) in enumerate(sorted(points,key=lambda s:s[0])):
                half=(2+width_ctl*.052*(.5+self._seeded(i+71,seed)))*max(.55,scale); length=(7+length_ctl*(.25+.9*self._seeded(i+91,seed)))*scale
                q=QPainterPath(); q.moveTo(x-half,bottom); q.lineTo(x+half,bottom); q.lineTo(x,bottom+length); q.closeSubpath(); p.drawPath(q)
        if snow>0:
            coverage=max(5,getattr(self.m,'snow_coverage',55)); depth=getattr(self.m,'snow_depth',20); lump=getattr(self.m,'snow_lumpiness',55)/100; over=getattr(self.m,'snow_overhang',35)/100
            snowc=QColor(getattr(self.m,'snow_color','#f6fbff')); shade=QColor(snowc); shade=shade.darker(125); shade.setAlpha(190)
            for ri,run in enumerate(runs):
                if self._seeded(ri+201,seed)*100>coverage: continue
                # Underside first for a subtle blue-gray lip.
                p.setPen(Qt.NoPen); p.setBrush(shade); under=QPainterPath(); under.moveTo(run[0][0]-4*over,run[0][1]+2)
                for x,top,bottom in run: under.lineTo(x,top+4+depth*.12)
                for x,top,bottom in reversed(run): under.lineTo(x,top+1)
                under.closeSubpath(); p.drawPath(under)
                p.setPen(QPen(QColor('#eef7ff'),1)); p.setBrush(snowc)
                bank=QPainterPath(); bank.moveTo(run[0][0]-5*over,run[0][1]+1)
                for i,(x,top,bottom) in enumerate(run): bank.lineTo(x,top-depth*(.07+.035*self._seeded(i+ri*17,seed)))
                for x,top,bottom in reversed(run): bank.lineTo(x,top+2+depth*.07)
                bank.closeSubpath(); p.drawPath(bank)
                stride=max(2,int(8-lump*5))
                for i,(x,top,bottom) in enumerate(run[::stride]):
                    w=7+11*self._seeded(i+ri*13,seed); h=3+depth*(.11+.15*self._seeded(i+151,seed))*max(.35,lump)
                    p.drawEllipse(QRectF(x-w*(.5+.25*over),top-h*.72,w*(1+over*.38),h))

class Main(QMainWindow):
    def __init__(self):
        super().__init__(); self.m=Model(); self.m.bold=False; self.m.italic=False; self.m.underline=False; self.m.strike=False; self.m.super_mode=0; self.m.tracking=0; self.m.hstretch=100; self.m.baseline=0; self.m.loco=25; self.m.typed_text_original=self.m.text; self.m.drips=0; self.m.ice=0; self.m.snow=0; self.m.drip_color='#19c9dc'; self.m.ice_color='#bfefff'; self.m.snow_color='#f6fbff'; self.m.drip_amount=5; self.m.drip_length=35; self.m.drip_width=45; self.m.drip_variation=55; self.m.drip_roundness=70; self.m.extrude_depth=0; self.m.extrude_angle=45; self.m.extrude_shade=35; self.m.extrude_outline=0; self.m.extrude_taper=0; self.m.extrude_contrast=35; self.m.extrude_opacity=100; self.m.extrude_rear_outline=False; self.m.extrude_rear_width=2; self.m.extrude_surface='SOLID'; self.m.extrude_gradient_dir='ALONG DEPTH'; self.m.extrude_color2='#70d7d1'; self.m.extrude_texture='NONE'; self.m.extrude_texture_dir='HORIZONTAL'; self.m.extrude_texture_spacing=5; self.m.extrude_texture_strength=35; self.m.extrude_texture_color='#111111'; self.m.extrude_color='#287f9c'; self.m.exporting=False; self.m.face_surface='SOLID'; self.m.bevel_style='OUTER'; self.m.bevel_highlight=55; self.m.bevel_shadow=45; self.m.bevel_softness=35; self.m.gloss=0; self.m.gloss_size=35; self.m.gloss_strength=70; self.m.gloss_profile='SOFT'; self.m.extrude_outline_color='#17120f'; self.m.ice_amount=7; self.m.ice_length=30; self.m.ice_width=35; self.m.ice_cluster=45; self.m.snow_coverage=55; self.m.snow_depth=20; self.m.snow_lumpiness=55; self.m.snow_overhang=35; self.m.edge_seed=7; self.m.canvas_tone=0; self.default_model_state=dict(self.m.__dict__); self.project_path=None; self._history=[]; self._history_index=-1; self._history_restoring=False; self._history_last=None; self.resize(1450,900); self.make_ui(); self.setup_history_and_telemetry()
        self.setWindowTitle(f'Go!LoGo // BUILD {APP_VERSION}')
        self.data_dir=Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation))/'GoLoGo'
        self.settings=QSettings(str(self.data_dir/'settings.ini'),QSettings.IniFormat)
        self.recovery_path=self.data_dir/'recovery'/f'{uuid.uuid4().hex}.gologo'
        self._recovery_lock=None
        self._export_worker=None; self._export_pending=False; self.export_crop=None
        self._psd_import_worker=None; self._psd_import_pending=False; self._project_generation=0
        QApplication.instance().fontDatabaseChanged.connect(self.refresh_installed_fonts)
        self.setup_shortcuts(); self.install_shortcut_help(); self.refresh_recent_projects(); self.refresh_effect_presets()
        self.autosave_timer=QTimer(self); self.autosave_timer.timeout.connect(self.autosave); self.autosave_timer.start(300000)
    def left_heading(self,title,reverse=False):
        w=QFrame(); w.setObjectName('leftHeading'); h=QHBoxLayout(w); h.setContentsMargins(8,7,6,7); h.setSpacing(5)
        label=QLabel(title); label.setObjectName('leftHeadingText'); h.addWidget(label)
        colors = list(reversed(RETRO)) if reverse else RETRO
        for c in colors:
            s=QLabel('/'); s.setFixedWidth(7); s.setAlignment(Qt.AlignCenter); s.setStyleSheet(f'color:{c};font-weight:900;font-size:14px;background:transparent;border:0;padding:0;'); h.addWidget(s)
        h.addStretch(); return w

    def right_heading(self,title,reverse=True):
        w=QFrame(); w.setObjectName('rightHeading'); h=QHBoxLayout(w); h.setContentsMargins(8,7,6,7); h.setSpacing(5)
        colors=list(reversed(RETRO)) if reverse else RETRO
        for c in colors:
            s=QLabel('/'); s.setFixedWidth(7); s.setAlignment(Qt.AlignCenter); s.setStyleSheet(f'color:{c};font-weight:900;font-size:14px;background:transparent;border:0;padding:0;'); h.addWidget(s)
        label=QLabel(title); label.setObjectName('rightHeadingText'); h.addWidget(label); h.addStretch(); return w

    def major_section(self, layout, title, right=False, opened=True, reverse=False):
        header=self.right_heading(title,reverse) if right else self.left_heading(title,reverse)
        header.setCursor(Qt.PointingHandCursor); body=QWidget(); body.setVisible(opened); box=QVBoxLayout(body); box.setContentsMargins(0,0,0,0); box.setSpacing(4)
        header.mousePressEvent=lambda e,b=body: (b.setVisible(not b.isVisible()), e.accept()) if e.button()==Qt.LeftButton else None
        layout.addWidget(header); layout.addWidget(body); return box,body

    def make_ui(self):
        root=QWidget(); root.setMinimumWidth(0); root.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding); self.setCentralWidget(root); rv=QVBoxLayout(root); rv.setContentsMargins(0,0,0,0); rv.setSpacing(0)
        head=QFrame(); head.setStyleSheet('background:#17120f;border-bottom:1px solid #624423'); hh=QHBoxLayout(head); hh.addWidget(QLabel('GO!LOGO')); hh.addWidget(QLabel("<span style='color:#287f9c'>/</span><span style='color:#d94b3d'>/</span><span style='color:#e37727'>/</span><span style='color:#e7b63a'>/</span>")); hh.addWidget(QLabel('PROTOTYPE 0004 / STARTUP SIZING')); hh.addStretch(); self.header_motto=QLabel('DISCOVERY BEFORE CONFIGURATION'); self.header_motto.setMinimumWidth(0); self.header_motto.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred); hh.addWidget(self.header_motto); rv.addWidget(head)
        self.spl=QSplitter(Qt.Horizontal); self.spl.setMinimumWidth(0); spl=self.spl; spl.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding); rv.addWidget(spl,1); left=QFrame(); self.left_panel=left; left.setStyleSheet('background:#1b1612;border-right:1px solid #554024'); lv=QVBoxLayout(left);
        collapse=QPushButton('◀  COLLAPSE'); collapse.setObjectName('leftCollapse'); collapse.clicked.connect(lambda: self.set_left_mode('collapsed')); lv.addWidget(collapse);
        create_layout,self.create_section=self.major_section(lv,'CREATE',opened=False)

        text_btn = QPushButton('T  TEXT')
        text_btn.clicked.connect(self.activate_text_tool)
        create_layout.addWidget(text_btn)
        image_btn=QPushButton('IMG  IMPORT IMAGE'); image_btn.clicked.connect(self.import_image); create_layout.addWidget(image_btn)
        psd_btn=QPushButton('PSD  IMPORT LAYERS'); psd_btn.clicked.connect(self.import_psd); create_layout.addWidget(psd_btn)

        glyph_btn = QPushButton('◉  GLYPH LAB')
        glyph_btn.clicked.connect(self.open_glyph_lab)
        create_layout.addWidget(glyph_btn)

        font_btn = QPushButton('Aa  FONT EXPLORER')
        font_btn.clicked.connect(self.open_font_explorer)
        create_layout.addWidget(font_btn)

        objects_layout,self.objects_section=self.major_section(lv,'OBJECTS',opened=False,reverse=True)
        self.object_label = QLabel('T   Go!LoGo'); self.object_label.setVisible(False)
        objects_layout.addWidget(self.object_label)
        self.object_stack_host=QWidget(); self.object_stack_layout=QVBoxLayout(self.object_stack_host); self.object_stack_layout.setContentsMargins(0,0,0,0); self.object_stack_layout.setSpacing(3); objects_layout.addWidget(self.object_stack_host)
        object_actions=QHBoxLayout(); object_actions.setSpacing(5)
        new_object_btn=QPushButton('NEW'); new_object_btn.clicked.connect(self.new_object); object_actions.addWidget(new_object_btn)
        copy_object_btn=QPushButton('COPY'); copy_object_btn.clicked.connect(self.copy_object); object_actions.addWidget(copy_object_btn)
        self.delete_object_btn=QPushButton('DELETE'); self.delete_object_btn.clicked.connect(self.delete_object); object_actions.addWidget(self.delete_object_btn)
        objects_layout.addLayout(object_actions)
        rename_object_btn=QPushButton('RENAME'); rename_object_btn.clicked.connect(self.rename_object); objects_layout.addWidget(rename_object_btn)
        order_actions=QHBoxLayout(); order_actions.setSpacing(5)
        self.object_up_btn=QPushButton('↑  FRONT'); self.object_up_btn.clicked.connect(lambda:self.move_active_object(1)); order_actions.addWidget(self.object_up_btn)
        self.object_down_btn=QPushButton('↓  BACK'); self.object_down_btn.clicked.connect(lambda:self.move_active_object(-1)); order_actions.addWidget(self.object_down_btn)
        objects_layout.addLayout(order_actions)
        self.left_layout = lv
        self.left_control_heading = self.left_heading('CONTROL')
        self.left_control_heading.setCursor(Qt.PointingHandCursor)
        lv.addWidget(self.left_control_heading)
        self.left_control_host = QWidget()
        self.left_control_layout = QVBoxLayout(self.left_control_host)
        self.left_control_layout.setContentsMargins(0, 0, 0, 0)
        self.left_control_layout.setSpacing(0)
        lv.addWidget(self.left_control_host)
        self.left_control_host.setVisible(False)
        self.left_control_heading.mousePressEvent=lambda e: (self.left_control_host.setVisible(not self.left_control_host.isVisible()), e.accept()) if e.button()==Qt.LeftButton else None
        self.factory_reset_host=QWidget(); self.factory_reset_layout=QVBoxLayout(self.factory_reset_host); self.factory_reset_layout.setContentsMargins(0,4,0,4); lv.addWidget(self.factory_reset_host)
        project_layout,self.project_section=self.major_section(lv,'PROJECT',opened=False)
        openbtn=QPushButton('OPEN'); openbtn.clicked.connect(self.open_project); project_layout.addWidget(openbtn)
        self.recent_projects=QComboBox(); self.recent_projects.addItem('RECENT PROJECTS'); self.recent_projects.activated.connect(self.open_recent_project); project_layout.addWidget(self.recent_projects)
        saverow=QHBoxLayout(); saverow.setSpacing(5)
        save=QPushButton('SAVE'); save.clicked.connect(self.save_project); saverow.addWidget(save)
        saveas=QPushButton('SAVE AS'); saveas.clicked.connect(self.save_project_as); saverow.addWidget(saveas)
        project_layout.addLayout(saverow)
        output_layout,self.output_section=self.major_section(lv,'OUTPUT',opened=False)
        self.trim_check=QCheckBox('TRIM EDGES'); self.trim_check.setChecked(True); output_layout.addWidget(self.trim_check)
        outrow=QHBoxLayout(); outrow.addWidget(QLabel('SCALE')); self.export_scale=QSpinBox(); self.export_scale.setRange(1,8); self.export_scale.setValue(2); self.export_scale.setSuffix('x'); outrow.addWidget(self.export_scale); output_layout.addLayout(outrow)
        preview=QPushButton('PREVIEW / CROP'); preview.clicked.connect(self.preview_export); output_layout.addWidget(preview)
        png=QPushButton('EXPORT PNG'); png.clicked.connect(self.export_png); output_layout.addWidget(png)
        jpeg=QPushButton('EXPORT JPEG'); jpeg.clicked.connect(self.export_jpeg); output_layout.addWidget(jpeg)
        svg=QPushButton('EXPORT SVG'); svg.clicked.connect(self.export_svg); output_layout.addWidget(svg)
        psd=QPushButton('EXPORT PHOTOSHOP PSD'); psd.clicked.connect(self.export_psd); output_layout.addWidget(psd)
        nav_layout,self.navigator_section=self.major_section(lv,'NAVIGATOR',opened=False)
        lv.addStretch(); self.left_mode = 'open'
        self.left_restore=QPushButton('>'); self.left_restore.setObjectName('panelRestore'); self.left_restore.setFixedWidth(24); self.left_restore.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Expanding); self.left_restore.setToolTip('Restore left panel'); self.left_restore.clicked.connect(lambda:self.set_left_mode('open')); self.left_restore.setVisible(False); spl.addWidget(self.left_restore)
        self.left_scroll = QScrollArea(); self.left_scroll.setWidgetResizable(True); self.left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.left_scroll.setWidget(left); self.left_scroll.setMinimumWidth(220); self.left_scroll.setMaximumWidth(420); self.left_scroll.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding); spl.addWidget(self.left_scroll)
        self.scene=QGraphicsScene(); self.item=LogoItem(self.m); self.scene.addItem(self.item); self.extrude_item=ExtrudeItem(self.item,self.m); self.edge_overlay=EdgeOverlayItem(self.item,self.m); self.objects=[]; first=LogoObject(self.m.text or 'TEXT',self.m,self.item,self.extrude_item,self.edge_overlay,True); self.objects.append(first); self.active_object=first; self.active_object_index=0; self.view=GoView(self.scene,self.item,self.m,self.extrude_item); self.view.selection_handler=self.canvas_select_item; self.selected_objects=[first]; self.view.selected_items=[self.item]; self.view.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing); self.view.setViewportUpdateMode(QGraphicsView.BoundingRectViewportUpdate); self.view.setSceneRect(-500,-350,1000,700)
        gridpen=QPen(QColor('#24221d')); gridpen.setWidth(1)
        major=QPen(QColor('#353127')); major.setWidth(1)
        self.grid_items=[]
        for x in range(-500,501,25): self.grid_items.append(self.scene.addLine(x,-350,x,350,major if x%100==0 else gridpen))
        for y in range(-350,351,25): self.grid_items.append(self.scene.addLine(-500,y,500,y,major if y%100==0 else gridpen))
        self.item.setZValue(10); spl.addWidget(self.view)
        self.view.setBackgroundBrush(QColor('#0d0e0d'))
        self.minimap=CanvasMinimap(self.view,lambda:self.objects); nav_layout.addWidget(self.minimap)
        sc=QScrollArea(); self.right_scroll=sc; sc.setMinimumWidth(260); sc.setMaximumWidth(460); sc.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding); sc.setStyleSheet('QScrollArea{background:#1b1612;border-left:1px solid #554024}'); sc.setWidgetResizable(True); ins=QWidget(); self.iv=QVBoxLayout(ins); sc.setWidget(ins); spl.addWidget(sc)
        self.right_restore=QPushButton('<'); self.right_restore.setObjectName('panelRestore'); self.right_restore.setFixedWidth(24); self.right_restore.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Expanding); self.right_restore.setToolTip('Restore right panel'); self.right_restore.clicked.connect(lambda:self.set_right_mode('open')); self.right_restore.setVisible(False); spl.addWidget(self.right_restore)
        self.right_mode='open'; spl.setSizes([0,325,795,330,0])
        spl.setStretchFactor(0,0); spl.setStretchFactor(1,0); spl.setStretchFactor(2,1); spl.setStretchFactor(3,0); spl.setStretchFactor(4,0); self.build_inspector(); self.refresh_object_stack();
        foot=QFrame(); foot.setStyleSheet('background:#17120f;border-top:1px solid #624423'); fh=QHBoxLayout(foot); fh.addWidget(QLabel("<span style='color:#287f9c'>/</span><span style='color:#d94b3d'>/</span><span style='color:#e37727'>/</span><span style='color:#e7b63a'>/</span>")); fh.addWidget(QLabel('GO!LOGO')); self.footer_help=ShortcutLabel('DOUBLE-CLICK FOR ALL SHORTCUTS'); self.footer_help.setCursor(Qt.PointingHandCursor); self.footer_help.setMinimumWidth(0); self.footer_help.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred); self.footer_help.doubleClicked.connect(self.toggle_shortcut_help); fh.addWidget(self.footer_help,1); self.shortcuts_button=QPushButton('SHORTCUTS'); self.shortcuts_button.clicked.connect(self.toggle_shortcut_help); fh.addWidget(self.shortcuts_button); rv.addWidget(foot)
        self.setStyleSheet('''
        QWidget{background:#211b16;color:#ead8b7;font-family:Segoe UI;font-size:10pt}
        QMainWindow{background:#15110e} QPushButton#masterResetButton{background:#2b1510;color:#ffb24a;border:2px solid #9a4f24;padding:8px;font-weight:900;} QPushButton#masterResetButton:hover{background:#4a2015;color:#ffd56a;border-color:#e37727;} QToolButton#moduleButton{} QToolButton#minorSectionButton{background:#211b16;color:#c98c38;border:0;border-bottom:1px solid #4d3924;padding:5px;text-align:left;font-size:9pt;} QToolButton#minorSectionButton:hover{color:#ffd56a;background:#2b2119;} QPushButton#typeStyleButton:checked{background:#E7B63A;color:#17120f;border:1px solid #FFD56A;font-weight:900;} QPushButton#typeStyleButton:hover{border-color:#e49a27;} QFrame#moduleHeader{background:transparent;border:0;} QToolButton#moduleButton{background:#18130f;color:#E7B63A;border:1px solid #60482e;border-bottom-color:#8a622d;padding:6px 12px;font-weight:900;} QToolButton#moduleButton:hover{background:#2b2119;color:#FFD56A;border-color:#e49a27;} QLabel#moduleMotif{background:transparent;border:0;color:#d94b3d;font-family:Consolas;font-weight:900;font-size:11pt;padding:0;} QFrame#leftRail{background:#17120f;border-right:1px solid #60482e;} QPushButton#railButton{background:#211b16;color:#E7B63A;border:1px solid #60482e;font-size:15px;font-weight:900;padding:0;} QPushButton#railButton:hover{background:#3a291c;border-color:#70d7d1;color:#70d7d1;}
        QFrame{background:#211b16} QFrame#rightHeading{background:#17120f;border-top:1px solid #6a4825;border-bottom:1px solid #44311f;border-right:3px solid #d98324;} QLabel#rightHeadingText{color:#f2b34e;font-size:12pt;font-weight:800;letter-spacing:1px;padding:0;} QFrame#leftHeading{background:#17120f;border-top:1px solid #6a4825;border-bottom:1px solid #44311f;border-left:3px solid #d98324;} QLabel#leftHeadingText{color:#f2b34e;font-size:12pt;font-weight:800;letter-spacing:1px;padding:0;}
        QLabel{padding:3px;color:#dec9a4} QCheckBox{padding:3px 4px 3px 6px;spacing:7px;} QCheckBox::indicator{width:16px;height:16px;}
        QWidget#objectRow{background:#211b16;border:1px solid #44311f;} QWidget#objectRowSelected{background:#183033;border:1px solid #287f9c;} QWidget#objectRowActive{background:#332719;border:2px solid #E7B63A;} QLabel#primaryActive{color:#62d78a;font-weight:900;} QLabel#primarySelected{color:#70d7d1;font-weight:900;} QLabel#primaryIdle{color:#665b4c;} QPushButton#objectSelect,QPushButton#objectSelectActive{border:0;text-align:left;padding:5px;} QPushButton#objectSelectActive{color:#FFD56A;font-weight:900;} QPushButton#visibilityButton{padding:3px;color:#70d7d1;} QPushButton,QLineEdit,QComboBox{background:#2b2119;border:1px solid #60482e;padding:7px;color:#f0dec0}
        QPushButton#leftCollapse,QPushButton#rightCollapse{background:#17120f;color:#e9a23b;border:1px solid #60482e;font-size:8pt;padding:4px;} QPushButton#panelRestore{background:#17120f;color:#E7B63A;border:1px solid #60482e;font-size:12pt;font-weight:900;padding:0;} QPushButton:hover{background:#3a291c;border:1px solid #e49a27;color:#ffd88a}
        QPushButton:pressed{background:#4b301b;border-color:#f3b33e}
        QLineEdit:focus,QComboBox:focus{border:1px solid #d98324;background:#261d17}
        QToolButton{background:#18130f;color:#e7ad48;border:1px solid #493722;border-left:4px solid #d98324;padding:6px;text-align:left;font-weight:bold}
        QToolButton:hover{color:#ffd88a;border-color:#76552f}
        QScrollArea{border:0;background:#18130f}
        QGraphicsView{border:1px solid #433522;background:#0d0e0d}
        QScrollBar:vertical{background:#18130f;width:12px;margin:0}
        QScrollBar::handle:vertical{background:#745126;min-height:28px;border:1px solid #a06c2c}
        QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
        QScrollBar:horizontal{background:#18130f;height:10px}
        QScrollBar::handle:horizontal{background:#564126;border:1px solid #87602b}
        QSlider::groove:horizontal{height:5px;background:#473522;border:1px solid #5a4328}
        QSlider::handle:horizontal{width:14px;background:#e99b23;border:1px solid #ffc45c;margin:-6px 0}
        QComboBox::drop-down{border-left:1px solid #60482e;width:22px}
        ''' )
    def retro_marker(self):
        w=QWidget(); h=QHBoxLayout(w); h.setContentsMargins(0,0,0,0); h.setSpacing(0)
        for c in RETRO:
            l=QLabel('/'); l.setStyleSheet(f'color:{c};font-weight:900;padding:0px;'); h.addWidget(l)
        h.addStretch(); return w

    def refresh_object_stack(self):
        if not hasattr(self,'object_stack_layout'):return
        while self.object_stack_layout.count():
            it=self.object_stack_layout.takeAt(0); w=it.widget()
            if w:w.deleteLater()
        selected=getattr(self,'selected_objects',[self.active_object]); self.object_row_buttons={}
        for obj in reversed(self.objects):
            active=obj is self.active_object; secondary=obj in selected and not active
            row=QWidget(); row.setObjectName('objectRowActive' if active else 'objectRowSelected' if secondary else 'objectRow'); h=QHBoxLayout(row); h.setContentsMargins(4,2,4,2); h.setSpacing(4)
            primary=QLabel('●' if active else '○' if secondary else '·'); primary.setObjectName('primaryActive' if active else 'primarySelected' if secondary else 'primaryIdle'); primary.setFixedWidth(26); primary.setAlignment(Qt.AlignCenter); h.addWidget(primary)
            eye=QPushButton('◉' if obj.visible else '◎'); eye.setObjectName('visibilityButton'); eye.setFixedWidth(28); eye.clicked.connect(lambda checked=False,o=obj:self.toggle_object_visibility(o)); h.addWidget(eye)
            select=QPushButton((('IMG  ' if getattr(obj.model,'object_type','text')=='image' else 'T  ')+obj.name)[:28]); select.setObjectName('objectSelectActive' if active else 'objectSelect'); select.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed); select.setMinimumWidth(0); select.clicked.connect(lambda checked=False,o=obj:self.select_object(o,bool(QApplication.keyboardModifiers() & Qt.ControlModifier))); h.addWidget(select,1); self.object_row_buttons[id(obj)]=select
            self.object_stack_layout.addWidget(row)
        if hasattr(self,'delete_object_btn'):self.delete_object_btn.setEnabled(len(self.objects)>1)
        if hasattr(self,'object_up_btn') and self.active_object in self.objects:
            i=self.objects.index(self.active_object); self.object_up_btn.setEnabled(i<len(self.objects)-1); self.object_down_btn.setEnabled(i>0)
    def _apply_selection_visuals(self):
        selected=getattr(self,'selected_objects',[])
        for obj in self.objects: obj.item.setSelected(obj in selected and obj.visible)
        self.view.selected_items=[obj.item for obj in selected if obj.visible]; self.scene.update(); self.refresh_object_stack()
    def canvas_select_item(self,item,ctrl=False):
        obj=next((o for o in self.objects if o.item is item),None)
        if obj:self.select_object(obj,ctrl)
    def select_object(self,obj,ctrl=False):
        selected=list(getattr(self,'selected_objects',[]))
        if not ctrl:
            self.selected_objects=[obj]; self.set_active_object(obj,False)
        elif obj in selected:
            if len(selected)>1:
                selected.remove(obj); self.selected_objects=selected
                if obj is self.active_object:self.set_active_object(next(o for o in reversed(self.objects) if o in selected),False)
        else:
            selected.append(obj); self.selected_objects=selected
        self._apply_selection_visuals()
    def _sync_object_z_order(self):
        for i,obj in enumerate(self.objects): obj.item.setZValue(10+i*10)
        self.scene.update()
    def move_active_object(self,direction):
        if self.active_object not in self.objects:return
        i=self.objects.index(self.active_object); j=i+direction
        if j<0 or j>=len(self.objects):return
        self._capture_history()
        self.objects[i],self.objects[j]=self.objects[j],self.objects[i]; self.active_object_index=self.objects.index(self.active_object); self._sync_object_z_order(); self.refresh_object_stack(); self._capture_history(force=True)
    def toggle_object_visibility(self,obj):
        self._capture_history()
        obj.setVisible(not obj.visible)
        if not obj.visible and obj is self.active_object: obj.item.setSelected(False)
        elif obj is self.active_object: obj.item.setSelected(True)
        self._apply_selection_visuals(); self.scene.update(); self._capture_history(force=True)
    def delete_object(self):
        if len(self.objects)<=1:return
        self._capture_history()
        obj=self.active_object; idx=self.objects.index(obj); self.objects.remove(obj); self.selected_objects=[o for o in getattr(self,'selected_objects',[]) if o is not obj]; self.scene.removeItem(obj.item)
        replacement=self.objects[min(idx,len(self.objects)-1)]; self.selected_objects=[replacement]; self._sync_object_z_order(); self.set_active_object(replacement); self._apply_selection_visuals(); self.refresh_object_stack(); self._capture_history(force=True); self.statusBar().showMessage('OBJECT  /  DELETED',2000)
    def rename_object(self):
        name,ok=QInputDialog.getText(self,'Rename object','Object name:',text=self.active_object.name)
        if not ok:return
        name=name.strip()
        if not name:
            QMessageBox.warning(self,'RENAME OBJECT','Enter a non-empty object name.'); return
        self._capture_history(); self.active_object.name=name; self.refresh_object_stack(); self._capture_history(force=True)

    def setup_shortcuts(self):
        self._shortcuts=[]
        for key,_,method in SHORTCUT_KEYS:
            shortcut=QShortcut(QKeySequence(key),self); shortcut.activated.connect(getattr(self,method)); self._shortcuts.append(shortcut)

    def install_shortcut_help(self):
        self.shortcut_panel=QScrollArea(); self.shortcut_panel.setWidgetResizable(True); self.shortcut_panel.setMaximumHeight(220)
        body=QWidget(); grid=QGridLayout(body)
        entries=[(key,description) for key,description,_ in SHORTCUT_KEYS]+MOUSE_SHORTCUTS
        columns=2; rows=(len(entries)+columns-1)//columns
        for i,(key,description) in enumerate(entries):
            label=QLabel(f'{key}  —  {description}'); label.setWordWrap(True); grid.addWidget(label,i%rows,i//rows)
        self.shortcut_panel.setWidget(body); self.shortcut_panel.hide()
        layout=self.centralWidget().layout(); layout.insertWidget(layout.count()-1,self.shortcut_panel)

    def toggle_shortcut_help(self):
        self.shortcut_panel.setVisible(not self.shortcut_panel.isVisible())

    def copy_to_clipboard(self):
        selected=[obj for obj in self.objects if obj in self.selected_objects]
        data=pack_project_assets({'format':'Go!LoGo Objects','objects':[obj.snapshot() for obj in selected],'active_object':selected.index(self.active_object)})
        mime=QMimeData(); mime.setData(OBJECT_MIME,QByteArray(json.dumps(data).encode('utf-8')))
        QApplication.clipboard().setMimeData(mime)
        self.statusBar().showMessage(f'OBJECTS COPIED  /  {len(selected)}',2000)

    def paste_from_clipboard(self):
        mime=QApplication.clipboard().mimeData()
        if not mime.hasFormat(OBJECT_MIME):
            self.statusBar().showMessage('CLIPBOARD DOES NOT CONTAIN A GO!LOGO OBJECT',3000); return
        try:
            data=json.loads(bytes(mime.data(OBJECT_MIME)).decode('utf-8'))
            if not isinstance(data,dict): raise ValueError('Clipboard data is invalid.')
            if data.get('format')=='Go!LoGo Objects':
                data=unpack_project_assets(data); states=self._validate_project_states(data['objects'])
                active_index=int(data.get('active_object',0))
                if not 0<=active_index<len(states): raise ValueError('Clipboard selection is invalid.')
            else:
                states=self._validate_project_states([data]); active_index=0
            self._capture_history()
            pasted=[]
            for state in states:
                model=Model()
                for key,value in state['model'].items(): setattr(model,key,value)
                geo=state['object']; obj=self._create_scene_object(model,state['name']+' COPY',QPointF(geo['x']+18,geo['y']+18))
                obj.item.setRotation(geo['rotation']); obj.item.setScale(geo['scale']); obj.item.setTransform(QTransform(*geo['transform']))
                obj.setVisible(state['visible']); pasted.append(obj)
            self.selected_objects=pasted; self.set_active_object(pasted[active_index]); self._apply_selection_visuals(); self._capture_history(force=True)
            self.statusBar().showMessage(f'OBJECTS PASTED  /  {len(pasted)}',2000)
        except (ValueError,TypeError,KeyError,UnicodeError) as exc:
            QMessageBox.warning(self,'PASTE FAILED',str(exc))
    def sync_inspector_from_active(self):
        m=self.m
        def set_value(name,value):
            w=getattr(self,name,None)
            if w is None:return
            w.blockSignals(True)
            if isinstance(w,QComboBox): w.setCurrentText(str(value))
            elif isinstance(w,QCheckBox): w.setChecked(bool(value))
            else: w.setValue(int(value))
            w.blockSignals(False)
        for attr,widget in [('tracking','tracking_spin'),('hstretch','width_spin'),('baseline','baseline_spin')]: set_value(widget,getattr(m,attr,0 if attr!='hstretch' else 100))
        for attr,btn in getattr(self,'type_style_buttons',{}).items(): btn.blockSignals(True); btn.setChecked(bool(getattr(m,attr,False))); btn.blockSignals(False)
        set_value('face_surface_combo',getattr(m,'face_surface','SOLID')); set_value('bevel_style_combo',getattr(m,'bevel_style','OUTER')); set_value('gloss_profile_combo',getattr(m,'gloss_profile','SOFT'))
        set_value('surface_combo',getattr(m,'extrude_surface','SOLID')); set_value('gradient_dir_combo',getattr(m,'extrude_gradient_dir','ALONG DEPTH')); set_value('texture_combo',getattr(m,'extrude_texture','NONE')); set_value('texture_dir_combo',getattr(m,'extrude_texture_dir','HORIZONTAL')); set_value('rear_outline_check',getattr(m,'extrude_rear_outline',False))
        if hasattr(self,'case_combo'): self.case_combo.blockSignals(True); self.case_combo.setCurrentText('As Typed'); self.case_combo.blockSignals(False)
        # Named FUN slider boxes whose values matter most when hopping among layers.
        for slider,label,attr in getattr(self,'model_bound_sliders',[]):
            value=int(getattr(m,attr,slider.minimum())); value=max(slider.minimum(),min(slider.maximum(),value))
            slider.blockSignals(True); slider.setValue(value); slider.blockSignals(False)
            if label is not None: label.setText(str(value))
    def set_active_object(self,obj,refresh_stack=True):
        if obj not in self.objects:return
        if hasattr(self,'active_object') and self.active_object is not obj:self.active_object.item.setSelected(False)
        self.active_object=obj; self.active_object_index=self.objects.index(obj)
        # Temporary aliases preserve the existing inspector/render paths during the migration.
        self.m=obj.model; self.item=obj.item; self.extrude_item=obj.extrude_item; self.edge_overlay=obj.edge_overlay
        self.view.logo=self.item; self.view.model=self.m; self.view.extrude_item=self.extrude_item
        self.view.selected_items=[o.item for o in getattr(self,'selected_objects',[obj]) if o.visible]
        if hasattr(self,'object_scale_slider'):
            pct=max(10,min(400,round(self.item.scale()*100))); self.object_scale_slider.blockSignals(True); self.object_scale_slider.setValue(pct); self.object_scale_slider.blockSignals(False); self.object_scale_value.setText(f'{pct}%')
        if hasattr(self,'edge_seed_spin'):
            self.edge_seed_spin.blockSignals(True); self.edge_seed_spin.setValue(int(getattr(self.m,'edge_seed',7))); self.edge_seed_spin.blockSignals(False)
        is_image=getattr(self.m,'object_type','text')=='image'
        if hasattr(self,'type_section'): self.type_section.setEnabled(not is_image)
        if hasattr(self,'fun_section'): self.fun_section.setEnabled(not is_image)
        for widget in getattr(self,'text_only_decks',[]): widget.setEnabled(not is_image)
        if hasattr(self,'object_label'): self.object_label.setText(('IMG   '+obj.name) if is_image else f'T   {self.m.text or "TEXT"}')
        if hasattr(self,'text_edit'):
            self.text_edit.blockSignals(True); self.text_edit.setText(obj.name if is_image else self.m.text); self.text_edit.blockSignals(False); self.text_edit.setEnabled(not is_image)
        if hasattr(self,'font_combo'):
            self.font_combo.blockSignals(True); self.font_combo.setCurrentText(self.m.family); self.font_combo.blockSignals(False); self.font_combo.setEnabled(not is_image)
        self.sync_inspector_from_active(); self.refresh()
        if refresh_stack:self.refresh_object_stack()
    def set_edge_seed(self,value):
        self.m.edge_seed=int(value)
        if self.edge_overlay:self.edge_overlay.setEffect('edge_seed',int(value))
        self.scene.update()
    def set_object_scale(self,value):
        value=max(10,min(400,int(value))); self.item.setScale(value/100.0)
        if hasattr(self,'object_scale_value'): self.object_scale_value.setText(f'{value}%')
        self.scene.update()
    def _model_from_template(self,source=None):
        m=Model(); template=source.__dict__ if source is not None else self.m.__dict__
        for key,value in template.items(): setattr(m,key,value)
        if source is None:
            # NEW starts clean while keeping the established complete model vocabulary.
            preserved_canvas=getattr(m,'canvas_tone',0); m=Model()
            defaults=self.default_model_state.copy()
            for key,value in defaults.items(): setattr(m,key,value)
            # Reset through the same known defaults used by the first object.
            for key,value in {'text':'TEXT','bold':False,'italic':False,'underline':False,'strike':False,'tracking':0,'hstretch':100,'baseline':0,'outline':0,'shadow':0,'glow':0,'echo':0,'bevel':0,'gloss':0,'drips':0,'ice':0,'snow':0,'extrude_depth':0,'canvas_tone':preserved_canvas}.items(): setattr(m,key,value)
            m.typed_text_original='TEXT'
        m.exporting=False
        return m
    def _create_scene_object(self,model,name,pos=None,update_stack=True):
        is_image=getattr(model,'object_type','text')=='image'
        item=ImageItem(model) if is_image else LogoItem(model); self.scene.addItem(item); extrude=None if is_image else ExtrudeItem(item,model); edge=None if is_image else EdgeOverlayItem(item,model)
        item.setZValue(10+len(self.objects)*10)
        if pos is not None:item.setPos(pos)
        obj=LogoObject(name,model,item,extrude,edge,True); self.objects.append(obj)
        if update_stack:self._sync_object_z_order(); self.refresh_object_stack()
        return obj
    def import_image(self):
        path,_=QFileDialog.getOpenFileName(self,'Import Image Layer','','Images (*.png *.webp *.jpg *.jpeg *.bmp)')
        if not path:return
        try:
            raw=Path(path).read_bytes(); pix=QPixmap(); pix.loadFromData(raw)
            if pix.isNull():raise ValueError('The selected file could not be decoded as an image.')
            model=Model(); model.object_type='image'; model.image_data=self._intern_image(base64.b64encode(raw).decode('ascii')); model.image_name=Path(path).name; model.text=''; model.exporting=False
            obj=self._create_scene_object(model,Path(path).name,QPointF(18*len(self.objects),18*len(self.objects))); self.selected_objects=[obj]; self.set_active_object(obj); self._apply_selection_visuals(); self._capture_history(force=True); self.statusBar().showMessage(f'IMAGE LAYER  /  {Path(path).name}',3000)
        except Exception as exc: QMessageBox.critical(self,'IMPORT FAILED',str(exc))
    def import_psd(self):
        if self._psd_import_pending:
            self.statusBar().showMessage('A PSD import is already in progress.',3000); return
        path,_=QFileDialog.getOpenFileName(self,'Import Photoshop Layers','','Photoshop files (*.psd *.psb)')
        if not path:return
        self._psd_import_pending=True
        self._psd_import_project_generation=self._project_generation
        self._psd_import_progress=QProgressDialog('Reading PSD layers...','Cancel',0,0,self)
        self._psd_import_progress.setWindowTitle('IMPORT PSD'); self._psd_import_progress.setWindowModality(Qt.NonModal)
        self._psd_import_progress.setMinimumDuration(0); self._psd_import_progress.setAutoClose(False)
        self._psd_import_worker=PSDImportWorker(path,self)
        self._psd_import_progress.canceled.connect(self._psd_import_worker.cancel)
        self._psd_import_worker.result.connect(self._psd_import_result)
        self._psd_import_worker.finished.connect(self._psd_import_finished)
        self._psd_import_progress.show(); self._psd_import_worker.start()

    def _psd_import_result(self,status,message,layers,size,warnings):
        if status=='cancelled':
            self.statusBar().showMessage('PSD IMPORT CANCELLED',5000); return
        if status=='error':
            QMessageBox.critical(self,'PSD IMPORT FAILED',message); return
        if self._psd_import_worker.cancel_event.is_set():
            self.statusBar().showMessage('PSD IMPORT CANCELLED',5000); return
        if self._psd_import_project_generation!=self._project_generation:
            QMessageBox.warning(self,'PSD IMPORT CANCELLED','The project changed while the PSD was loading. Import it again into the current project.'); return
        try:
            for _,_,raw,_,_,_,_ in layers:
                if decode_project_pixmap(raw).isNull():raise ValueError('A PSD layer could not be decoded.')
            self._capture_history()
            old_active=self.active_object; old_selection=list(self.selected_objects); added=[]
            center=self.view.sceneRect().center()
            try:
                for name,visible,raw,left,top,width,height in layers:
                    model=Model(); model.object_type='image'; model.image_data=self._intern_image(raw); model.image_name=name; model.text=''; model.exporting=False
                    pos=QPointF(center.x()-size[0]/2+left+width/2,center.y()-size[1]/2+top+height/2)
                    obj=self._create_scene_object(model,name,pos,update_stack=False); added.append(obj); obj.setVisible(visible)
                selected=next((obj for obj in reversed(added) if obj.visible),added[-1])
                self._sync_object_z_order(); self.selected_objects=[selected]; self.set_active_object(selected,False); self._apply_selection_visuals()
                self._capture_history(force=True)
            except Exception:
                for obj in added:
                    self.objects.remove(obj); self.scene.removeItem(obj.item)
                self.selected_objects=old_selection; self._sync_object_z_order(); self.set_active_object(old_active,False); self._apply_selection_visuals()
                raise
            self.statusBar().showMessage(f'PSD IMPORTED  /  {len(added)} LAYERS',5000)
            if warnings:QMessageBox.warning(self,'PSD IMPORT LIMITATIONS','\n'.join(warnings))
        except Exception as exc:
            QMessageBox.critical(self,'PSD IMPORT FAILED',str(exc))

    def _psd_import_finished(self):
        worker=self._psd_import_worker; self._psd_import_worker=None; self._psd_import_pending=False
        self._psd_import_progress.close()
        if worker:worker.deleteLater()
    def new_object(self):
        self._capture_history()
        model=self._model_from_template(None); obj=self._create_scene_object(model,'TEXT',QPointF(18*len(self.objects),18*len(self.objects)))
        self.selected_objects=[obj]; self.set_active_object(obj); self._apply_selection_visuals(); self._capture_history(force=True); self.statusBar().showMessage('OBJECT  /  NEW',2000)
    def copy_object(self):
        self._capture_history()
        source=self.active_object; model=self._model_from_template(source.model); pos=source.item.pos()+QPointF(18,18); obj=self._create_scene_object(model,(source.name or 'TEXT')+' COPY',pos)
        obj.item.setRotation(source.item.rotation()); obj.item.setScale(source.item.scale()); obj.item.setTransform(QTransform(source.item.transform()))
        self.selected_objects=[obj]; self.set_active_object(obj); self._apply_selection_visuals(); self._capture_history(force=True); self.statusBar().showMessage('OBJECT  /  COPY',2000)
    def activate_text_tool(self):
        if hasattr(self,'text_edit'):
            self.text_edit.setFocus(Qt.ShortcutFocusReason); self.text_edit.selectAll()
        self.object_label.setText(f'T   {self.m.text or "TEXT"}')
    def text_changed(self,value):
        # Notify Qt before text changes alter the dynamic bounding rectangle.
        self.item.prepareGeometryChange()
        if self.extrude_item:self.extrude_item.prepareGeometryChange()
        if self.edge_overlay:self.edge_overlay.prepareGeometryChange()
        if self.active_object.name==(self.m.text or 'TEXT'): self.active_object.name=value or 'TEXT'
        self.m.text=value; self.m.typed_text_original=value
        button=getattr(self,'object_row_buttons',{}).get(id(self.active_object))
        if button:button.setText(('T  '+self.active_object.name)[:28])
        self.object_label.setText(f'T   {value or "TEXT"}'); self.refresh()

    def update_font_combo(self,combo,families,selected):
        blocked=combo.blockSignals(True)
        try:
            combo.clear(); combo.addItems(families)
            if selected and combo.findText(selected)<0:combo.addItem(selected)
            combo.setCurrentText(selected)
        finally:combo.blockSignals(blocked)

    def refresh_installed_fonts(self):
        families=QFontDatabase.families()
        self.update_font_combo(self.font_combo,families,self.m.family)
        return families

    def add_font_file(self,parent):
        path,_=QFileDialog.getOpenFileName(parent,'Add Font File','','Font files (*.ttf *.otf *.ttc *.otc)')
        if not path:return False
        if QFontDatabase.addApplicationFont(path)<0:
            QMessageBox.critical(parent,'FONT LOAD FAILED',f'Could not load font file:\n{path}')
            return False
        self.refresh_installed_fonts()
        return True

    def open_font_explorer(self):
        self._capture_history(); original_family=self.m.family
        d=QDialog(self); d.setWindowTitle('Go!LoGo // FONT EXPLORER'); d.resize(900,700)
        v=QVBoxLayout(d); top=QHBoxLayout(); search=QLineEdit(); search.setPlaceholderText('SEARCH INSTALLED FONTS'); sample=QLineEdit(self.m.text or 'Go!LoGo'); sample.setPlaceholderText('PREVIEW TEXT'); top.addWidget(search,1); top.addWidget(sample,1); v.addLayout(top)
        letters=QHBoxLayout(); letters.setSpacing(2); letter_buttons=[]; active_letter={'value':'ALL'}
        for token in ['ALL']+list('ABCDEFGHIJKLMNOPQRSTUVWXYZ')+['#']:
            b=QPushButton(token); b.setCheckable(True); b.setFixedWidth(42 if token=='ALL' else 26); letters.addWidget(b); letter_buttons.append((token,b))
        v.addLayout(letters); v.addWidget(self.retro_marker())
        area=QScrollArea(); area.setWidgetResizable(True); host=QWidget(); rows=QVBoxLayout(host); rows.setSpacing(4); area.setWidget(host); v.addWidget(area,1)
        status=QLabel('CLICK A FONT TO APPLY  /  DOUBLE-CLICK TO APPLY + CLOSE'); status.setStyleSheet('color:#e9a23b;font-weight:bold'); v.addWidget(status)
        families=QFontDatabase.families(); widgets=[]
        def clear_rows():
            while rows.count():
                it=rows.takeAt(0); w=it.widget()
                if w: w.deleteLater()
            widgets.clear()
        def build():
            clear_rows(); q=search.text().lower().strip(); txt=sample.text() or 'Go!LoGo'; token=active_letter['value']
            candidates=[]
            for fam in families:
                first=fam[:1].upper()
                if token!='ALL' and ((token=='#' and first.isalpha()) or (token!='#' and first!=token)): continue
                if q and q not in fam.lower(): continue
                candidates.append(fam)
            shown=candidates[:250]
            for fam in shown:
                card=FontPreview(fam,txt); card.clicked.connect(lambda f:self.apply_font(f,status)); card.doubleClicked.connect(lambda f:self.apply_font_and_close(f,d)); rows.addWidget(card); widgets.append(card)
            rows.addStretch(); status.setText(f'{token}  /  {len(candidates)} MATCHES  /  SHOWING {len(shown)}')
        def choose_letter(token):
            active_letter['value']=token
            for name,button in letter_buttons:
                button.blockSignals(True); button.setChecked(name==token); button.blockSignals(False)
            build()
        def refresh_fonts():
            nonlocal families
            families=self.refresh_installed_fonts(); build()
        def add_font():
            if self.add_font_file(d):refresh_fonts()
        for token,button in letter_buttons: button.clicked.connect(lambda checked=False,t=token:choose_letter(t))
        buttons=QHBoxLayout()
        refresh=QPushButton('REFRESH FONTS'); refresh.clicked.connect(refresh_fonts); buttons.addWidget(refresh)
        add=QPushButton('ADD FONT FILE'); add.clicked.connect(add_font); buttons.addWidget(add); buttons.addStretch()
        cancel=QPushButton('CANCEL'); cancel.clicked.connect(d.reject); buttons.addWidget(cancel)
        accept=QPushButton('USE FONT'); accept.clicked.connect(d.accept); buttons.addWidget(accept); v.addLayout(buttons)
        choose_letter('ALL'); search.textChanged.connect(lambda _:build()); sample.textChanged.connect(lambda _:build())
        restoring=self._history_restoring; self._history_restoring=True
        try:
            result=d.exec()
            if result!=QDialog.Accepted:self.apply_font(original_family)
        finally:
            self._history_restoring=restoring
        if result==QDialog.Accepted:self._capture_history()

    def apply_font(self,fam,status=None):
        self._before_geometry_model_change()
        self.m.family=fam
        if hasattr(self,'font_combo'):
            self.font_combo.blockSignals(True); self.font_combo.setCurrentText(fam); self.font_combo.blockSignals(False)
        self.refresh()
        if status: status.setText(f'APPLIED  /  {fam}')

    def apply_font_and_close(self,fam,dialog):
        self.apply_font(fam); dialog.accept()

    def open_glyph_lab(self):
        d=QDialog(self); d.setWindowTitle('Go!LoGo // GLYPH LAB'); d.resize(820,650)
        v=QVBoxLayout(d); top=QHBoxLayout(); top.addWidget(QLabel('FONT'))
        fonts=QComboBox(); fonts.addItems(QFontDatabase.families()); fonts.setCurrentText(self.m.family); top.addWidget(fonts,1)
        def refresh_fonts():
            selected=fonts.currentText()
            self.update_font_combo(fonts,self.refresh_installed_fonts(),selected)
        def add_font():
            if self.add_font_file(d):refresh_fonts()
        refresh=QPushButton('REFRESH FONTS'); refresh.clicked.connect(refresh_fonts); top.addWidget(refresh)
        add=QPushButton('ADD FONT FILE'); add.clicked.connect(add_font); top.addWidget(add); v.addLayout(top)
        marker=self.retro_marker(); v.addWidget(marker); info=QLabel('DOUBLE-CLICK A GLYPH TO DEPLOY  /  discovery before configuration'); info.setStyleSheet('color:#e9a23b;font-weight:bold'); v.addWidget(info)
        area=QScrollArea(); area.setWidgetResizable(True); host=QWidget(); grid=QGridLayout(host); grid.setSpacing(4); area.setWidget(host); v.addWidget(area,1)
        status=QLabel(''); v.addWidget(status)
        buttons=[]
        def populate():
            self.m.family=fonts.currentText()
            while grid.count():
                it=grid.takeAt(0); w=it.widget()
                if w: w.deleteLater()
            buttons.clear(); chars=[chr(i) for i in range(33,256)]+[chr(i) for i in range(0x2190,0x2200)]+[chr(i) for i in range(0x2600,0x2700)]
            for i,ch in enumerate(chars):
                b=QPushButton(ch); b.setFixedSize(58,52); b.setFont(QFont(self.m.family,18)); b.setToolTip(f'U+{ord(ch):04X}'); b.clicked.connect(lambda _,c=ch:status.setText(f'SELECTED  {c}  /  U+{ord(c):04X}')); b.doubleClicked=None
                # QPushButton has no doubleClicked signal; install via mouseDoubleClickEvent per instance.
                b.mouseDoubleClickEvent=lambda e,c=ch:self.deploy_glyph(c,d)
                grid.addWidget(b,i//10,i%10); buttons.append(b)
        fonts.currentTextChanged.connect(populate); populate(); d.exec()

    def deploy_glyph(self,ch,dialog):
        self.m.text=ch; self.object_label.setText(f'◉   GLYPH  U+{ord(ch):04X}'); self.refresh(); dialog.accept()

    def deck(self,title,opened=False):
        glyphs={'MATERIAL':'■','OUTLINE':'/','SHADOW':'\\','GLOW':'◆','ECHO':'~','BEVEL':'◇','GLOSS':'●','HISTORY':'▷','TELEMETRY':':','INTERACTION':'⌁','LOCO':'+','DRIPS':'|','ICE':'*','SNOW':'*','DRIPS':'|','ICE':'*','FIRE':'^','ELECTRIFY':'~','SMOKE':'~','SNOW':'*','GLASS':'◇','BALLOON':'○','3D':'▰','3D / EXTRUDE':'▰'}
        header=ReactiveModuleHeader(title,glyphs.get(title,'•'),opened)
        body=QWidget(); body.setVisible(opened); header.toggled.connect(body.setVisible)
        destination=self.left_control_layout if title in ('HISTORY','TELEMETRY','INTERACTION') else (self._fun_layout if hasattr(self,'_fun_layout') and title in ('EFFECT PRESETS','DRIPS','ICE','SNOW','FIRE','ELECTRIFY','SMOKE','GLASS','BALLOON','3D / EXTRUDE','LOCO') else self.iv)
        destination.addWidget(header); destination.addWidget(body)
        if title not in ('HISTORY','TELEMETRY','INTERACTION'):
            if not hasattr(self,'text_only_decks'): self.text_only_decks=[]
            self.text_only_decks.extend([header,body])
        return QVBoxLayout(body)

    def _control_model_attr(self,callback):
        # Inspector callbacks carry their target model field as a string constant.
        constants=getattr(getattr(callback,'__code__',None),'co_consts',())
        valid=set(getattr(self,'default_model_state',{}))
        return next((v for v in constants if isinstance(v,str) and v in valid),None)
    def slider(self,parent,lo,hi,val,fn,attr=None):
        s=QSlider(Qt.Horizontal); s.setRange(lo,hi); s.setValue(val); s.valueChanged.connect(lambda value:(self._before_geometry_model_change(),fn(value))); parent.addWidget(s)
        attr=attr or self._control_model_attr(fn)
        if attr:
            if not hasattr(self,'model_bound_sliders'): self.model_bound_sliders=[]
            self.model_bound_sliders.append((s,None,attr))
        return s
    def colorbtn(self,p,label,attr):
        b=QPushButton(label); b.clicked.connect(lambda:self.pick_color(attr)); p.addWidget(b)
    def build_inspector(self):
        collapse=QPushButton('COLLAPSE  ▶'); collapse.setObjectName('rightCollapse'); collapse.clicked.connect(lambda:self.set_right_mode('collapsed')); self.iv.addWidget(collapse)
        object_layout,self.object_section=self.major_section(self.iv,'OBJECT',right=True,opened=False,reverse=True); self.text_edit=QLineEdit(self.m.text); self.text_edit.textChanged.connect(self.text_changed); object_layout.addWidget(self.text_edit)
        scale_row=QHBoxLayout(); scale_row.addWidget(QLabel('OBJECT SCALE')); self.object_scale_slider=QSlider(Qt.Horizontal); self.object_scale_slider.setRange(10,400); self.object_scale_slider.setValue(100); self.object_scale_slider.valueChanged.connect(self.set_object_scale); scale_row.addWidget(self.object_scale_slider,1); self.object_scale_value=QLabel('100%'); self.object_scale_value.setFixedWidth(46); scale_row.addWidget(self.object_scale_value); object_layout.addLayout(scale_row)
        type_layout,self.type_section=self.major_section(self.iv,'TYPE',right=True,opened=False,reverse=True); self.font_combo=QComboBox(); self.font_combo.addItems(QFontDatabase.families()); self.font_combo.setCurrentText(self.m.family); self.font_combo.currentTextChanged.connect(self.set_font_family); type_layout.addWidget(self.font_combo)
        font_actions=QHBoxLayout(); refresh_fonts=QPushButton('REFRESH FONTS'); refresh_fonts.clicked.connect(self.refresh_installed_fonts); font_actions.addWidget(refresh_fonts)
        add_font=QPushButton('ADD FONT FILE'); add_font.clicked.connect(lambda:self.add_font_file(self)); font_actions.addWidget(add_font); type_layout.addLayout(font_actions)
        style_row=QHBoxLayout(); self.type_style_buttons={}
        for label, attr in [('B','bold'),('I','italic'),('U','underline'),('S','strike')]:
            btn=QPushButton(label); btn.setCheckable(True); btn.setObjectName('typeStyleButton'); self.type_style_buttons[attr]=btn
            f=btn.font(); f.setBold(attr=='bold'); f.setItalic(attr=='italic'); f.setUnderline(attr=='underline'); f.setStrikeOut(attr=='strike'); btn.setFont(f)
            btn.toggled.connect(lambda on,a=attr:self.set_type_flag(a,on)); style_row.addWidget(btn)
        type_layout.addLayout(style_row)
        tracking_row=QHBoxLayout(); tracking_row.addWidget(QLabel('TRACKING')); self.tracking_spin=QSpinBox(); self.tracking_spin.setRange(-20,100); self.tracking_spin.valueChanged.connect(self.set_tracking); tracking_row.addWidget(self.tracking_spin); type_layout.addLayout(tracking_row)
        case_row=QHBoxLayout(); case_row.addWidget(QLabel('CASE')); self.case_combo=QComboBox(); self.case_combo.addItems(['As Typed','UPPERCASE','lowercase']); self.case_combo.currentTextChanged.connect(self.set_case); case_row.addWidget(self.case_combo); type_layout.addLayout(case_row)
        geom_row=QHBoxLayout(); geom_row.addWidget(QLabel('WIDTH')); self.width_spin=QSpinBox(); self.width_spin.setRange(40,200); self.width_spin.setValue(100); self.width_spin.setSuffix('%'); self.width_spin.valueChanged.connect(self.set_type_width); geom_row.addWidget(self.width_spin); type_layout.addLayout(geom_row)
        base_row=QHBoxLayout(); base_row.addWidget(QLabel('BASELINE')); self.baseline_spin=QSpinBox(); self.baseline_spin.setRange(-100,100); self.baseline_spin.valueChanged.connect(self.set_baseline); base_row.addWidget(self.baseline_spin); type_layout.addLayout(base_row)
        reset_type=QPushButton('RESET TYPE'); reset_type.clicked.connect(self.reset_type); type_layout.addWidget(reset_type)
        fun_layout,self.fun_section=self.major_section(self.iv,'FUN',right=True,opened=False,reverse=False); self._fun_layout=fun_layout
        presets=self.deck('EFFECT PRESETS',False); self.effect_preset_combo=QComboBox(); presets.addWidget(self.effect_preset_combo)
        preset_actions=QHBoxLayout()
        for label,callback in [('APPLY',self.apply_effect_preset),('SAVE',self.save_effect_preset),('DELETE',self.delete_effect_preset)]:
            button=QPushButton(label); button.clicked.connect(callback); preset_actions.addWidget(button)
        presets.addLayout(preset_actions)
        seed_row=QHBoxLayout(); seed_row.addWidget(QLabel('EDGE SEED')); self.edge_seed_spin=QSpinBox(); self.edge_seed_spin.setRange(0,9999); self.edge_seed_spin.setValue(self.m.edge_seed); self.edge_seed_spin.valueChanged.connect(self.set_edge_seed); seed_row.addWidget(self.edge_seed_spin); self._fun_layout.addLayout(seed_row)
        q=self.deck('DRIPS',False)
        self.drip_master=self.fun_slider('ENABLE / INTENSITY',0,60,0,lambda v:self.edge_overlay.setEffect('drips',v)); q.addWidget(self.drip_master)
        q.addWidget(self.fun_slider('AMOUNT',1,14,self.m.drip_amount,lambda v:self.edge_overlay.setEffect('drip_amount',v)))
        q.addWidget(self.fun_slider('LENGTH',4,80,self.m.drip_length,lambda v:self.edge_overlay.setEffect('drip_length',v)))
        q.addWidget(self.fun_slider('WIDTH',10,100,self.m.drip_width,lambda v:self.edge_overlay.setEffect('drip_width',v)))
        q.addWidget(self.fun_slider('VARIATION',0,100,self.m.drip_variation,lambda v:self.edge_overlay.setEffect('drip_variation',v)))
        q.addWidget(self.fun_slider('ROUND / SLIME',0,100,self.m.drip_roundness,lambda v:self.edge_overlay.setEffect('drip_roundness',v)))
        drip_color=QPushButton('PRIMARY COLOR'); drip_color.clicked.connect(lambda:self.pick_edge_color('drip',drip_color)); q.addWidget(drip_color)
        q=self.deck('ICE',False)
        q.addWidget(self.fun_slider('ENABLE / INTENSITY',0,60,0,lambda v:self.edge_overlay.setEffect('ice',v)))
        q.addWidget(self.fun_slider('AMOUNT',1,16,self.m.ice_amount,lambda v:self.edge_overlay.setEffect('ice_amount',v)))
        q.addWidget(self.fun_slider('LENGTH',4,80,self.m.ice_length,lambda v:self.edge_overlay.setEffect('ice_length',v)))
        q.addWidget(self.fun_slider('WIDTH',10,100,self.m.ice_width,lambda v:self.edge_overlay.setEffect('ice_width',v)))
        q.addWidget(self.fun_slider('CLUSTERING',0,100,self.m.ice_cluster,lambda v:self.edge_overlay.setEffect('ice_cluster',v)))
        ice_color=QPushButton('ICE COLOR'); ice_color.clicked.connect(lambda:self.pick_edge_color('ice',ice_color)); q.addWidget(ice_color)
        q=self.deck('SNOW',False)
        q.addWidget(self.fun_slider('ENABLE / INTENSITY',0,60,0,lambda v:self.edge_overlay.setEffect('snow',v)))
        q.addWidget(self.fun_slider('COVERAGE',5,100,self.m.snow_coverage,lambda v:self.edge_overlay.setEffect('snow_coverage',v)))
        q.addWidget(self.fun_slider('DEPTH',2,60,self.m.snow_depth,lambda v:self.edge_overlay.setEffect('snow_depth',v)))
        q.addWidget(self.fun_slider('LUMPINESS',0,100,self.m.snow_lumpiness,lambda v:self.edge_overlay.setEffect('snow_lumpiness',v)))
        q.addWidget(self.fun_slider('OVERHANG',0,100,self.m.snow_overhang,lambda v:self.edge_overlay.setEffect('snow_overhang',v)))
        snow_color=QPushButton('SNOW COLOR'); snow_color.clicked.connect(lambda:self.pick_edge_color('snow',snow_color)); q.addWidget(snow_color)
        q=self.deck('FIRE',False); q.addWidget(self.fun_slider('INTENSITY',0,100,0,lambda v:self.edge_overlay.setEffect('fire',v)))
        q=self.deck('ELECTRIFY',False); q.addWidget(self.fun_slider('INTENSITY',0,100,0,lambda v:self.edge_overlay.setEffect('electric',v)))
        q=self.deck('SMOKE',False); q.addWidget(self.fun_slider('INTENSITY',0,100,0,lambda v:self.edge_overlay.setEffect('smoke',v)))
        q=self.deck('GLASS',False); q.addWidget(self.fun_slider('INTENSITY',0,100,0,lambda v:(setattr(self.m,'glass',v),self.refresh())))
        q=self.deck('BALLOON',False); q.addWidget(self.fun_slider('INTENSITY',0,100,0,lambda v:(setattr(self.m,'balloon',v),self.refresh())))

        q=self.deck('3D / EXTRUDE',False)
        geo,_=self.minor_section(q,'GEOMETRY',True)
        geo.addWidget(self.fun_slider('DEPTH',0,100,self.m.extrude_depth,lambda v:self.extrude_item.setEffect('extrude_depth',v)))
        geo.addWidget(self.fun_slider('ANGLE',0,359,self.m.extrude_angle,lambda v:self.extrude_item.setEffect('extrude_angle',v)))
        geo.addWidget(self.fun_slider('TAPER',-45,65,self.m.extrude_taper,lambda v:self.extrude_item.setEffect('extrude_taper',v)))
        surface,_=self.minor_section(q,'SURFACE',True)
        self.surface_combo=QComboBox(); self.surface_combo.addItems(['SOLID','GRADIENT','CHROME','LIQUID METAL','IRIDESCENT','HAMMERED']); self.surface_combo.setCurrentText(self.m.extrude_surface); self.surface_combo.currentTextChanged.connect(lambda v:self.set_extrude_text('extrude_surface',v)); surface.addWidget(self.surface_combo)
        self.gradient_dir_combo=QComboBox(); self.gradient_dir_combo.addItems(['ALONG DEPTH','VERTICAL','HORIZONTAL']); self.gradient_dir_combo.setCurrentText(self.m.extrude_gradient_dir); self.gradient_dir_combo.currentTextChanged.connect(lambda v:self.set_extrude_text('extrude_gradient_dir',v)); surface.addWidget(self.gradient_dir_combo)
        colors=QHBoxLayout(); ca=QPushButton('COLOR A'); ca.clicked.connect(lambda:self.pick_extrude_color('extrude',ca)); colors.addWidget(ca); cb=QPushButton('COLOR B'); cb.clicked.connect(lambda:self.pick_extrude_color('extrude_color2',cb)); colors.addWidget(cb); surface.addLayout(colors)
        surface.addWidget(self.fun_slider('SIDE SHADE',0,100,self.m.extrude_shade,lambda v:self.extrude_item.setEffect('extrude_shade',v)))
        surface.addWidget(self.fun_slider('FACE / DEPTH CONTRAST',0,100,self.m.extrude_contrast,lambda v:self.extrude_item.setEffect('extrude_contrast',v)))
        surface.addWidget(self.fun_slider('SIDE OPACITY',0,100,self.m.extrude_opacity,lambda v:self.extrude_item.setEffect('extrude_opacity',v)))
        texture,_=self.minor_section(q,'TEXTURE',False)
        self.texture_combo=QComboBox(); self.texture_combo.addItems(['NONE','BRUSHED','MILLED']); self.texture_combo.setCurrentText(self.m.extrude_texture); self.texture_combo.currentTextChanged.connect(lambda v:self.set_extrude_text('extrude_texture',v)); texture.addWidget(self.texture_combo)
        self.texture_dir_combo=QComboBox(); self.texture_dir_combo.addItems(['HORIZONTAL','VERTICAL','ALONG DEPTH']); self.texture_dir_combo.setCurrentText(self.m.extrude_texture_dir); self.texture_dir_combo.currentTextChanged.connect(lambda v:self.set_extrude_text('extrude_texture_dir',v)); texture.addWidget(self.texture_dir_combo)
        texture.addWidget(self.fun_slider('LINE SPACING',2,20,self.m.extrude_texture_spacing,lambda v:self.extrude_item.setEffect('extrude_texture_spacing',v)))
        texture.addWidget(self.fun_slider('STRENGTH',0,100,self.m.extrude_texture_strength,lambda v:self.extrude_item.setEffect('extrude_texture_strength',v)))
        tc=QPushButton('TEXTURE COLOR'); tc.clicked.connect(lambda:self.pick_extrude_color('extrude_texture_color',tc)); texture.addWidget(tc)
        rear,_=self.minor_section(q,'REAR',False)
        self.rear_outline_check=QCheckBox('REAR OUTLINE'); self.rear_outline_check.setChecked(self.m.extrude_rear_outline); self.rear_outline_check.toggled.connect(self.set_rear_outline); rear.addWidget(self.rear_outline_check)
        rear.addWidget(self.fun_slider('REAR WIDTH',1,12,self.m.extrude_rear_width,lambda v:self.extrude_item.setEffect('extrude_rear_width',v)))
        rc=QPushButton('REAR OUTLINE COLOR'); rc.clicked.connect(lambda:self.pick_extrude_color('extrude_outline',rc)); rear.addWidget(rc)

        q=self.deck('LOCO',False)
        loco_row=QHBoxLayout(); loco_row.addWidget(QLabel('ABSURDITY')); self.loco_spin=QSpinBox(); self.loco_spin.setRange(0,100); self.loco_spin.setValue(25); loco_row.addWidget(self.loco_spin); q.addLayout(loco_row)
        loco_btn=QPushButton('APPLY LOCO'); loco_btn.clicked.connect(self.apply_loco); q.addWidget(loco_btn)
        p=self.deck('MATERIAL',False); grid=QGridLayout(); p.addLayout(grid)
        p.addWidget(QLabel('MATERIAL PRESETS'))
        preset_grid=QGridLayout(); p.addLayout(preset_grid)
        preset_names=['BALLOONIE','HOLOGRAPHIC GEL','INFLATED CHROME','POLISHED CHROME','CANDY PLASTIC','GOLD SIGNAGE','BRUSHED ALUMINUM','BLACK INDUSTRIAL','RETRO FUTURE','ARCADE GEL']
        for i,name in enumerate(preset_names):
            b=QPushButton(name); b.setToolTip('Apply as a starting point; all normal controls remain editable.'); b.clicked.connect(lambda _,n=name:self.apply_material_preset(n)); preset_grid.addWidget(b,i//2,i%2)
        face_label=QLabel('FACE MATERIAL'); p.addWidget(face_label)
        self.face_surface_combo=QComboBox(); self.face_surface_combo.addItems(['SOLID','GRADIENT','CHROME','LIQUID METAL','IRIDESCENT']); self.face_surface_combo.setCurrentText(self.m.face_surface); self.face_surface_combo.currentTextChanged.connect(lambda v:(setattr(self.m,'face_surface',v),self.refresh())); p.addWidget(self.face_surface_combo)
        gg=QHBoxLayout(); p.addLayout(gg); a=QPushButton('COLOR A'); a.clicked.connect(lambda:self.pick_color('fill1')); gg.addWidget(a); b=QPushButton('COLOR B'); b.clicked.connect(lambda:self.pick_color('fill2')); gg.addWidget(b)
        p.addWidget(QLabel('MATERIAL ANGLE')); self.slider(p,0,360,0,lambda x:(setattr(self.m,'angle',x),self.refresh()))
        for title,attr,hi,color in [('OUTLINE','outline',16,'outline_color'),('SHADOW','shadow',30,'shadow_color'),('GLOW','glow',30,'glow_color')]:
            q=self.deck(title); self.slider(q,0,hi,getattr(self.m,attr),lambda x,a=attr:(setattr(self.m,a,x),self.refresh()),attr); self.colorbtn(q,'COLOR',color)
        q=self.deck('ECHO'); self.slider(q,0,10,0,lambda x:(setattr(self.m,'echo',x),self.refresh())); self.slider(q,1,30,7,lambda x:(setattr(self.m,'echo_dist',x),self.refresh())); tog=QPushButton('SINGLE / COLORWAY'); tog.clicked.connect(lambda:(setattr(self.m,'echo_colorway',not self.m.echo_colorway),self.refresh())); q.addWidget(tog); self.colorbtn(q,'COLOR A','echo1'); self.colorbtn(q,'COLOR B','echo2')
        q=self.deck('BEVEL',False)
        q.addWidget(QLabel('BEVEL LAB'))
        self.bevel_style_combo=QComboBox(); self.bevel_style_combo.addItems(['OUTER','INNER']); self.bevel_style_combo.setCurrentText(self.m.bevel_style); self.bevel_style_combo.currentTextChanged.connect(lambda v:(setattr(self.m,'bevel_style',v),self.refresh())); q.addWidget(self.bevel_style_combo)
        q.addWidget(self.fun_slider('SIZE',0,24,self.m.bevel,lambda v:(setattr(self.m,'bevel',v),self.refresh())))
        q.addWidget(self.fun_slider('HIGHLIGHT',0,100,self.m.bevel_highlight,lambda v:(setattr(self.m,'bevel_highlight',v),self.refresh())))
        q.addWidget(self.fun_slider('SHADOW',0,100,self.m.bevel_shadow,lambda v:(setattr(self.m,'bevel_shadow',v),self.refresh())))
        q.addWidget(self.fun_slider('CHISELED / DOMED',0,100,self.m.bevel_softness,lambda v:(setattr(self.m,'bevel_softness',v),self.refresh())))
        q=self.deck('GLOSS',False); q.addWidget(QLabel('GLOSS LAB'))
        self.gloss_profile_combo=QComboBox(); self.gloss_profile_combo.addItems(['SOFT','GEL','WET','LATEX']); self.gloss_profile_combo.setCurrentText(self.m.gloss_profile); self.gloss_profile_combo.currentTextChanged.connect(lambda v:(setattr(self.m,'gloss_profile',v),self.refresh())); q.addWidget(self.gloss_profile_combo)
        q.addWidget(self.fun_slider('GLOSS',0,100,self.m.gloss,lambda v:(setattr(self.m,'gloss',v),self.refresh())))
        q.addWidget(self.fun_slider('HIGHLIGHT SIZE',5,100,self.m.gloss_size,lambda v:(setattr(self.m,'gloss_size',v),self.refresh())))
        q.addWidget(self.fun_slider('HIGHLIGHT STRENGTH',0,100,self.m.gloss_strength,lambda v:(setattr(self.m,'gloss_strength',v),self.refresh())))
        self.master_reset_button=QPushButton('FACTORY RESET')
        self.master_reset_button.setObjectName('masterResetButton')
        self.master_reset_button.setToolTip('Factory reset object, type, and all effects. Text and selected font are preserved.')
        self.master_reset_button.clicked.connect(self.master_reset)
        self.factory_reset_layout.addWidget(self.master_reset_button)

        q=self.deck('HISTORY',True)
        history_row = QHBoxLayout()
        self.undo_button = QPushButton('UNDO')
        self.undo_button.clicked.connect(self.undo)
        history_row.addWidget(self.undo_button)
        self.redo_button = QPushButton('REDO')
        self.redo_button.clicked.connect(self.redo)
        history_row.addWidget(self.redo_button)
        q.addLayout(history_row)
        self.history_status = QLabel('HISTORY  1 / 1')
        self.history_status.setStyleSheet('color:#958c7d;font-size:8pt;')
        q.addWidget(self.history_status)

        q=self.deck('TELEMETRY',True)
        self.telemetry_label = QLabel('X 0.0   Y 0.0\nSCALE 100%   ROT 0.0°\nVIEW 100%')
        self.telemetry_label.setStyleSheet('font-family:Consolas;color:#E7B63A;background:#17120f;border:1px solid #60482e;padding:7px;')
        q.addWidget(self.telemetry_label)

        q=self.deck('INTERACTION',True)
        self.grid_check=QCheckBox('SHOW GRID'); self.grid_check.setChecked(True); self.grid_check.toggled.connect(self.toggle_grid); q.addWidget(self.grid_check)
        tone_box=QWidget(); tone_row=QHBoxLayout(tone_box); tone_row.setContentsMargins(0,0,0,0); tone_row.addWidget(QLabel('CANVAS TONE'))
        self.canvas_tone_slider=QSlider(Qt.Horizontal); self.canvas_tone_slider.setRange(0,100); self.canvas_tone_slider.setValue(self.m.canvas_tone); self.canvas_tone_slider.setToolTip('Workspace only: black to white. Exports remain transparent.'); self.canvas_tone_slider.valueChanged.connect(self.set_canvas_tone); tone_row.addWidget(self.canvas_tone_slider,1)
        self.canvas_tone_value=QLabel(str(self.m.canvas_tone)); self.canvas_tone_value.setFixedWidth(28); tone_row.addWidget(self.canvas_tone_value); q.addWidget(tone_box)
        self.snap_check=QCheckBox('SNAP TO GRID'); self.snap_check.toggled.connect(self.toggle_snap); q.addWidget(self.snap_check)
        row=QHBoxLayout(); row.addWidget(QLabel('GRID SPACING')); self.grid_spin=QSpinBox(); self.grid_spin.setRange(5,200); self.grid_spin.setValue(25); self.grid_spin.valueChanged.connect(self.set_grid_spacing); row.addWidget(self.grid_spin); q.addLayout(row)
        row=QHBoxLayout(); a=QPushButton('RESET OBJECT'); a.clicked.connect(self.reset_object); row.addWidget(a); b=QPushButton('RESET VIEW'); b.clicked.connect(self.reset_view); row.addWidget(b); q.addLayout(row)
        self.iv.addStretch()
    def _effect_preset_defaults(self):
        return {key:self.default_model_state[key] for key in EFFECT_PRESET_FIELDS}

    def _validate_effect_preset(self,values):
        if not isinstance(values,dict) or not values or set(values)-set(EFFECT_PRESET_FIELDS):
            raise ValueError('An effect preset contains invalid fields.')
        defaults=self._effect_preset_defaults()
        for key,value in values.items():
            if type(value) is not type(defaults[key]):raise ValueError(f'Invalid value for {key}.')
            limit=9999 if key=='edge_seed' else 1000
            if isinstance(value,int) and not isinstance(value,bool) and not -limit<=value<=limit:
                raise ValueError(f'Invalid value for {key}.')
            if isinstance(value,str) and len(value)>255:raise ValueError(f'Invalid value for {key}.')
            if (key in ('fill1','fill2','echo1','echo2','extrude_color2') or key.endswith('_color')) and not QColor(value).isValid():
                raise ValueError(f'Invalid color for {key}.')
        defaults.update(values)
        return defaults

    def _read_effect_presets(self):
        raw=self.settings.value('effect_presets','{}',type=str)
        try:presets=json.loads(raw)
        except (ValueError,TypeError) as exc:raise ValueError('Saved effect presets are not valid JSON.') from exc
        if not isinstance(presets,dict):raise ValueError('Saved effect presets are invalid.')
        for name,values in presets.items():
            if not isinstance(name,str) or not name.strip() or len(name)>60:raise ValueError('A saved preset name is invalid.')
            self._validate_effect_preset(values)
        return presets

    def _write_effect_presets(self,presets):
        self.settings.setValue('effect_presets',json.dumps(presets,ensure_ascii=False))
        self.settings.sync()
        if self.settings.status()!=QSettings.NoError:raise OSError('Could not save effect presets.')

    def refresh_effect_presets(self,selected=None):
        if selected is None:selected=self.effect_preset_combo.currentData()
        try:presets=self._read_effect_presets()
        except ValueError as exc:
            QMessageBox.warning(self,'EFFECT PRESETS',str(exc)); presets={}
        blocked=self.effect_preset_combo.blockSignals(True)
        try:
            self.effect_preset_combo.clear()
            for name in STARTER_EFFECT_PRESETS:self.effect_preset_combo.addItem(name+'  (STARTER)',('starter',name))
            for name in sorted(presets,key=str.casefold):self.effect_preset_combo.addItem(name+'  (SAVED)',('saved',name))
            index=next((i for i in range(self.effect_preset_combo.count()) if self.effect_preset_combo.itemData(i)==selected),-1)
            if index>=0:self.effect_preset_combo.setCurrentIndex(index)
        finally:self.effect_preset_combo.blockSignals(blocked)

    def apply_effect_preset(self):
        if getattr(self.m,'object_type','text')=='image':
            self.statusBar().showMessage('Select a text object to use an effect preset.',3000); return
        selection=self.effect_preset_combo.currentData()
        if not selection:return
        kind,name=selection
        try:
            values=STARTER_EFFECT_PRESETS[name] if kind=='starter' else self._read_effect_presets()[name]
            values=self._validate_effect_preset(values)
        except (ValueError,KeyError) as exc:
            QMessageBox.warning(self,'EFFECT PRESETS',str(exc)); return
        self._capture_history(); self._before_geometry_model_change()
        current_case=self.case_combo.currentText()
        for key,value in values.items():setattr(self.m,key,value)
        self.sync_inspector_from_active()
        self.case_combo.blockSignals(True); self.case_combo.setCurrentText(current_case); self.case_combo.blockSignals(False)
        self.edge_seed_spin.blockSignals(True); self.edge_seed_spin.setValue(self.m.edge_seed); self.edge_seed_spin.blockSignals(False)
        self.refresh(); self._capture_history(force=True)
        self.statusBar().showMessage(f'EFFECT PRESET  /  {name}',3000)

    def save_effect_preset(self):
        if getattr(self.m,'object_type','text')=='image':
            self.statusBar().showMessage('Select a text object to save an effect preset.',3000); return
        name,ok=QInputDialog.getText(self,'Save effect preset','Preset name:')
        if not ok:return
        name=name.strip()
        if not name or len(name)>60:
            QMessageBox.warning(self,'EFFECT PRESETS','Enter a name between 1 and 60 characters.'); return
        if name.casefold() in {item.casefold() for item in STARTER_EFFECT_PRESETS}:
            QMessageBox.warning(self,'EFFECT PRESETS','Choose a name different from the starter presets.'); return
        try:
            presets=self._read_effect_presets()
            existing=next((key for key in presets if key.casefold()==name.casefold()),None)
            if existing is not None:
                if QMessageBox.question(self,'OVERWRITE PRESET',f'Replace "{existing}"?',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
                del presets[existing]
            presets[name]=self._validate_effect_preset({key:getattr(self.m,key) for key in EFFECT_PRESET_FIELDS})
            self._write_effect_presets(presets); self.refresh_effect_presets(('saved',name))
            self.statusBar().showMessage(f'EFFECT PRESET SAVED  /  {name}',3000)
        except (ValueError,OSError) as exc:QMessageBox.warning(self,'EFFECT PRESETS',str(exc))

    def delete_effect_preset(self):
        selection=self.effect_preset_combo.currentData()
        if not selection:return
        kind,name=selection
        if kind!='saved':
            QMessageBox.information(self,'EFFECT PRESETS','Starter presets cannot be deleted.'); return
        if QMessageBox.question(self,'DELETE PRESET',f'Delete "{name}"?',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        try:
            presets=self._read_effect_presets()
            if name not in presets:raise ValueError('That preset no longer exists.')
            del presets[name]; self._write_effect_presets(presets); self.refresh_effect_presets()
        except (ValueError,OSError) as exc:QMessageBox.warning(self,'EFFECT PRESETS',str(exc))

    def apply_material_preset(self,name):
        # Presets are recipes, never locked modes. Preserve text/font and, for BALLOONIE, user colors.
        recipes={
            'BALLOONIE':dict(gloss=92,gloss_size=34,gloss_strength=92,gloss_profile='LATEX',face_surface='GRADIENT',bevel_style='OUTER',bevel=7,bevel_highlight=82,bevel_shadow=34,bevel_softness=92,outline=0,glow=0,shadow=0,extrude_depth=2,extrude_surface='SOLID',extrude_texture='NONE',extrude_shade=18,extrude_contrast=22),
            'HOLOGRAPHIC GEL':dict(gloss=96,gloss_size=24,gloss_strength=96,gloss_profile='GEL',face_surface='IRIDESCENT',bevel_style='OUTER',bevel=5,bevel_highlight=72,bevel_shadow=40,bevel_softness=78,outline=0,extrude_depth=4,extrude_surface='IRIDESCENT',extrude_texture='NONE',extrude_shade=20),
            'INFLATED CHROME':dict(gloss=85,gloss_size=26,gloss_strength=90,gloss_profile='LATEX',face_surface='CHROME',bevel_style='OUTER',bevel=6,bevel_highlight=86,bevel_shadow=38,bevel_softness=86,outline=0,extrude_depth=3,extrude_surface='CHROME',extrude_texture='NONE',extrude_shade=18),
            'POLISHED CHROME':dict(face_surface='CHROME',bevel_style='INNER',bevel=4,bevel_highlight=70,bevel_shadow=58,bevel_softness=34,outline=0,extrude_depth=8,extrude_surface='CHROME',extrude_texture='NONE',extrude_shade=24),
            'CANDY PLASTIC':dict(gloss=88,gloss_size=30,gloss_strength=92,gloss_profile='GEL',face_surface='GRADIENT',fill1='#ff3f86',fill2='#ffb339',angle=30,bevel_style='OUTER',bevel=5,bevel_highlight=76,bevel_shadow=32,bevel_softness=74,outline=0,extrude_depth=4,extrude_surface='GRADIENT',extrude_color='#b51f5d',extrude_color2='#ff8b31',extrude_texture='NONE'),
            'GOLD SIGNAGE':dict(face_surface='GRADIENT',fill1='#fff1a4',fill2='#a65b08',angle=90,bevel_style='INNER',bevel=4,bevel_highlight=74,bevel_shadow=58,bevel_softness=28,outline=1,outline_color='#5e3408',extrude_depth=10,extrude_surface='GRADIENT',extrude_color='#6d3a06',extrude_color2='#d89520',extrude_texture='NONE'),
            'BRUSHED ALUMINUM':dict(face_surface='LIQUID METAL',bevel_style='INNER',bevel=3,bevel_highlight=52,bevel_shadow=48,bevel_softness=38,outline=0,extrude_depth=8,extrude_surface='LIQUID METAL',extrude_texture='BRUSHED',extrude_texture_strength=42,extrude_texture_spacing=4,extrude_texture_color='#46535a'),
            'BLACK INDUSTRIAL':dict(face_surface='GRADIENT',fill1='#34383b',fill2='#080a0b',angle=90,bevel_style='INNER',bevel=3,bevel_highlight=32,bevel_shadow=78,bevel_softness=18,outline=1,outline_color='#030405',extrude_depth=12,extrude_surface='SOLID',extrude_color='#171b1e',extrude_texture='MILLED',extrude_texture_strength=48,extrude_texture_spacing=7,extrude_texture_color='#050607'),
            'RETRO FUTURE':dict(face_surface='GRADIENT',fill1='#70d7d1',fill2='#e37727',angle=20,bevel_style='OUTER',bevel=4,bevel_highlight=66,bevel_shadow=34,bevel_softness=68,outline=1,outline_color='#17120f',extrude_depth=7,extrude_surface='GRADIENT',extrude_color='#287f9c',extrude_color2='#e7b63a',extrude_texture='NONE'),
            'ARCADE GEL':dict(gloss=94,gloss_size=28,gloss_strength=96,gloss_profile='WET',face_surface='IRIDESCENT',bevel_style='OUTER',bevel=6,bevel_highlight=88,bevel_shadow=30,bevel_softness=88,outline=0,glow=5,glow_color='#20d6d0',extrude_depth=3,extrude_surface='IRIDESCENT',extrude_texture='NONE',extrude_shade=12),
        }
        recipe=recipes.get(name)
        if not recipe:return
        self._capture_history(); self._before_geometry_model_change()
        for key,value in recipe.items(): setattr(self.m,key,value)
        # Keep visible combo boxes synchronized; sliders remain ordinary editable controls.
        for widget_name,attr in [('face_surface_combo','face_surface'),('bevel_style_combo','bevel_style'),('surface_combo','extrude_surface'),('texture_combo','extrude_texture')]:
            if hasattr(self,widget_name):
                w=getattr(self,widget_name); w.blockSignals(True); w.setCurrentText(str(getattr(self.m,attr))); w.blockSignals(False)
        self.refresh()
        if hasattr(self,'_capture_history'): self._capture_history(force=True)
        self.statusBar().showMessage(f'PRESET  /  {name}  /  TWEAK EVERYTHING',3000)

    def _before_geometry_model_change(self):
        if getattr(self,'item',None): self.item.prepareGeometryChange()
        if getattr(self,'extrude_item',None): self.extrude_item.prepareGeometryChange()
        if getattr(self,'edge_overlay',None): self.edge_overlay.prepareGeometryChange()
    def set_type_flag(self, attr, on):
        self._before_geometry_model_change(); setattr(self.m, attr, on)
        self.refresh()

    def set_script(self,mode):
        previous=getattr(self.m,'super_mode',0); self.m.super_mode=mode
        if hasattr(self,'script_buttons'):
            for key,button in self.script_buttons.items():
                button.blockSignals(True); button.setChecked(key==mode); button.blockSignals(False)
        if previous!=mode:
            if previous==1: self.item.moveBy(0,28)
            elif previous==-1: self.item.moveBy(0,-28)
            if mode==1: self.item.moveBy(0,-28)
            elif mode==-1: self.item.moveBy(0,28)
        self.refresh()

    def set_font_family(self,value):
        self._before_geometry_model_change(); self.m.family=value; self.refresh()
    def set_tracking(self, value):
        self._before_geometry_model_change()
        self.m.tracking = value
        self.refresh()

    def set_case(self,mode):
        if not hasattr(self.m,'typed_text_original') or not self.m.typed_text_original:
            self.m.typed_text_original=self.m.text
        base=self.m.typed_text_original
        if mode=='UPPERCASE': value=base.upper()
        elif mode=='lowercase': value=base.lower()
        else: value=base
        self._before_geometry_model_change()
        if self.active_object.name==(self.m.text or 'TEXT'): self.active_object.name=value or 'TEXT'
        self.m.text=value
        if hasattr(self,'text_edit'):
            self.text_edit.blockSignals(True); self.text_edit.setText(value); self.text_edit.blockSignals(False)
        button=getattr(self,'object_row_buttons',{}).get(id(self.active_object))
        if button:button.setText(('T  '+self.active_object.name)[:28])
        self.object_label.setText(f'T   {value or "TEXT"}'); self.refresh()

    def set_type_width(self,value):
        previous=max(1,getattr(self.m,'hstretch',100)); self.m.hstretch=value
        t=self.item.transform(); t.scale(value/previous,1.0); self.item.setTransform(t); self.refresh()
    def set_baseline(self,value):
        previous=getattr(self.m,'baseline',0); self.m.baseline=value; self.item.moveBy(0,value-previous); self.refresh()
    def apply_loco(self):
        self._capture_history(); self._before_geometry_model_change()
        a=self.loco_spin.value()/100.0
        self.m.loco=self.loco_spin.value()
        # Controlled randomness: intensity expands ranges, but keeps the object recoverable with Undo.
        self.item.setRotation(self.item.rotation()+random.uniform(-18,18)*a)
        self.item.setScale(max(.2,self.item.scale()*(1+random.uniform(-.28,.35)*a)))
        self.m.tracking=int(max(-20,min(100,self.m.tracking+random.uniform(-25,55)*a)))
        self.m.hstretch=int(max(40,min(200,self.m.hstretch+random.uniform(-45,55)*a)))
        if hasattr(self.m,'shadow'): self.m.shadow=int(max(0,min(40,self.m.shadow+random.uniform(0,16)*a)))
        if hasattr(self.m,'glow'): self.m.glow=int(max(0,min(40,self.m.glow+random.uniform(0,16)*a)))
        self.refresh()
        if hasattr(self,'_capture_history'): self._capture_history(force=True)

    def reset_type(self):
        # Preserve actual text and chosen font; clear modifiers only.
        self._capture_history(); self._before_geometry_model_change()
        for attr in ('bold','italic','underline','strike'):
            setattr(self.m,attr,False)
        self.m.tracking=0; self.m.hstretch=100; self.m.baseline=0
        if hasattr(self,'type_style_buttons'):
            for button in self.type_style_buttons.values(): button.setChecked(False)
        if hasattr(self,'tracking_spin'): self.tracking_spin.setValue(0)
        if hasattr(self,'width_spin'): self.width_spin.setValue(100)
        if hasattr(self,'baseline_spin'): self.baseline_spin.setValue(0)
        if hasattr(self,'case_combo'):
            self.case_combo.blockSignals(True); self.case_combo.setCurrentText('As Typed'); self.case_combo.blockSignals(False)
        if hasattr(self.m,'typed_text_original') and self.m.typed_text_original:
            self.m.text=self.m.typed_text_original
            if hasattr(self,'text_edit'):
                self.text_edit.blockSignals(True); self.text_edit.setText(self.m.text); self.text_edit.blockSignals(False)
        self.refresh()
        if hasattr(self,'_capture_history'): self._capture_history(force=True)

    def fun_slider(self,label,lo,hi,value,callback):
        box=QWidget(); row=QHBoxLayout(box); row.setContentsMargins(0,0,0,0); row.addWidget(QLabel(label)); s=QSlider(Qt.Horizontal); s.setRange(lo,hi); s.setValue(value); s.valueChanged.connect(lambda v:(self._before_geometry_model_change(),callback(v))); row.addWidget(s); n=QLabel(str(value)); s.valueChanged.connect(lambda v,l=n:l.setText(str(v))); row.addWidget(n); box._value_slider=s; box._value_label=n
        attr=self._control_model_attr(callback)
        if attr:
            if not hasattr(self,'model_bound_sliders'): self.model_bound_sliders=[]
            self.model_bound_sliders.append((s,n,attr))
        return box

    # These intentionally reuse stable renderer primitives. They are useful now and establish UI vocabulary
    # without pretending the future particle/deformation systems are already built.
    def master_reset(self):
        self._before_geometry_model_change()
        # Image layers have geometry but no text renderer, edge overlay, or extrusion item.
        if getattr(self.m,'object_type','text')=='image':
            if hasattr(self,'_capture_history'): self._capture_history(force=True)
            self.item.setRotation(0); self.item.setScale(1.0); self.item.setTransform(QTransform()); self.item.setPos(0,0)
            self.refresh(); self._capture_history(force=True); return
        # Capture one recoverable state before the reset when history is available.
        if hasattr(self,'_capture_history'):
            try: self._capture_history(force=True)
            except TypeError: self._capture_history()

        preserved_text=getattr(self.m,'text','')
        preserved_family=getattr(self.m,'family','Arial')

        # Object geometry.
        self.item.setRotation(0)
        self.item.setScale(1.0)
        self.item.setTransform(QTransform())
        self.item.setPos(0,0)

        # Typography modifiers.
        defaults={
            'bold':False,'italic':False,'underline':False,'strike':False,
            'tracking':0,'hstretch':100,'baseline':0,'super_mode':0,
            # Existing visual effects.
            'outline':0,'shadow':0,'glow':0,'echo':0,'bevel':0,'bevel_style':'OUTER','bevel_highlight':55,'bevel_shadow':45,'bevel_softness':35,'gloss':0,'gloss_size':35,'gloss_strength':70,'gloss_profile':'SOFT',
            # Reserved real FUN-engine states.
            'drips':0,'ice':0,'fire':0,'electric':0,'smoke':0,
            'snow':0,'glass':0,'balloon':0,'extrude':0,'loco':25,'drip_amount':5,'drip_length':35,'drip_width':45,'drip_variation':55,'drip_roundness':70,'extrude_depth':0,'extrude_angle':45,'extrude_shade':35,'extrude_outline':0,'extrude_taper':0,'extrude_contrast':35,'extrude_opacity':100,'extrude_rear_outline':False,'extrude_rear_width':2,'ice_amount':7,'ice_length':30,'ice_width':35,'ice_cluster':45,'snow_coverage':55,'snow_depth':20,'snow_lumpiness':55,'snow_overhang':35,'edge_seed':7,
        }
        for name,value in defaults.items():
            if hasattr(self.m,name): setattr(self.m,name,value)
        self.m.text=preserved_text
        self.m.family=preserved_family
        if hasattr(self.m,'typed_text_original'): self.m.typed_text_original=preserved_text

        # Synchronize visible TYPE controls without causing cascaded transforms.
        if hasattr(self,'type_style_buttons'):
            for button in self.type_style_buttons.values():
                button.blockSignals(True); button.setChecked(False); button.blockSignals(False)
        for widget_name,value in [('tracking_spin',0),('width_spin',100),('baseline_spin',0)]:
            if hasattr(self,widget_name):
                widget=getattr(self,widget_name); widget.blockSignals(True); widget.setValue(value); widget.blockSignals(False)
        if hasattr(self,'case_combo'):
            self.case_combo.blockSignals(True); self.case_combo.setCurrentText('As Typed'); self.case_combo.blockSignals(False)
        if hasattr(self,'text_edit'):
            self.text_edit.blockSignals(True); self.text_edit.setText(preserved_text); self.text_edit.blockSignals(False)

        if self.edge_overlay is not None:
            self.m.drips=0; self.m.ice=0; self.m.snow=0; self.m.extrude_depth=0
            if self.extrude_item:self.extrude_item.update()
            self.edge_overlay.update()

        self.refresh()

    def minor_section(self,parent_layout,title,opened=False):
        button=QToolButton(); button.setText(('▼ ' if opened else '▶ ')+title); button.setCheckable(True); button.setChecked(opened); button.setObjectName('minorSectionButton')
        body=QWidget(); body.setVisible(opened); layout=QVBoxLayout(body); layout.setContentsMargins(10,2,2,5); layout.setSpacing(4)
        def toggle(on): body.setVisible(on); button.setText(('▼ ' if on else '▶ ')+title)
        button.toggled.connect(toggle); parent_layout.addWidget(button); parent_layout.addWidget(body); return layout,body
    def set_extrude_text(self,name,value):
        setattr(self.m,name,value); self.extrude_item.update()
        if hasattr(self,'_capture_history'): self._capture_history(force=True)

    def set_rear_outline(self,on):
        self.m.extrude_rear_outline=bool(on); self.extrude_item.update()
        if hasattr(self,'_capture_history'): self._capture_history(force=True)

    def pick_extrude_color(self,name,button):
        attr=name if name.endswith('_color') or name in ('extrude_color2','extrude_texture_color') else name+'_color'; current=QColor(getattr(self.m,attr))
        color=QColorDialog.getColor(current,self,f'{name.upper()} COLOR')
        if color.isValid():
            setattr(self.m,attr,color.name()); self.extrude_item.update(); button.setStyleSheet(f'background:{color.name()};color:#fff;font-weight:900;')

    def pick_edge_color(self,name,button):
        current=QColor(getattr(self.m,name+'_color'))
        color=QColorDialog.getColor(current,self,f'{name.upper()} COLOR')
        if color.isValid():
            self.edge_overlay.setColor(name,color); button.setStyleSheet(f'background:{color.name()};color:#111;font-weight:900;')

    def toggle_left_panel(self):
        self.set_left_mode('collapsed' if self.left_mode=='open' else 'open')
    def set_left_mode(self,mode):
        self.left_mode='open' if mode=='open' else 'collapsed'; opened=self.left_mode=='open'; self.left_scroll.setVisible(opened); self.left_restore.setVisible(not opened); self._size_panels()
    def set_right_mode(self,mode):
        self.right_mode='open' if mode=='open' else 'collapsed'; opened=self.right_mode=='open'; self.right_scroll.setVisible(opened); self.right_restore.setVisible(not opened); self._size_panels()
    def _size_panels(self):
        # Preserve the splitter's current height. Only redistribute horizontal width.
        total=max(360,self.spl.width())
        lo=getattr(self,'left_mode','open')=='open'
        ro=getattr(self,'right_mode','open')=='open'
        current=self.spl.sizes()
        left=(current[1] if len(current)>1 and current[1]>0 else 325) if lo else 0
        right=(current[3] if len(current)>3 and current[3]>0 else 330) if ro else 0
        lt=0 if lo else 24
        rt=0 if ro else 24
        center=max(360,total-left-right-lt-rt)
        self.spl.setSizes([lt,left,center,right,rt])
        self.spl.update()
    def _intern_image(self,raw):
        return next((obj.model.image_data for obj in self.objects if getattr(obj.model,'image_data',None)==raw),raw)

    def _normalize_model_data(self,saved):
        data=dict(self.default_model_state); data.update(saved if isinstance(saved,dict) else {})
        data['exporting']=False
        if data.get('object_type','text')=='image':
            raw=data.get('image_data','')
            if not isinstance(raw,str) or not raw: raise ValueError('Image layer is missing embedded image data.')
            data['image_data']=self._intern_image(raw)
            probe=decode_project_pixmap(raw)
            if probe.isNull(): raise ValueError('Embedded image data could not be decoded.')
        return data
    def _validation_local_rect(self,model):
        if model.get('object_type','text')=='image':
            pix=decode_project_pixmap(model.get('image_data',''))
            if pix.isNull():return QRectF(-50,-50,100,100)
            return QRectF(-pix.width()/2,-pix.height()/2,pix.width(),pix.height())
        m=Model()
        for key,value in model.items(): setattr(m,key,value)
        return LogoItem(m).boundingRect()
    def _validate_project_states(self,states):
        if not isinstance(states,list) or not states: raise ValueError('Project contains no objects.')
        clean=[]
        for index,state in enumerate(states):
            if not isinstance(state,dict): raise ValueError(f'Object {index+1} is invalid.')
            model=self._normalize_model_data(state.get('model',{})); geo=state.get('object',{})
            if not isinstance(geo,dict): raise ValueError(f'Object {index+1} geometry is invalid.')
            numeric={k:float(geo.get(k,d)) for k,d in [('x',0),('y',0),('rotation',0),('scale',1)]}
            if not all(math.isfinite(v) for v in numeric.values()) or not 0.01<=abs(numeric['scale'])<=100: raise ValueError(f'Object {index+1} has unsafe geometry.')
            vals=geo.get('transform',[1,0,0,0,1,0,0,0,1])
            if not isinstance(vals,list) or len(vals)!=9: raise ValueError(f'Object {index+1} transform is invalid.')
            vals=[float(v) for v in vals]
            if not all(math.isfinite(v) and abs(v)<=100000 for v in vals): raise ValueError(f'Object {index+1} transform is unsafe.')
            # Validate against this object's real local bounds, not an arbitrary +/-1000 box.
            rect=self._validation_local_rect(model); points=[rect.topLeft(),rect.topRight(),rect.bottomLeft(),rect.bottomRight(),rect.center()]; denominators=[]
            for point in points:
                denominator=vals[2]*point.x()+vals[5]*point.y()+vals[8]; denominators.append(denominator)
                if not math.isfinite(denominator) or abs(denominator)<0.003: raise ValueError(f'Object {index+1} perspective transform is unsafe.')
            if not (all(v>0 for v in denominators) or all(v<0 for v in denominators)): raise ValueError(f'Object {index+1} perspective horizon crosses the artwork.')
            clean.append({'name':str(state.get('name',model.get('text') or 'TEXT')),'visible':bool(state.get('visible',True)),'model':model,'object':dict(numeric,transform=vals)})
        return clean
    def _clear_composition_objects(self):
        for obj in list(self.objects):
            if obj.item.scene() is self.scene: self.scene.removeItem(obj.item)
        self.objects=[]
    def _restore_composition(self,object_states,active_index=0):
        self._clear_composition_objects()
        for state in object_states:
            model=Model()
            for key,value in self._normalize_model_data(state.get('model',{})).items(): setattr(model,key,value)
            model.exporting=False
            obj=self._create_scene_object(model,state.get('name',model.text or 'TEXT'))
            geo=state.get('object',{}); obj.item.setPos(float(geo.get('x',0)),float(geo.get('y',0))); obj.item.setRotation(float(geo.get('rotation',0))); obj.item.setScale(float(geo.get('scale',1)))
            vals=geo.get('transform')
            if isinstance(vals,list) and len(vals)==9: obj.item.setTransform(QTransform(*[float(v) for v in vals]))
            obj.setVisible(bool(state.get('visible',True)))
        if not self.objects:
            self._create_scene_object(self._model_from_template(None),'TEXT',QPointF(0,0))
        active_index=max(0,min(int(active_index),len(self.objects)-1)); self._sync_object_z_order(); self.selected_objects=[self.objects[active_index]]; self.set_active_object(self.objects[active_index]); self._apply_selection_visuals()
    def open_project(self):
        if not self._confirm_discard_or_save():return
        path,_=QFileDialog.getOpenFileName(self,'Open Go!LoGo Project','','Go!LoGo Project (*.gologo)')
        if not path:return
        self._open_project_path(path)

    def _open_project_path(self,path):
        try:
            data=json.loads(Path(path).read_text(encoding='utf-8'))
            self._load_project_data(data,path)
            self._clear_recovery(); self.add_recent_project(path)
            self.statusBar().showMessage(f'OPENED  /  {path}',5000)
            return True
        except (OSError,ValueError,TypeError,KeyError) as exc:
            QMessageBox.critical(self,'OPEN FAILED',str(exc)); return False

    def _load_project_data(self,data,path=None,recovered=False):
        if not isinstance(data,dict): raise ValueError('Project root must be a JSON object.')
        data=unpack_project_assets(data); states=data.get('objects')
        if not isinstance(states,list) or not states:
            legacy_model=data.get('model',{}) if isinstance(data.get('model',{}),dict) else {}
            states=[{'name':legacy_model.get('text','TEXT'),'visible':True,'model':legacy_model,'object':data.get('object',{})}]
        states=self._validate_project_states(states)
        active_index=int(data.get('active_object',0)); view=data.get('view',{})
        if not isinstance(view,dict): raise ValueError('Project view is invalid.')
        spacing=int(view.get('grid_spacing',25)); tone=int(view.get('canvas_tone',0))
        self._history_restoring=True
        try:
            self._restore_composition(states,active_index)
            self.grid_check.setChecked(bool(view.get('grid',True))); self.snap_check.setChecked(bool(view.get('snap',False))); self.grid_spin.setValue(spacing); self.set_canvas_tone(tone)
            self.canvas_tone_slider.blockSignals(True); self.canvas_tone_slider.setValue(tone); self.canvas_tone_slider.blockSignals(False)
            self.project_path=path; self._history=[]; self._history_index=-1; self._history_last=None
        finally:
            self._history_restoring=False
        self._project_generation+=1
        self._capture_history(force=True)
        if recovered:self._saved_document_signature=None
        else:self._mark_saved_state()

    def refresh_recent_projects(self):
        paths=self.settings.value('recent_projects',[],type=list)
        self.recent_projects.blockSignals(True); self.recent_projects.clear(); self.recent_projects.addItem('RECENT PROJECTS')
        for path in paths: self.recent_projects.addItem(str(path),str(path))
        self.recent_projects.blockSignals(False)

    def add_recent_project(self,path):
        path=str(Path(path).absolute())
        paths=[str(p) for p in self.settings.value('recent_projects',[],type=list) if os.path.normcase(str(p))!=os.path.normcase(path)]
        self.settings.setValue('recent_projects',([path]+paths)[:10]); self.settings.sync()
        if self.settings.status()!=QSettings.NoError:
            QMessageBox.warning(self,'RECENT PROJECTS','Could not save the recent project list.')
        self.refresh_recent_projects()

    def open_recent_project(self,index):
        path=self.recent_projects.itemData(index); self.recent_projects.setCurrentIndex(0)
        if path and self._confirm_discard_or_save(): self._open_project_path(path)

    def setup_history_and_telemetry(self):
        self.item.setSelected(True)
        self._capture_history(force=True)
        self.history_timer = QTimer(self)
        self.history_timer.timeout.connect(self._history_tick)
        self.history_timer.start(500)
        self.telemetry_timer = QTimer(self)
        self.telemetry_timer.timeout.connect(self.update_telemetry)
        self.telemetry_timer.start(250)
        self.update_history_buttons()
        self.update_telemetry(); self._mark_saved_state()

    def _state_snapshot(self):
        return {'objects':[obj.snapshot() for obj in self.objects],'active_object':self.objects.index(self.active_object),'view':{'grid':self.grid_check.isChecked(),'snap':self.snap_check.isChecked(),'grid_spacing':self.grid_spin.value(),'canvas_tone':getattr(self.m,'canvas_tone',0)}}

    def _history_tick(self):
        if not self._history_restoring:
            self._capture_history()

    def _capture_history(self, force=False):
        state = self._state_snapshot()
        if state == self._history_last:
            return
        if self._history_index < len(self._history) - 1:
            self._history = self._history[:self._history_index + 1]
        self._history.append(state)
        if len(self._history) > 100:
            self._history.pop(0)
        self._history_index = len(self._history) - 1
        self._history_last = state
        self.update_history_buttons()

    def _restore_history_state(self,state):
        self._history_restoring=True
        try:
            self._restore_composition(state.get('objects',[]),state.get('active_object',0))
            view=state.get('view',{}); self.grid_check.setChecked(bool(view.get('grid',True))); self.snap_check.setChecked(bool(view.get('snap',False))); self.grid_spin.setValue(int(view.get('grid_spacing',25))); self.set_canvas_tone(int(view.get('canvas_tone',0)))
            self._history_last=self._state_snapshot(); self.refresh()
        finally:self._history_restoring=False
        self.update_history_buttons()

    def undo(self):
        self._capture_history()
        if self._history_index > 0:
            self._history_index -= 1
            self._restore_history_state(self._history[self._history_index])

    def redo(self):
        if self._history_index < len(self._history) - 1:
            self._history_index += 1
            self._restore_history_state(self._history[self._history_index])

    def update_history_buttons(self):
        if not hasattr(self, 'undo_button'):
            return
        self.undo_button.setEnabled(self._history_index > 0)
        self.redo_button.setEnabled(self._history_index < len(self._history) - 1)
        shown = max(1, self._history_index + 1)
        total = max(1, len(self._history))
        self.history_status.setText(f'HISTORY  {shown} / {total}')

    def update_telemetry(self):
        if not hasattr(self, 'telemetry_label'):
            return
        transform = self.item.transform()
        view_zoom = self.view.transform().m11() * 100.0
        perspective = max(abs(transform.m13()), abs(transform.m23()))
        skew_x = transform.m21()
        skew_y = transform.m12()
        self.telemetry_label.setText(
            f'X {self.item.pos().x():.1f}   Y {self.item.pos().y():.1f}\n'
            f'SCALE {self.item.scale()*100:.0f}%   ROT {self.item.rotation():.1f}°\n'
            f'SKEW {skew_x:.3f} / {skew_y:.3f}   PERSP {perspective:.5f}\n'
            f'VIEW {view_zoom:.0f}%'
        )

    def _document_signature(self):
        # Artwork/document state only. View controls are intentionally transient and do not prompt.
        return [obj.snapshot() for obj in self.objects]
    def _mark_saved_state(self): self._saved_document_signature=self._document_signature()
    def _document_is_dirty(self): return getattr(self,'_saved_document_signature',None)!=self._document_signature()
    def _confirm_discard_or_save(self):
        if not self._document_is_dirty(): return True
        box=QMessageBox(self); box.setWindowTitle('UNSAVED WORK'); box.setText('This project has unsaved artwork changes.')
        box.setInformativeText('Save before continuing?'); box.setIcon(QMessageBox.Warning)
        save=box.addButton('SAVE',QMessageBox.AcceptRole); discard=box.addButton('DISCARD',QMessageBox.DestructiveRole); cancel=box.addButton('CANCEL',QMessageBox.RejectRole)
        box.setDefaultButton(save); box.exec(); clicked=box.clickedButton()
        if clicked is cancel:return False
        if clicked is discard:return True
        if clicked is save:
            if self.project_path:return bool(self._write_project(self.project_path))
            return bool(self.save_project_as())
        return False
    def project_data(self):
        return pack_project_assets({'format':'Go!LoGo Project','objects':[obj.snapshot() for obj in self.objects],'active_object':self.objects.index(self.active_object),'view':{'grid':self.grid_check.isChecked(),'snap':self.snap_check.isChecked(),'grid_spacing':self.grid_spin.value(),'canvas_tone':getattr(self.m,'canvas_tone',0)}})

    def save_project(self):
        if not self.project_path: return self.save_project_as()
        return self._write_project(self.project_path)
    def save_project_as(self):
        path,_=QFileDialog.getSaveFileName(self,'Save Go!LoGo Project',self.project_path or 'Untitled.gologo','Go!LoGo Project (*.gologo)')
        if not path:return False
        if not path.lower().endswith('.gologo'): path+='.gologo'
        if self._write_project(path): self.project_path=path; return True
        return False
    def _write_project(self,path):
        try:
            atomic_write(path,json.dumps(self.project_data(),indent=2))
            self._mark_saved_state(); self._clear_recovery(); self.add_recent_project(path)
            self.statusBar().showMessage(f'SAVED  /  {path}',5000); return True
        except (OSError,ValueError,TypeError) as exc:
            QMessageBox.critical(self,'SAVE FAILED',str(exc)); return False

    def autosave(self):
        if not self._document_is_dirty(): return True
        try:
            self.recovery_path.parent.mkdir(parents=True,exist_ok=True)
            if self._recovery_lock is None:
                lock=QLockFile(str(self.recovery_path)+'.lock')
                if not lock.tryLock(0): raise OSError('Could not lock recovery file.')
                self._recovery_lock=lock
            data=self.project_data(); data['recovery_source']=self.project_path
            atomic_write(self.recovery_path,json.dumps(data))
            self.statusBar().showMessage('RECOVERY CHECKPOINT SAVED',3000); return True
        except (OSError,ValueError,TypeError) as exc:
            self.statusBar().showMessage(f'AUTOSAVE FAILED: {exc}',10000); return False

    def _clear_recovery(self):
        try:
            self.recovery_path.unlink(missing_ok=True)
        except OSError as exc:
            QMessageBox.warning(self,'RECOVERY CLEANUP FAILED',f'Could not remove recovery checkpoint: {exc}')
            return False
        finally:
            if self._recovery_lock is not None:
                self._recovery_lock.unlock(); self._recovery_lock=None
        return True

    def offer_recovery(self):
        directory=self.recovery_path.parent
        if not directory.exists():return
        try:
            candidates=sorted(directory.glob('*.gologo'),key=lambda p:p.stat().st_mtime,reverse=True)
            for path in candidates:
                if path==self.recovery_path:continue
                lock=QLockFile(str(path)+'.lock')
                if not lock.tryLock(0):continue
                try:
                    answer=QMessageBox.question(self,'RECOVER WORK',f'A recovery checkpoint was found:\n{path}\n\nRecover it?',QMessageBox.Yes|QMessageBox.No,QMessageBox.Yes)
                    if answer!=QMessageBox.Yes:return
                    data=json.loads(path.read_text(encoding='utf-8'))
                    source=data.get('recovery_source') if isinstance(data,dict) else None
                    self._load_project_data(data,source if isinstance(source,str) else None,recovered=True)
                    if self.autosave():
                        path.unlink()
                    else:
                        QMessageBox.warning(self,'RECOVERY CHECKPOINT','Recovered work is open, but its new checkpoint could not be saved. The original checkpoint was retained.')
                    self.statusBar().showMessage('RECOVERED UNSAVED WORK',5000)
                    return
                finally:
                    lock.unlock()
        except (OSError,ValueError,TypeError,KeyError) as exc:
            QMessageBox.warning(self,'RECOVERY FAILED',str(exc))

    def closeEvent(self,event):
        if self._psd_import_pending:
            self.statusBar().showMessage('Wait for the PSD import to finish or cancel it before closing.',5000); event.ignore(); return
        if self._export_pending:
            self.statusBar().showMessage('Wait for the export to finish or cancel it before closing.',5000); event.ignore(); return
        if self._confirm_discard_or_save():
            self._clear_recovery(); event.accept()
        else: event.ignore()
    def toggle_grid(self,on):
        for item in self.grid_items: item.setVisible(on)
    def set_canvas_tone(self,value):
        value=max(0,min(100,int(value))); self.m.canvas_tone=value
        # Preserve the current near-black at zero, then travel smoothly to near-white.
        c=round(13+(242-13)*(value/100.0)); self.view.setBackgroundBrush(QColor(c,c,c))
        minor=round(36+(205-36)*(value/100.0)); major=round(53+(170-53)*(value/100.0))
        for item in self.grid_items:
            pen=item.pen(); is_major=abs(item.line().x1())%100==0 if item.line().x1()==item.line().x2() else abs(item.line().y1())%100==0
            g=major if is_major else minor; pen.setColor(QColor(g,g,g)); item.setPen(pen)
        if hasattr(self,'canvas_tone_value'): self.canvas_tone_value.setText(str(value))
        self.scene.update()
    def toggle_snap(self,on): self.view.snap_enabled=on
    def set_grid_spacing(self,value): self.view.grid_spacing=value
    def reset_object(self):
        self.item.setPos(0, 0)
        self.item.setTransform(QTransform())
        self.item.setRotation(0)
        self.item.setScale(1)
        self.refresh()
    def reset_view(self):
        self.view.resetTransform()
        self.view.centerOn(0, 0)
    def _export_bounds(self):
        visible=[obj for obj in self.objects if obj.visible]
        if not visible:return QRectF(-1,-1,2,2)
        rect=visible[0].item.sceneBoundingRect()
        for obj in visible[1:]:rect=rect.united(obj.item.sceneBoundingRect())
        pads=[max(12,o.model.outline*3,o.model.glow*4,abs(o.model.shadow)*2,o.model.echo*o.model.echo_dist+10,getattr(o.model,'extrude_depth',0)+18) for o in visible]
        pad=max(pads); return rect.adjusted(-pad,-pad,pad,pad)
    def _hide_export_extras(self):
        # Export the complete visible object stack. The previous implementation
        # preserved only the active object's item/effects and hid every other
        # scene item, which made PNG and SVG look like single-layer exports.
        state={'models':[], 'grid':[], 'selection':[]}
        for obj in self.objects:
            state['models'].append((obj.model,bool(getattr(obj.model,'exporting',False))))
            state['selection'].append((obj.item,obj.item.isSelected()))
            obj.model.exporting=True
            obj.item.setSelected(False)
            obj.item.update()
        # Grid and workspace guides are scene furniture, not artwork.
        for item in getattr(self,'grid_items',[]):
            state['grid'].append((item,item.isVisible()))
            item.setVisible(False)
        self.scene.update()
        return state
    def _restore_export_extras(self,state):
        for model,was_exporting in state.get('models',[]): model.exporting=was_exporting
        for item,was_selected in state.get('selection',[]):
            if item.scene() is self.scene:item.setSelected(was_selected); item.update()
        for item,was_visible in state.get('grid',[]):
            if item.scene() is self.scene:item.setVisible(was_visible)
        self.scene.update()
    def _trim_transparent_image(self,image):
        if image.isNull():return image,False
        left,top,right,bottom=alpha_bounds(image)
        if right<left or bottom<top:return image,False
        w,h=image.width(),image.height(); pad=max(2,round(min(w,h)*.006)); left=max(0,left-pad); top=max(0,top-pad); right=min(w-1,right+pad); bottom=min(h-1,bottom+pad)
        return image.copy(left,top,right-left+1,bottom-top+1),True

    def _alpha_bounds(self,rgba):
        return alpha_bounds(rgba)

    def _export_geometry(self,requested_scale=1,scene_rect=None):
        # Render the stable design canvas first, then trim its alpha. Projective
        # item transforms can make sceneBoundingRect approach infinity when a
        # perspective denominator crosses zero; using those bounds made valid
        # artwork shrink to invisible pixels in an otherwise transparent export.
        # The design canvas is owned by QGraphicsView via setSceneRect().
        # QGraphicsScene.sceneRect() auto-expands from item bounds and can become
        # pathological with projective transforms, so it is not the canvas.
        rect=QRectF(scene_rect if scene_rect is not None else self.view.sceneRect())
        if not rect.isValid() or rect.isEmpty():rect=QRectF(-500,-350,1000,700)
        scale=max(1,float(requested_scale)); raw_w=max(1,round(rect.width()*scale)); raw_h=max(1,round(rect.height()*scale))
        max_side=16384; max_pixels=80_000_000
        factor=min(1.0,max_side/raw_w,max_side/raw_h,math.sqrt(max_pixels/max(1,raw_w*raw_h)))
        w=max(1,round(raw_w*factor)); h=max(1,round(raw_h*factor))
        return rect,w,h,factor

    def _render_export_image_raw(self,requested_scale=1,scene_rect=None):
        rect,w,h,factor=self._export_geometry(requested_scale,scene_rect)
        image=QImage(w,h,QImage.Format_ARGB32_Premultiplied)
        if image.isNull():raise MemoryError(f'Could not allocate the export image ({w} x {h} pixels).')
        image.fill(Qt.transparent); state=self._hide_export_extras(); painter=QPainter()
        try:
            if not painter.begin(image):raise RuntimeError(f'Qt could not start the raster painter for {w} x {h}.')
            painter.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing|QPainter.SmoothPixmapTransform)
            self.scene.render(painter,QRectF(0,0,w,h),rect,Qt.IgnoreAspectRatio)
        finally:
            if painter.isActive():painter.end()
            self._restore_export_extras(state)
        return image,factor

    def _render_export_image(self,requested_scale=1):
        image,factor=self._render_export_image_raw(requested_scale,self.export_crop)
        image=prepare_export_image(image,self.trim_check.isChecked())
        return image,image.width(),image.height(),factor

    def _render_psd_layers(self,requested_scale=1):
        rect,w,h,factor=self._export_geometry(requested_scale,self.export_crop)
        state=self._hide_export_extras(); visibility=[(obj.item,obj.item.isVisible()) for obj in self.objects]
        layers=[]; total_pixels=0
        try:
            for item,_ in visibility:item.setVisible(False)
            for obj in self.objects:
                obj.item.setVisible(True)
                bounds=obj.item.sceneBoundingRect().united(obj.item.mapToScene(obj.item.childrenBoundingRect()).boundingRect()).intersected(rect)
                if bounds.isEmpty():
                    layer=QImage(1,1,QImage.Format_ARGB32_Premultiplied); layer.fill(Qt.transparent); x0=y0=0
                else:
                    x0=max(0,math.floor((bounds.left()-rect.left())*w/rect.width())-2)
                    y0=max(0,math.floor((bounds.top()-rect.top())*h/rect.height())-2)
                    x1=min(w,math.ceil((bounds.right()-rect.left())*w/rect.width())+2)
                    y1=min(h,math.ceil((bounds.bottom()-rect.top())*h/rect.height())+2)
                    lw=max(1,x1-x0); lh=max(1,y1-y0); total_pixels+=lw*lh
                    if total_pixels>120_000_000:raise MemoryError('PSD layers are too large to render together. Reduce the export scale or crop.')
                    layer=QImage(lw,lh,QImage.Format_ARGB32_Premultiplied)
                    if layer.isNull():raise MemoryError(f'Could not allocate PSD layer ({lw} x {lh} pixels).')
                    layer.fill(Qt.transparent)
                    source=QRectF(rect.left()+x0*rect.width()/w,rect.top()+y0*rect.height()/h,lw*rect.width()/w,lh*rect.height()/h)
                    painter=QPainter(layer)
                    if not painter.isActive():raise RuntimeError('Could not render a PSD layer.')
                    try:
                        painter.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing|QPainter.SmoothPixmapTransform)
                        self.scene.render(painter,QRectF(0,0,lw,lh),source,Qt.IgnoreAspectRatio)
                    finally:painter.end()
                layers.append((obj.name,obj.visible,layer,x0,y0))
                obj.item.setVisible(False)
        finally:
            for item,was_visible in visibility:item.setVisible(was_visible)
            self._restore_export_extras(state)
        return layers,QSize(w,h),factor

    def preview_export(self):
        if self._export_pending:
            self.statusBar().showMessage('Wait for the current export to finish.',3000); return
        try:
            image,_=self._render_export_image_raw(1)
            scene=self.view.sceneRect(); crop=self.export_crop or scene
            x=round((crop.left()-scene.left())*image.width()/scene.width()); y=round((crop.top()-scene.top())*image.height()/scene.height())
            width=round(crop.width()*image.width()/scene.width()); height=round(crop.height()*image.height()/scene.height())
            dialog=ExportPreviewDialog(image,QRect(x,y,width,height),self)
            if dialog.exec()!=QDialog.Accepted:return
            selected=dialog.preview.crop
            self.export_crop=QRectF(scene.left()+selected.x()*scene.width()/image.width(),scene.top()+selected.y()*scene.height()/image.height(),selected.width()*scene.width()/image.width(),selected.height()*scene.height()/image.height())
            self.statusBar().showMessage(f'EXPORT CROP  /  {selected.width()} x {selected.height()} canvas pixels',5000)
        except (ValueError,RuntimeError,MemoryError) as exc:
            QMessageBox.critical(self,'PREVIEW FAILED',str(exc))

    def export_png(self):
        path,_=QFileDialog.getSaveFileName(self,'Export Transparent PNG','GoLoGo.png','PNG Image (*.png)')
        if not path:return
        if not path.lower().endswith('.png'):path+='.png'
        self._start_export(path,'PNG')

    def export_jpeg(self):
        path,_=QFileDialog.getSaveFileName(self,'Export JPEG','GoLoGo.jpg','JPEG Image (*.jpg *.jpeg)')
        if not path:return
        if not path.lower().endswith(('.jpg','.jpeg')):path+='.jpg'
        background=QColorDialog.getColor(QColor('white'),self,'JPEG background color')
        if background.isValid():self._start_export(path,'JPEG',background)

    def export_svg(self):
        path,_=QFileDialog.getSaveFileName(self,'Export Flattened SVG','GoLoGo.svg','SVG Image (*.svg)')
        if not path:return
        if not path.lower().endswith('.svg'):path+='.svg'
        self._start_export(path,'SVG')

    def export_psd(self):
        path,_=QFileDialog.getSaveFileName(self,'Export Layered Photoshop File','GoLoGo.psd','Photoshop File (*.psd)')
        if not path:return
        if not path.lower().endswith('.psd'):path+='.psd'
        self._start_export(path,'PSD')

    def _start_export(self,path,kind,background=None):
        if self._export_pending:
            self.statusBar().showMessage('An export is already in progress.',3000); return
        self._export_pending=True
        self._export_progress=QProgressDialog('Rendering artwork (cannot cancel this step)...',None,0,0,self)
        self._export_progress.setWindowTitle('EXPORT'); self._export_progress.setWindowModality(Qt.NonModal)
        self._export_progress.setMinimumDuration(0); self._export_progress.setAutoClose(False); self._export_progress.show()
        QTimer.singleShot(0,lambda:self._begin_export(path,kind,background))

    def _begin_export(self,path,kind,background=None):
        try:
            if kind=='PSD':
                layers,size,factor=self._render_psd_layers(self.export_scale.value()); image=None
            else:
                image,factor=self._render_export_image_raw(self.export_scale.value(),self.export_crop); layers=None; size=None
            self._export_worker=ExportWorker(image,path,kind,self.trim_check.isChecked(),factor,self,layers,size,background)
            self._export_progress.setLabelText('Trimming and encoding artwork...')
            self._export_progress.setCancelButton(QPushButton('Cancel'))
            self._export_progress.canceled.connect(self._export_worker.cancel)
            self._export_worker.result.connect(lambda status,message,w,h,scale:self._export_result(path,kind,status,message,w,h,scale))
            self._export_worker.finished.connect(self._export_finished)
            self._export_worker.start()
        except Exception as exc:
            self._export_pending=False; self._export_progress.close(); QMessageBox.critical(self,'EXPORT FAILED',str(exc))

    def _export_result(self,path,kind,status,message,w,h,factor):
        if status=='error': QMessageBox.critical(self,'EXPORT FAILED',message)
        elif status=='cancelled': self.statusBar().showMessage('EXPORT CANCELLED',5000)
        else:
            note='' if factor>=.999 else f'  /  SAFELY SCALED TO {w} x {h}'
            self.statusBar().showMessage(f'{kind} EXPORTED  /  {path}{note}',6000)

    def _export_finished(self):
        worker=self._export_worker; self._export_worker=None; self._export_pending=False
        self._export_progress.close()
        if worker:worker.deleteLater()

    def apply_screen_aware_layout(self):
        screen=self.screen() or QApplication.primaryScreen()
        if not screen:return
        w=max(900,self.spl.width())
        left=325 if w>=1500 else max(220,int(w*.18)); right=330 if w>=1500 else max(260,int(w*.19)); center=max(360,w-left-right-24)
        self.spl.setSizes([0,left,center,right,0])

    def pick_color(self,attr):
        d=ColorStation(getattr(self.m,attr),self)
        if d.exec(): setattr(self.m,attr,d.c.name()); self.refresh()
    def refresh(self):
        self.item.update()
        if self.extrude_item:self.extrude_item.update()
        if self.edge_overlay:self.edge_overlay.update()

if __name__=='__main__':
    app=QApplication(sys.argv)
    w=Main()
    w.showMaximized()
    QTimer.singleShot(0,w.apply_screen_aware_layout)
    QTimer.singleShot(0,w.offer_recovery)
    sys.exit(app.exec())
