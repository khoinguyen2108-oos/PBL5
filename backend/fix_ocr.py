"""Patch lpr_pipeline.py: thay PaddleOCR bang EasyOCR."""
content = open('lpr_pipeline.py', encoding='utf-8').read()

# ── 1. Replace _get_ocr ──────────────────────────────────────
start = content.find('def _get_ocr():')
end   = content.find('\ndef _get_yolo():', start)
print(f'_get_ocr block: chars {start}-{end}')

new_get_ocr = (
    'def _get_ocr():\n'
    '    """\n'
    '    Lazy-load EasyOCR reader.\n'
    '    Model CRNN: ResNet feature extractor + BiLSTM + CTC decoder.\n'
    '    """\n'
    '    global _ocr_reader\n'
    '    if _ocr_reader is None:\n'
    '        import easyocr\n'
    '        logger.info("Dang tai EasyOCR...")\n'
    '        _ocr_reader = easyocr.Reader(["en"], gpu=False, verbose=False)\n'
    '        logger.info("EasyOCR san sang.")\n'
    '    return _ocr_reader\n'
)

content = content[:start] + new_get_ocr + content[end:]
print('Replaced _get_ocr OK')

# ── 2. Replace ocr_plate ─────────────────────────────────────
start2 = content.find('def ocr_plate(')
# find the next double-newline + comment or def at same level
end2   = content.find('\n\n# ', start2 + 10)
print(f'ocr_plate block: chars {start2}-{end2}')

new_ocr = (
    'def ocr_plate(plate_img):\n'
    '    """Nhan dien ky tu bien so dung EasyOCR (CRNN).\n'
    '    Tra ve list[(text, confidence)].\n'
    '    """\n'
    '    reader = _get_ocr()\n'
    '    if reader is None:\n'
    '        return []\n'
    '    allowlist = "ABCDEFGHKLMNPRSTUVXYZ0123456789-."\n'
    '    if len(plate_img.shape) == 2:\n'
    '        img_in = cv2.cvtColor(plate_img, cv2.COLOR_GRAY2BGR)\n'
    '    else:\n'
    '        img_in = plate_img\n'
    '    try:\n'
    '        res = reader.readtext(img_in, allowlist=allowlist, detail=1,\n'
    '                              paragraph=False, min_size=10)\n'
    '        return [(t.upper().strip(), c) for (_, t, c) in res\n'
    '                if c >= OCR_MIN_CONFIDENCE and t.strip()]\n'
    '    except Exception as exc:\n'
    '        logger.warning("EasyOCR error: %s", exc)\n'
    '        return []\n'
)

content = content[:start2] + new_ocr + content[end2:]
print('Replaced ocr_plate OK')

open('lpr_pipeline.py', 'w', encoding='utf-8').write(content)
print('File saved successfully.')
