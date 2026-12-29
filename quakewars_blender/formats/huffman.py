"""Decoder for id Tech's adaptive Huffman stream (``idCompressor_Huffman``).

The codec is the FGK adaptive tree inherited from Quake III. The order in which
equal-weight nodes trade places decides every later code, so the tree and list
updates below keep the original statement order, including its edge cases.

Nodes are integers indexing parallel lists. ``prv``/``nxt`` link them in weight
order and ``leader[w]`` is the last node of weight ``w`` in that order.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

_NYT = 256
_INTERNAL = 257
_NODES = 768


def decompress(
    data: bytes,
    length: int,
    *,
    on_chunk: Callable[[bytearray], bool] | None = None,
    chunk: int = 1 << 16,
) -> bytes:
    """Decode up to ``length`` bytes from ``data``.

    ``on_chunk(buffer)`` runs every ``chunk`` output bytes with the live output
    buffer; returning True stops early.
    """
    if length <= 0 or not data:
        return b""
    bits = np.unpackbits(np.frombuffer(data, dtype=np.uint8), bitorder="little").tobytes()
    # Zero padding lets the hot loop skip bounds checks; overruns are caught below.
    nbits = len(bits)
    bits += bytes(512)
    pos = 0

    left = [-1] * _NODES
    right = [-1] * _NODES
    parent = [-1] * _NODES
    weight = [0] * _NODES
    symbol = [_INTERNAL] * _NODES
    # The extra slot is a sentinel, so index -1 always has a weight that matches nothing.
    weight.append(-1)
    nxt = [-1] * (_NODES + 1)
    prv = [-1] * (_NODES + 1)
    leader: dict[int, int] = {}
    loc = [-1] * 256

    root = nyt = 0
    symbol[nyt] = _NYT
    used = 1
    out = bytearray()
    append = out.append
    produced = 0
    stop = min(chunk, length) if on_chunk is not None else length

    while produced < length:
        node = root
        ch = symbol[node]
        while ch == _INTERNAL:
            node = right[node] if bits[pos] else left[node]
            pos += 1
            ch = symbol[node]
        if ch == _NYT:
            ch = 0
            for bit in bits[pos:pos + 8]:
                ch = (ch << 1) | bit
            pos += 8
        if pos > nbits:
            break
        append(ch)
        produced += 1

        node = loc[ch]
        if node < 0:
            # First use of this byte: split the NYT node into (NYT, leaf).
            leaf, inner = used, used + 1
            used += 2
            symbol[leaf] = ch
            loc[ch] = leaf
            weight[leaf] = weight[inner] = 1
            after = nxt[nyt]
            nxt[inner] = after
            if after >= 0:
                prv[after] = inner
            if after < 0 or weight[after] != 1:
                leader[1] = inner
            nxt[leaf], prv[inner] = inner, leaf
            nxt[nyt], prv[leaf] = leaf, nyt
            node = parent[nyt]
            if node < 0:
                root = inner
            elif left[node] == nyt:
                left[node] = inner
            else:
                right[node] = inner
            left[inner], right[inner] = nyt, leaf
            parent[inner] = node
            parent[nyt] = parent[leaf] = inner

        path = []
        while node >= 0:
            w = weight[node]
            up = parent[node]
            if weight[nxt[node]] == w:
                lead = leader[w]
                if lead != up:
                    other = parent[lead]
                    if other < 0:
                        root = node
                    elif left[other] == lead:
                        left[other] = node
                    else:
                        right[other] = node
                    if up < 0:
                        root = lead
                    elif left[up] == node:
                        left[up] = lead
                    else:
                        right[up] = lead
                    parent[lead], parent[node] = up, other
                    up = other
                _swap_list(nxt, prv, lead, node)
            before = prv[node]
            if weight[before] == w:
                leader[w] = before
            else:
                del leader[w]
            w += 1
            weight[node] = w
            if weight[nxt[node]] != w:
                leader[w] = node
            path.append(node)
            node = up

        # The original does this while unwinding its recursion.
        for node in reversed(path):
            up = parent[node]
            if up >= 0 and prv[node] == up:
                _swap_list(nxt, prv, node, up)
                w = weight[node]
                if leader[w] == node:
                    leader[w] = up

        if produced >= stop:
            if produced < length and on_chunk(out):
                break
            stop = min(stop + chunk, length)
    return bytes(out)


def _swap_list(nxt: list[int], prv: list[int], a: int, b: int) -> None:
    nxt[a], nxt[b] = nxt[b], nxt[a]
    prv[a], prv[b] = prv[b], prv[a]
    if nxt[a] == a:
        nxt[a] = b
    if nxt[b] == b:
        nxt[b] = a
    if prv[a] == a:
        prv[a] = b
    if prv[b] == b:
        prv[b] = a
    if nxt[a] >= 0:
        prv[nxt[a]] = a
    if nxt[b] >= 0:
        prv[nxt[b]] = b
    if prv[a] >= 0:
        nxt[prv[a]] = a
    if prv[b] >= 0:
        nxt[prv[b]] = b
