"""Experimental delivery frames for the already-filtered CLI result."""
import hashlib
import json

MAX_BYTES = 32000
MAX_UNITS = 8000


def boundary(text, lo, hi):
    """Prefer complete lines. Never normalize whitespace or split UTF-8 bytes."""
    pos = text.rfind('\n', lo, hi)
    return pos + 1 if pos >= 0 else hi


def split_body(text, count):
    # Reserve space for the three transport markers. Raw bytes and BPE tokens
    # have different limits, especially for English prose and long code blocks.
    while text:
        end = len(text[:MAX_BYTES-192].encode()[:MAX_BYTES-192].decode('utf8', 'ignore'))
        if count(text[:end]) > MAX_UNITS-192:
            lo, hi = 1, end
            while lo + 1 < hi:
                mid = (lo + hi) // 2
                if count(text[:mid]) <= MAX_UNITS-192:
                    lo = mid
                else:
                    hi = mid
            end = lo
        if end < len(text):
            end = boundary(text, end//2, end)
        yield text[:end]
        text = text[end:]


def frame(body, batch, number, total):
    key = f'{batch} {number}/{total}'
    # Keep a middle checkpoint even if the tool retains both ends.
    middle = boundary(body, len(body)//3, len(body)//2)
    return (f'<<<H13 {key}>>>\n{body[:middle]}\n<<<MID {key}>>>\n'
            f'{body[middle:]}\n<<<END {key}>>>')


def checksum(text):
    # Non-cryptographic link check shared with the JS transport.
    value = 0
    for char in text:
        value = (31*value + ord(char)) & 0xffffffff
    return value


def deliver(text, count, part=None, snapshot=None):
    pieces = list(split_body(text, count))
    digest = hashlib.sha256()
    for piece in pieces:
        digest.update(piece.encode() + b'\0')
    batch = digest.hexdigest()[:16]
    if snapshot is not None and snapshot != batch:
        raise ValueError('会话或分段已变化，停止补取，请重新恢复')
    if part is not None and not 1 <= part <= len(pieces):
        raise ValueError('分段编号超出范围')
    frames = []
    for number, body in enumerate(pieces, 1):
        if part is not None and number != part:
            continue
        item = frame(body, batch, number, len(pieces))
        if len(item.encode()) > MAX_BYTES or count(item) > MAX_UNITS:
            raise ValueError('分段超限，请缩小预算')
        if part is not None:
            return item
        frames.append([item, checksum(item)])
    return json.dumps(dict(batch=batch, total=len(frames), parts=frames),
                      ensure_ascii=False, separators=(',', ':'))
