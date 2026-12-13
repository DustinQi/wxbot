from __future__ import annotations

from typing import Any

from bridge.models import OcrRow


def row_from_bbox(
    text: str,
    nx: float,
    ny: float,
    nw: float,
    nh: float,
    image_width: int,
    image_height: int,
    confidence: float = 1.0,
) -> OcrRow:
    return OcrRow(
        text=text,
        x=nx * image_width,
        y=(1.0 - ny - nh) * image_height,
        w=nw * image_width,
        h=nh * image_height,
        confidence=confidence,
    )


def recognize(image: Any) -> list[OcrRow]:
    import Vision
    from Quartz import CGImageGetHeight, CGImageGetWidth

    width = int(CGImageGetWidth(image))
    height = int(CGImageGetHeight(image))

    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(
        image, {}
    )
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setRecognitionLanguages_(["zh-Hans", "en-US"])
    request.setUsesLanguageCorrection_(True)

    outcome = handler.performRequests_error_([request], None)
    ok = outcome[0] if isinstance(outcome, tuple) else outcome
    if not ok:
        return []

    rows: list[OcrRow] = []
    for observation in request.results() or []:
        candidates = observation.topCandidates_(1)
        if not candidates:
            continue
        candidate = candidates[0]
        text = str(candidate.string())
        if not text.strip():
            continue
        try:
            confidence = float(candidate.confidence())
        except Exception:
            confidence = 1.0
        bbox = observation.boundingBox()
        rows.append(
            row_from_bbox(
                text,
                bbox.origin.x,
                bbox.origin.y,
                bbox.size.width,
                bbox.size.height,
                width,
                height,
                confidence,
            )
        )
    return rows
