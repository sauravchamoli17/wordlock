"""Cut the speaker out of the footage and find their face. Local: Apple Vision on a Mac, else the bundled models."""
import os
import sys
from pathlib import Path

import cv2
import numpy as np

from .media import Writer, frames

os.environ.setdefault("GLOG_minloglevel", "3")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
MODELS = Path(__file__).resolve().parents[2] / "assets" / "models"


class Vision:
    name = "Apple Vision"

    def __init__(self):
        import Quartz
        import Vision as V
        self.Q, self.V = Quartz, V
        self.seg = V.VNGeneratePersonSegmentationRequest.alloc().initWithCompletionHandler_(None)
        self.seg.setQualityLevel_(V.VNGeneratePersonSegmentationRequestQualityLevelBalanced)
        self.seg.setOutputPixelFormat_(1278226488)       # 'L008', 8-bit grey
        self.face = V.VNDetectFaceRectanglesRequest.alloc().initWithCompletionHandler_(None)
        self.handler = V.VNSequenceRequestHandler.alloc().init()

    def __call__(self, rgb):
        Q, V = self.Q, self.V
        h, w = rgb.shape[:2]
        rgba = cv2.cvtColor(rgb, cv2.COLOR_RGB2RGBA)
        data = Q.CFDataCreate(None, rgba.tobytes(), rgba.size)
        img = Q.CGImageCreate(w, h, 8, 32, w * 4, Q.CGColorSpaceCreateDeviceRGB(), Q.kCGImageAlphaNoneSkipLast,
                              Q.CGDataProviderCreateWithCFData(data), None, False, Q.kCGRenderingIntentDefault)
        ok, err = self.handler.performRequests_onCGImage_error_([self.seg, self.face], img, None)
        if not ok:
            raise RuntimeError(str(err))
        res = self.seg.results()
        mask = np.zeros((h, w), np.uint8)
        if res:
            pb = res[0].pixelBuffer()
            Q.CVPixelBufferLockBaseAddress(pb, 1)
            mh, mw, row = Q.CVPixelBufferGetHeight(pb), Q.CVPixelBufferGetWidth(pb), Q.CVPixelBufferGetBytesPerRow(pb)
            base = Q.CVPixelBufferGetBaseAddress(pb)
            raw = np.frombuffer(base.as_buffer(mh * row) if hasattr(base, "as_buffer") else base[: mh * row], np.uint8)
            mask = cv2.resize(raw.reshape(mh, row)[:, :mw].copy(), (w, h), interpolation=cv2.INTER_LINEAR)
            Q.CVPixelBufferUnlockBaseAddress(pb, 1)
        faces = []
        for f in self.face.results() or []:
            b = f.boundingBox()
            faces.append((b.origin.x, 1 - b.origin.y - b.size.height, b.size.width, b.size.height))
        return mask, faces


class MediaPipe:
    name = "MediaPipe"

    def __init__(self):
        import mediapipe as mp
        from mediapipe.tasks import python as tasks
        from mediapipe.tasks.python import vision
        self.mp = mp

        def base(f):
            return tasks.BaseOptions(model_asset_buffer=(MODELS / f).read_bytes())
        self.seg = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
            base_options=base("selfie_segmenter.tflite"), output_confidence_masks=True, output_category_mask=False))
        self.face = vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(
            base_options=base("blaze_face_short_range.tflite"), min_detection_confidence=0.5))
        self.last, self.count = None, 0

    def __call__(self, rgb):
        h, w = rgb.shape[:2]
        img = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        m = np.squeeze(self.seg.segment(img).confidence_masks[-1].numpy_view()).astype(np.float32)
        m = guided(rgb, cv2.resize(m, (w, h)))
        return (np.clip(m, 0, 1) * 255).astype(np.uint8), self.faces(rgb)

    def find(self, rgb, x0, y0, side):
        """Faces inside one square of the frame, in whole-frame fractions."""
        h, w = rgb.shape[:2]
        part = np.ascontiguousarray(rgb[y0:y0 + side, x0:x0 + side])
        out = []
        for d in self.face.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=part)).detections:
            b = d.bounding_box
            out.append(((b.origin_x + x0) / w, (b.origin_y + y0) / h, b.width / w, b.height / h, d.categories[0].score))
        return out

    def faces(self, rgb):
        """The bundled model only sees faces that fill a good part of its view, so look closer where a face was
        last seen, and search the frame in overlapping squares when it is lost."""
        h, w = rgb.shape[:2]
        found = []
        if self.last:
            x, y, fw, fh = self.last
            side = int(min(h, w, max(96, 3.2 * fw * w)))
            found = self.find(rgb, int(min(w - side, max(0, (x + fw / 2) * w - side / 2))),
                              int(min(h - side, max(0, (y + fh / 2) * h - side / 2))), side)
        sure = found and max(f[4] for f in found) > 0.8
        if self.count % 30 == 0 or not sure and (self.last or self.count % 5 == 0):
            for part in (1.0, 0.6, 0.4):
                side = int(min(h, w) * part)
                for y0 in np.linspace(0, h - side, max(1, round((h / side - 1) * 2) + 1)).astype(int):
                    for x0 in np.linspace(0, w - side, max(1, round((w / side - 1) * 2) + 1)).astype(int):
                        found += self.find(rgb, int(x0), int(y0), side)
                if found:
                    break
        self.count += 1
        if not found:
            self.last = None
            return []
        best = max(found, key=lambda f: f[4] ** 3 * (f[2] * f[3]) ** 0.12)     # sure first, large second
        self.last = best[:4]
        return [self.last]


def guided(rgb, m, r=9, eps=2e-4):
    """Edge-aware refinement: the small model gives soft blobs, the picture knows where the hair ends."""
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    k = (2 * r + 1, 2 * r + 1)
    mg, mm = cv2.blur(g, k), cv2.blur(m, k)
    a = (cv2.blur(g * m, k) - mg * mm) / (cv2.blur(g * g, k) - mg * mg + eps)
    b = mm - a * mg
    return cv2.blur(a, k) * g + cv2.blur(b, k)


def backend(want="auto"):
    """The best cut-out tool that runs here, or None."""
    tries = [Vision, MediaPipe] if sys.platform == "darwin" else [MediaPipe]
    if want == "mediapipe":
        tries = [MediaPipe]
    why = []
    for cls in tries:
        try:
            tool = cls()
            tool(np.zeros((90, 160, 3), np.uint8))     # prove it runs, not just that it imports
            backend.why = why
            return tool
        except Exception as e:
            why.append(f"{cls.name}: {str(e)[:120]}")
    backend.why = why
    return None


def wall(rgb, mask, face):
    """How busy the strip above the speaker is (0 = one flat tone). A plain wall can be extended upwards."""
    h, w = mask.shape
    reach = 0.19 * w if w > h else w
    mid = (face[0] + face[2] / 2) * w
    a, b = int(max(0, mid - reach)), int(min(w, mid + reach))
    k = max(2, int(0.012 * h))
    strip = cv2.cvtColor(rgb[:k, a:b], cv2.COLOR_RGB2GRAY).astype(np.float32).mean(0)
    if (mask[:k, a:b] > 60).mean() > 0.02 or len(strip) < 8:
        return 99.0                                          # the head touches the top edge
    return round(float(np.abs(np.diff(cv2.blur(strip.reshape(1, -1), (9, 1)).ravel())).max() * 4 + strip.std() * 0.35), 1)


def drop_wall(masks, thumbs):
    """The model sometimes takes a piece of the room (a logo, a lamp) for the speaker, for a frame or a second.
    What the room looks like is known from the frames where the same spot was room, so a spot that still looks
    like it is room. Dark spots are left alone: dark hair in front of a dark wall looks the same too."""
    if len(masks) < 10:
        return masks
    th, tw = thumbs[0].shape[:2]
    low = np.array([cv2.resize(m, (tw, th), interpolation=cv2.INTER_AREA) for m in masks])
    pics = np.array(thumbs, np.float32)
    room = low < 25
    often = room.mean(0) > 0.5
    pics_room = np.where(room[..., None], pics, np.nan)
    plate = np.zeros((th, tw, 3), np.float32)
    if not often.any():
        return masks
    plate[often] = np.nanmedian(pics_room[:, often], axis=0)
    known = often & (plate.max(-1) > 45)
    out = []
    for m, l, pic in zip(masks, low, pics):
        off = np.abs(pic - plate).max(-1)
        hit = cv2.morphologyEx((known & (l > 25) & (off < 14)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        if hit.any():
            grown = cv2.dilate(hit, np.ones((5, 5), np.uint8)) & (often & (off < 28)).astype(np.uint8)
            keep = 1 - cv2.resize(cv2.blur(np.maximum(hit, grown).astype(np.float32), (3, 3)), m.shape[::-1], interpolation=cv2.INTER_LINEAR)
            m = (m * np.clip(keep * 1.6 - 0.6, 0, 1)).astype(np.uint8)
        out.append(m)
    return out


def crumbs(mask, least=0.0012):
    """Specks far too small to be a hand."""
    n, lab, st, _ = cv2.connectedComponentsWithStats((mask > 12).astype(np.uint8))
    small = [k for k in range(1, n) if st[k, 4] < least * mask.size]
    return np.where(np.isin(lab, small), 0, mask).astype(np.uint8) if small else mask


def scan(job):
    """One stretch of footage: write its matte, return a face and head-top per frame."""
    proxy, w, h, mw, mh, first, count, fps, out, want = job
    cv2.setNumThreads(1)
    tool = backend(want)
    wr = Writer(out, mw, mh, fps, gray=True)
    rows, prev, masks, thumbs = [], None, [], []
    for rgb in frames(proxy, w, h, first, count, fps):
        small = cv2.resize(rgb, (mw, mh), interpolation=cv2.INTER_AREA)
        if tool is None:
            mask, faces = np.zeros((mh, mw), np.uint8), []
        else:
            mask, faces = tool(small)
        soft = mask.astype(np.float32)
        if prev is not None and np.abs(soft - prev).mean() < 12:       # steady shot: calm the edge flicker
            soft = 0.7 * soft + 0.3 * prev
        prev = soft
        m = soft / 255
        m = np.clip((m - 0.12) / 0.76, 0, 1)
        out_mask = (m * 255).astype(np.uint8)
        masks.append(out_mask)
        thumbs.append(cv2.resize(small, (mw // 4, mh // 4), interpolation=cv2.INTER_AREA))
        face = max(faces, key=lambda f: f[2] * f[3]) if faces else None
        top = None
        if face:
            x0, x1 = int((face[0] + 0.2 * face[2]) * mw), int((face[0] + 0.8 * face[2]) * mw)
            col = (out_mask[:, max(0, x0):max(x0 + 1, x1)] > 128).mean(1)
            hit = np.where(col > 0.4)[0]
            top = float(hit[0]) / mh if len(hit) else face[1]
        rows.append([*map(lambda v: round(float(v), 4), face), round(top, 4), wall(small, out_mask, face)] if face else None)
    for m in drop_wall(masks, thumbs):
        wr.write(crumbs(m))
    wr.close()
    return first, rows, tool.name if tool else "none"
