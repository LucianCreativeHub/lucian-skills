"""Offline o200k_base ordinary text counts. See ../THIRD_PARTY.md."""
import binascii
import hashlib
import heapq
import re
import unicodedata
import zlib
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).with_name('o200k.zlib')
SHA256 = '6ad2bade2e0d1e60468ba5d29fcd4fee1f6a8b43e97f98a46043c08ab35eea7c'

# Python re lacks Unicode property escapes. Project each character to one
# representative, then use the match offsets on the original string.
# @ = Lo/Lm, ~ = combining mark (also allowed in the punctuation branch).
_SUFFIX = r"(?i:'s|'t|'re|'ve|'m|'ll|'d)?"
_PATTERN = re.compile('|'.join([
    r'[^\r\nA-Za-z@0-9]?[A-Z@~]*[a-z@~]+' + _SUFFIX,
    r'[^\r\nA-Za-z@0-9]?[A-Z@~]+[a-z@~]*' + _SUFFIX,
    r'[0-9]{1,3}', r' ?[^\sA-Za-z@0-9]+[\r\n/]*',
    r'\s*[\r\n]+', r'\s+(?!\S)', r'\s+',
]))


@lru_cache(8192)
def _symbol(ch):
    if ch in "\r\n /'" or ch.isascii() and ch.isalnum():
        return ch
    kind = unicodedata.category(ch)
    if kind in ('Lu', 'Lt'):
        return 'X'
    if kind == 'Ll':
        return 's' if ch == 'ſ' else 'x'
    if kind.startswith('L'):
        return '@'
    if kind.startswith('M'):
        return '~'
    if kind.startswith('N'):
        return '0'
    if ch.isspace() and ch not in '\x1c\x1d\x1e\x1f':
        return '\t'
    return '!'


def _merges(data, ranks):
    """Merge the lowest-ranked pair, breaking ties at the leftmost byte."""
    if data in ranks:
        return 1
    n = len(data)
    prev = list(range(-1, n))
    nxt = list(range(1, n + 1))
    queue = []

    def offer(i):
        j = nxt[i]
        if j < n:
            end = nxt[j]
            rank = ranks.get(data[i:end])
            if rank is not None:
                heapq.heappush(queue, (rank, i, j, end))

    for i in range(n - 1):
        offer(i)
    total = n
    while queue:
        _, i, j, end = heapq.heappop(queue)
        if nxt[i] != j or nxt[j] != end:
            continue
        nxt[i] = end
        nxt[j] = -1
        total -= 1
        if end < n:
            prev[end] = i
            offer(i)
        if prev[i] >= 0:
            offer(prev[i])
    return total


@lru_cache(1)
def load_counter():
    packed = DATA.read_bytes()
    if hashlib.sha256(packed).hexdigest() != SHA256:
        raise ValueError('o200k vocabulary checksum mismatch')
    ranks = {binascii.a2b_base64(word): rank
             for rank, word in enumerate(zlib.decompress(packed).split())}

    @lru_cache(8192)
    def short(piece):
        return _merges(piece.encode(), ranks)

    def count(text):
        projected = ''.join(map(_symbol, text))
        total = 0
        for match in _PATTERN.finditer(projected):
            piece = text[match.start():match.end()]
            total += short(piece) if len(piece) <= 128 else _merges(piece.encode(), ranks)
        return total

    return count
