"""ETQW compiled declarations (``generated/declb``).

Decls are stored as token streams. Each entry is Huffman-packed and holds 16-bit
indices into ``globaltokens.cacheb``; a few entries carry a private table.
"""

from __future__ import annotations

import re
import struct
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from .binreader import BinReader, FormatError
from .huffman import decompress
from .vfs import GameFS

DECL_ROOT = "generated/declb/"
TOKEN_CACHE = DECL_ROOT + "globaltokens.cacheb"

_LEXB_HEADER = b"\x06\x00\x00\x00LEXB01"

TT_STRING = 1
TT_LITERAL = 2
TT_NUMBER = 3
TT_NAME = 4
TT_PUNCTUATION = 5


class Token(NamedTuple):
    text: str
    type: int
    lines_crossed: int = 0
    space_before: bool = True


class DeclError(ValueError):
    pass


def _read_token_table(reader: BinReader) -> list[Token]:
    count = reader.i32()
    if not 0 <= count <= 0xFFFF:
        raise FormatError(f"invalid token count {count}")
    data = reader.data
    pos = reader.pos
    tokens: list[Token] = []
    head = struct.Struct("<i")
    tail = struct.Struct("<BiiiB")
    try:
        for _ in range(count):
            length = head.unpack_from(data, pos)[0]
            if length < 0:
                raise FormatError(f"invalid token length {length}")
            pos += 4
            text = data[pos:pos + length].decode("latin-1")
            kind, _sub, lines, _flags, space = tail.unpack_from(data, pos + length)
            pos += length + tail.size
            tokens.append(Token(text, kind, lines, bool(space)))
    except struct.error as exc:
        raise FormatError("truncated token table") from exc
    reader.pos = pos
    return tokens


def _skip_hash_index(reader: BinReader) -> None:
    """Skip a serialized ``idHashIndexUShort``.

    Each of its two arrays is stored as a size, a flag saying whether the array
    was allocated, and then the values only if it was.
    """
    for _ in range(2):
        size = reader.i32()
        if reader.bool():
            reader.skip(size * 2)
    reader.skip(8)  # granularity, hash mask


def unpack_token_cache(data: bytes) -> bytes:
    """Decompress ``globaltokens.cacheb`` to its raw token table."""
    reader = BinReader(data)
    if reader.bytes(4) != b"DBCH":
        raise FormatError("not an ETQW token cache")
    version = reader.i32()
    if version != 2:
        raise FormatError(f"unsupported token cache version {version}")
    length, packed = reader.u32(), reader.u32()
    return decompress(reader.bytes(packed), length)


class DeclEntry(NamedTuple):
    type: str
    name: str
    file: str
    offset: int


def read_declb_index(data: bytes, file: str) -> list[DeclEntry]:
    reader = BinReader(data)
    if reader.bytes(4) != b"DCLB":
        raise FormatError(f"{file}: not a compiled decl file")
    version = reader.i32()
    if version != 3:
        raise FormatError(f"{file}: unsupported decl version {version}")
    reader.skip(4)  # checksum
    entries = []
    for _ in range(reader.count(13, "decl count")):
        kind, name = reader.string(), reader.string()
        reader.skip(1)
        entries.append(DeclEntry(kind.lower(), name, file, reader.u32()))
    return entries


class DeclManager:
    """Indexes every compiled decl and expands token streams on demand."""

    def __init__(self, fs: GameFS, cache_dir: Path | None = None) -> None:
        self.fs = fs
        self._cache_dir = Path(cache_dir) if cache_dir else None
        self._global: list[Token] | None = None
        self._files: dict[str, bytes] = {}
        self._entries: dict[tuple[str, str], DeclEntry] = {}
        self._tokens: dict[tuple[str, str], list[Token]] = {}
        self.warnings: list[str] = []
        for name in sorted(fs.names(DECL_ROOT, "b")):
            if name.endswith(".cacheb"):
                continue
            try:
                entries = read_declb_index(fs.read(name), name)
            except FormatError as exc:
                self.warnings.append(str(exc))
                continue
            for entry in entries:
                self._entries.setdefault((entry.type, _key(entry.name)), entry)

    # ------------------------------------------------------------ lookup

    def names(self, kind: str) -> Iterator[str]:
        kind = kind.lower()
        for (entry_kind, _name), entry in self._entries.items():
            if entry_kind == kind:
                yield entry.name

    def types(self) -> set[str]:
        return {kind for kind, _ in self._entries}

    def has(self, kind: str, name: str) -> bool:
        return (kind.lower(), _key(name)) in self._entries

    def source_file(self, kind: str, name: str) -> str | None:
        entry = self._entries.get((kind.lower(), _key(name)))
        return entry.file if entry else None

    def tokens(self, kind: str, name: str) -> list[Token] | None:
        """Tokens of a decl with templates expanded, or None if undefined."""
        key = (kind.lower(), _key(name))
        if key in self._tokens:
            return self._tokens[key]
        entry = self._entries.get(key)
        if entry is None:
            return None
        tokens = self._load(entry)
        if key[0] != "template":
            tokens = self._expand(tokens, name, depth=0)
        self._tokens[key] = tokens
        return tokens

    def text(self, kind: str, name: str) -> str | None:
        tokens = self.tokens(kind, name)
        return None if tokens is None else tokens_to_text(tokens)

    # ------------------------------------------------------------ loading

    @property
    def global_tokens(self) -> list[Token]:
        if self._global is None:
            self._global = self._load_global()
        return self._global

    def _load_global(self) -> list[Token]:
        if TOKEN_CACHE not in self.fs:
            return []
        data = self.fs.read(TOKEN_CACHE)
        cached = None
        if self._cache_dir is not None:
            # Unpacking takes seconds in Python, so keep the result between sessions.
            cached = self._cache_dir / f"tokens-{zlib.crc32(data):08x}-{len(data)}.bin"
            try:
                return _read_token_table(BinReader(cached.read_bytes()))
            except (OSError, FormatError):
                pass
        raw = unpack_token_cache(data)
        tokens = _read_token_table(BinReader(raw))
        if cached is not None:
            try:
                cached.parent.mkdir(parents=True, exist_ok=True)
                temporary = cached.with_suffix(".tmp")
                temporary.write_bytes(raw)
                temporary.replace(cached)
            except OSError:
                pass
        return tokens

    def _load(self, entry: DeclEntry) -> list[Token]:
        data = self._files.get(entry.file)
        if data is None:
            data = self._files[entry.file] = self.fs.read(entry.file)
        reader = BinReader(data, entry.offset)
        length, packed = reader.u32(), reader.u32()
        stored = reader.bytes(packed)
        raw = decompress(stored, length)
        if raw[:10] != _LEXB_HEADER:
            # Text decls are kept as they are when packing would not shrink them.
            text = stored if packed == length else raw
            return tokenize(text.rstrip(b"\0").decode("latin-1"))
        reader = BinReader(raw, 10)
        table = _read_token_table(reader)
        _skip_hash_index(reader)
        count = reader.count(2, "token index count")
        indices = reader.array("<u2", count)
        source = table or self.global_tokens
        if count and int(indices.max()) >= len(source):
            raise FormatError(f"{entry.type} {entry.name}: token index out of range")
        return [source[i] for i in indices.tolist()]

    # ------------------------------------------------------------ templates

    def _expand(self, tokens: list[Token], owner: str, depth: int) -> list[Token]:
        """Expand ``useTemplate name< "arg", ... >`` using template decls."""
        if depth > 16:
            raise DeclError(f"{owner}: templates nested too deeply")
        if not any(t.text.lower() == "usetemplate" for t in tokens):
            return tokens
        out: list[Token] = []
        i = 0
        while i < len(tokens):
            token = tokens[i]
            if token.text.lower() != "usetemplate" or token.type == TT_STRING:
                out.append(token)
                i += 1
                continue
            name, args, i = _read_template_call(tokens, i + 1)
            body = self._load_template(name, args)
            if body is None:
                self.warnings.append(f"{owner}: unknown template {name}")
                continue
            out.extend(self._expand(body, owner, depth + 1))
        return out

    def _load_template(self, name: str, args: list[list[Token]]) -> list[Token] | None:
        tokens = self.tokens("template", name)
        if tokens is None:
            return None
        cursor = TokenCursor(tokens)
        while (token := cursor.peek()) is not None and token.text != "{":
            cursor.next()
        cursor.accept("{")
        params: dict[str, list[Token]] = {}
        body: list[Token] = []
        while (token := cursor.next()) is not None and token.text != "}":
            word = token.text.lower()
            if word == "parameters":
                order = []
                cursor.accept("<")
                while (token := cursor.next()) is not None and token.text != ">":
                    if token.text == ",":
                        continue
                    default: list[Token] = []
                    if cursor.accept("="):
                        value = cursor.next()
                        if value is not None:
                            default = _argument_tokens(value)
                    order.append((token.text, default))
                for index, (param, default) in enumerate(order):
                    params[param] = args[index] if index < len(args) else default
            elif word == "text":
                body = cursor.block()
        return _substitute(body, params)


def _substitute(body: list[Token], params: dict[str, list[Token]]) -> list[Token]:
    """Replace parameter names, including inside quoted strings and paths."""
    if not params:
        return body
    pattern = re.compile(
        "|".join(re.escape(p) for p in sorted(params, key=len, reverse=True))
    )
    texts = {p: tokens_to_text(value) for p, value in params.items()}
    out: list[Token] = []
    for token in body:
        if token.type != TT_STRING and token.text in params:
            value = params[token.text]
            if value:
                out.append(
                    value[0]._replace(
                        lines_crossed=token.lines_crossed, space_before=token.space_before
                    )
                )
                out.extend(value[1:])
        elif token.type in (TT_STRING, TT_NAME) and pattern.search(token.text):
            text = pattern.sub(lambda m: texts[m.group()], token.text)
            if token.type == TT_STRING:
                out.append(token._replace(text=text))
            else:
                pieces = tokenize(text)
                if pieces:
                    pieces[0] = pieces[0]._replace(
                        lines_crossed=token.lines_crossed, space_before=token.space_before
                    )
                out.extend(pieces)
        else:
            out.append(token)
    return out


def _key(name: str) -> str:
    return name.replace("\\", "/").lower()


def _argument_tokens(token: Token) -> list[Token]:
    """A quoted template argument is source text and must be re-tokenized."""
    return tokenize(token.text) if token.type == TT_STRING else [token]


def _read_template_call(tokens: list[Token], i: int) -> tuple[str, list[list[Token]], int]:
    if i >= len(tokens):
        raise DeclError("useTemplate at end of decl")
    name = tokens[i].text
    i += 1
    args: list[list[Token]] = []
    if i < len(tokens) and tokens[i].text == "<":
        i += 1
        while i < len(tokens) and tokens[i].text != ">":
            if tokens[i].text != ",":
                args.append(_argument_tokens(tokens[i]))
            i += 1
        i += 1
    return name, args, i


class TokenCursor:
    """Forward cursor with the small amount of lookahead decl parsing needs."""

    __slots__ = ("tokens", "pos")

    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self, offset: int = 0) -> Token | None:
        index = self.pos + offset
        return self.tokens[index] if index < len(self.tokens) else None

    def next(self) -> Token | None:
        token = self.peek()
        if token is not None:
            self.pos += 1
        return token

    def next_text(self, default: str = "") -> str:
        token = self.next()
        return default if token is None else token.text

    def accept(self, text: str) -> bool:
        token = self.peek()
        if token is not None and token.text.lower() == text and token.type != TT_STRING:
            self.pos += 1
            return True
        return False

    def rest_of_line(self) -> list[Token]:
        """Tokens up to the next line break (or brace)."""
        out = []
        while (token := self.peek()) is not None and not token.lines_crossed:
            if token.text in ("{", "}") and token.type == TT_PUNCTUATION:
                break
            out.append(token)
            self.pos += 1
        return out

    def block(self) -> list[Token]:
        """Contents of the next ``{ ... }`` without the outer braces."""
        if not self.accept("{"):
            return []
        start, depth = self.pos, 1
        while (token := self.next()) is not None:
            if token.type == TT_STRING:
                continue
            if token.text == "{":
                depth += 1
            elif token.text == "}":
                depth -= 1
                if depth == 0:
                    return self.tokens[start:self.pos - 1]
        return self.tokens[start:]


_SPACE_OR_COMMENT = re.compile(r"\s+|//[^\n]*|/\*.*?(?:\*/|\Z)", re.S)
_TOKEN = re.compile(
    r"""
    "(?P<string>(?:[^"\\]|\\.)*)"?
  | '(?P<literal>[^'\n]*)'
  | (?P<number>(?:0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)(?![A-Za-z_/\\]))
  | (?P<name>[A-Za-z0-9_/\\:.]+)
  | (?P<punct><<=|>>=|\.\.\.|\#\#|&&|\|\||>=|<=|==|!=|\*=|/=|%=|\+=|-=|\+\+|--|<%|%>|.)
    """,
    re.X | re.S,
)
_KINDS = {
    "string": TT_STRING,
    "literal": TT_LITERAL,
    "number": TT_NUMBER,
    "name": TT_NAME,
    "punct": TT_PUNCTUATION,
}


def tokenize(text: str) -> list[Token]:
    """Tokenize decl or ``.entities`` source with ``idLexer`` rules.

    Path names such as ``textures/foo.tga`` are one token, as with the engine's
    ``LEXFL_ALLOWPATHNAMES``; a minus sign is always its own token.
    """
    tokens: list[Token] = []
    pos, end = 0, len(text)
    lines, space = 0, False
    while pos < end:
        gap = _SPACE_OR_COMMENT.match(text, pos)
        if gap:
            lines += gap.group().count("\n")
            space = True
            pos = gap.end()
            continue
        match = _TOKEN.match(text, pos)
        if match is None:  # pragma: no cover - the pattern accepts any character
            pos += 1
            continue
        kind = match.lastgroup or "punct"
        tokens.append(Token(match.group(kind), _KINDS[kind], lines, space))
        lines, space, pos = 0, False, match.end()
    return tokens


def _words_touch(before: str, after: str) -> bool:
    return (before[-1:].isalnum() or before[-1:] in '_"') and (
        after[:1].isalnum() or after[:1] in '_"'
    )


def tokens_to_text(tokens: list[Token]) -> str:
    """Readable source for a token list, for inspection and debugging."""
    parts: list[str] = []
    depth = 0
    for token in tokens:
        text = f'"{token.text}"' if token.type == TT_STRING else token.text
        closing = token.text == "}" and token.type != TT_STRING
        if closing:
            depth = max(0, depth - 1)
        if token.lines_crossed and parts:
            parts.append("\n" + "\t" * depth)
        elif parts and (token.space_before or _words_touch(parts[-1], text)):
            parts.append(" ")
        parts.append(text)
        if token.text == "{" and token.type != TT_STRING:
            depth += 1
    return "".join(parts)


def parse_key_values(tokens: list[Token]) -> dict[str, str]:
    """Top-level ``"key" "value"`` pairs of a decl body; nested blocks are skipped."""
    cursor = TokenCursor(tokens)
    cursor.accept("{")
    result: dict[str, str] = {}
    while (token := cursor.next()) is not None:
        if token.type != TT_STRING:
            if token.text == "{":
                cursor.pos -= 1
                cursor.block()
            continue
        value = cursor.peek()
        if value is not None and value.type == TT_STRING:
            cursor.pos += 1
            result[token.text.lower()] = value.text
    return result
