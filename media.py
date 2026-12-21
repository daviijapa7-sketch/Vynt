"""Bounded raster decoding for the closed Alpha pilot. No original upload is retained."""
import io, base64, binascii, hashlib, warnings, threading
from PIL import Image, ImageOps, UnidentifiedImageError, PngImagePlugin
MAX_BYTES=3*1024*1024
MAX_BODY=4*1024*1024+1024
MAX_PIXELS=16_000_000
MAX_SIDE=6000
# PNG ancillary text chunks are not needed for listings. Bound decompressed metadata.
PngImagePlugin.MAX_TEXT_CHUNK=256*1024
PngImagePlugin.MAX_TEXT_MEMORY=1024*1024
MAX_PHOTOS=5
MAX_ACCOUNT_BYTES=100*1024*1024
SLOTS=threading.BoundedSemaphore(2)
class MediaError(ValueError):pass
class MediaBusy(RuntimeError):pass

def jpeg(im,side,ceiling):
    im=im.copy(); im.thumbnail((side,side),Image.Resampling.LANCZOS)
    for q in (87,78,68,55):
        out=io.BytesIO();im.save(out,format='JPEG',quality=q,exif=b'',icc_profile=None,optimize=True)
        if out.tell()<=ceiling:return out.getvalue(),im.size
    raise MediaError('Imagem excede o limite de saída')

def process(encoded):
    if not isinstance(encoded,str) or not 1<=len(encoded)<=4*((MAX_BYTES+2)//3):raise MediaError('Foto excede 3 MiB ou é inválida')
    try:raw=base64.b64decode(encoded,validate=True)
    except (ValueError,binascii.Error):raise MediaError('Foto inválida') from None
    if not 1<=len(raw)<=MAX_BYTES:raise MediaError('Foto excede 3 MiB ou é inválida')
    if not SLOTS.acquire(blocking=False):raise MediaBusy('Processamento ocupado; tente novamente')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP']) as im:
                w,h=im.size
                if w<1 or h<1 or max(w,h)>MAX_SIDE or w*h>MAX_PIXELS:raise MediaError('Dimensões excedem o limite')
                if getattr(im,'n_frames',1)!=1:raise MediaError('Imagens animadas não são aceitas')
                im.verify()
            with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP']) as im:
                im.load();im=ImageOps.exif_transpose(im)
                # Reconstruct pixels into a fresh image; discard all source metadata.
                rgba=im.convert('RGBA');rgb=Image.new('RGB',rgba.size,'white');rgb.paste(rgba,mask=rgba.getchannel('A'))
                large,(w,h)=jpeg(rgb,1600,1_500_000);thumb,_=jpeg(rgb,480,200_000)
                return large,thumb,w,h,hashlib.sha256(large).hexdigest()
    except (UnidentifiedImageError,OSError,SyntaxError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning) as e:
        if isinstance(e,MediaError):raise
        raise MediaError('Formato ou conteúdo de imagem inválido') from None
    finally:SLOTS.release()
