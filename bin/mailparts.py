"""
mailparts — turning a Gmail message payload into text an agent can actually use.

Imported by gmail-mcp, which lives next to it, so `import mailparts` resolves
without any path juggling: Python puts the script's own directory on sys.path
and Claude Desktop launches the server by absolute path. It is a separate file
only because gmail-mcp is about the MCP protocol and this is about MIME and
PDFs, and mixing the two made the protocol loop hard to find.

Stdlib only, for the same reason gmail-mcp is: taking pypdf or beautifulsoup
would mean a venv to create, keep on PATH for a GUI-launched child process, and
upgrade. The three things needed here — inflate, base64, entity unescaping —
are all in the standard library, and the PDF text layer is about two hundred
lines once you accept it only has to handle text, not rendering.

What it does NOT do: render PDFs, honour text positioning well enough to
reconstruct real tables, or decode scanned images. A scanned PDF has no text
layer and comes back empty, which the caller reports as such rather than
pretending the document was blank.
"""

import base64
import binascii
import html as html_module
import os
import re
import zlib

# --------------------------------------------------------------------------
# Bytes in
# --------------------------------------------------------------------------

def b64url(data):
    """
    Decode Gmail's base64url bodies. Gmail omits the padding, and it sometimes
    sends standard-alphabet characters in bodies that came in that way, so both
    alphabets are tried before giving up. validate=False, because a stray
    newline inside the payload is common and is not a reason to lose the body.
    """
    if not data:
        return b""
    if isinstance(data, str):
        data = data.encode("ascii", "ignore")
    data = data.replace(b"\n", b"").replace(b"\r", b"")
    padded = data + b"=" * (-len(data) % 4)
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            return decoder(padded)
        except (binascii.Error, ValueError):
            continue
    return b""


def charset_of(part):
    """The charset from a part's Content-Type header, or utf-8 if unstated."""
    for header in part.get("headers") or []:
        if header.get("name", "").lower() == "content-type":
            match = re.search(
                r'charset\s*=\s*"?([\w.:+-]+)"?', header.get("value", ""), re.I
            )
            if match:
                return match.group(1)
    return "utf-8"


def decode_text(raw, charset="utf-8"):
    """
    Bytes to str, never raising. An unknown charset label or a few bad bytes in
    a long message body should cost those bytes, not the whole read.
    """
    if not raw:
        return ""
    for encoding in (charset, "utf-8", "latin-1"):
        try:
            return raw.decode(encoding, "replace")
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("latin-1", "replace")


# --------------------------------------------------------------------------
# The part tree
# --------------------------------------------------------------------------

def walk(part, prefix=""):
    """
    Depth-first walk of a Gmail payload, yielding (path, part) for every node.
    The path is for humans reading a bug report; nothing keys off it.
    """
    if not isinstance(part, dict):
        return
    yield prefix or "0", part
    for i, child in enumerate(part.get("parts") or []):
        child_prefix = f"{prefix}.{i}" if prefix else str(i)
        yield from walk(child, child_prefix)


def header_of(part, name):
    for header in part.get("headers") or []:
        if header.get("name", "").lower() == name.lower():
            return header.get("value", "") or ""
    return ""


def is_attachment(part):
    """
    Decide whether a part is something a person would call an attachment.

    Gmail hands back one flat list of parts and leaves this judgement to the
    caller, and the judgement matters: a booking confirmation arrives with the
    e-ticket PDF and eight logos, spacers and banners sitting in exactly the
    same shape of part. Listing all nine buries the one that matters.

    Filename alone does not separate them, which is the trap here. Every one of
    those logos has a perfectly good filename (`footer-banner.png`), so a
    filename test keeps all nine. What separates them is Content-ID: an image
    the HTML body draws with `<img src="cid:...">` carries one, and a document
    sent to be opened does not. So the rule is:

      * Content-Disposition: attachment  -> an attachment, whatever else it says
      * a Content-ID, and inline         -> body furniture, skip it
      * a filename and an attachmentId   -> an attachment

    Returns (keep, inline_furniture) so the caller can report the skipped count
    instead of silently dropping parts.
    """
    body = part.get("body") or {}
    if not body.get("attachmentId"):
        return False, False

    disposition = header_of(part, "content-disposition").strip().lower()
    content_id = header_of(part, "content-id").strip()
    filename = (part.get("filename") or "").strip()

    if disposition.startswith("attachment"):
        return True, False
    if content_id and (disposition.startswith("inline") or not disposition):
        return False, True
    if filename:
        return True, False
    return False, False


def attachments_of(payload):
    """
    (attachments, skipped_inline_count) for a payload.

    Each attachment is a plain dict, which is all the caller needs to render a
    listing or find one by name later.
    """
    found = []
    skipped = 0
    for _path, part in walk(payload):
        keep, furniture = is_attachment(part)
        if furniture:
            skipped += 1
            continue
        if not keep:
            continue
        body = part.get("body") or {}
        found.append({
            "attachment_id": body.get("attachmentId") or "",
            "filename": (part.get("filename") or "").strip() or "(unnamed)",
            "mime_type": part.get("mimeType") or "application/octet-stream",
            "size": int(body.get("size") or 0),
        })
    return found, skipped


def body_text(payload):
    """
    The readable body of a message, and where it came from.

    Returns (text, source) where source is "text/plain", "text/html" when the
    HTML had to be stripped, or "" when the message had no text part at all.

    text/plain wins when it exists. When it does not — which is most marketing
    and booking mail — the HTML is stripped here rather than handed over as
    markup. That is the whole point: the Etihad confirmations in this mailbox
    are 200,000 characters of CSS and nested tables wrapping about 2,000
    characters of flight details, and the alternative to stripping it is the
    agent reading all 200,000 to find the gate number.

    multipart/alternative is not special-cased. Taking the first text/plain
    anywhere and the first text/html anywhere gives the same answer on every
    real message shape, without a second tree walk to find the right branch.
    """
    plain = []
    rich = []
    for _path, part in walk(payload):
        mime = (part.get("mimeType") or "").lower()
        body = part.get("body") or {}
        data = body.get("data")
        if not data:
            continue
        keep, furniture = is_attachment(part)
        if keep or furniture:
            continue
        text = decode_text(b64url(data), charset_of(part))
        if mime == "text/plain":
            plain.append(text)
        elif mime == "text/html":
            rich.append(text)

    joined_plain = "\n".join(t for t in plain if t.strip())
    if joined_plain.strip():
        return joined_plain, "text/plain"

    joined_rich = "\n".join(t for t in rich if t.strip())
    if joined_rich.strip():
        return html_to_text(joined_rich), "text/html"

    return "", ""


def raw_html(payload):
    """Every text/html part concatenated, undisturbed, for html mode."""
    parts = []
    for _path, part in walk(payload):
        if (part.get("mimeType") or "").lower() != "text/html":
            continue
        data = (part.get("body") or {}).get("data")
        if data:
            parts.append(decode_text(b64url(data), charset_of(part)))
    return "\n".join(parts)


# --------------------------------------------------------------------------
# HTML to text
# --------------------------------------------------------------------------

DROP_ELEMENTS = re.compile(
    r"<(script|style|head|title|noscript|svg)\b.*?</\1\s*>", re.I | re.S
)
COMMENTS = re.compile(r"<!--.*?-->", re.S)
CONDITIONAL = re.compile(r"<!\[if.*?\]>|<!\[endif\]>|<!\[CDATA\[.*?\]\]>", re.I | re.S)
DOCTYPE = re.compile(r"<!doctype[^>]*>", re.I)
UNCLOSED = re.compile(
    r"<(?:script|style|head|title|noscript|svg)\b[^>]*>"
    r".*?(?=</(?:script|style|head|title|noscript|svg)\s*>|<body\b|\Z)",
    re.I | re.S,
)
BREAKS = re.compile(
    r"</?(br|p|div|tr|table|li|ul|ol|h[1-6]|blockquote|section|header|footer"
    r"|article|hr|pre)\b[^>]*>",
    re.I,
)
CELL = re.compile(r"</(td|th)\s*>", re.I)
ANCHOR = re.compile(r"<a\b[^>]*?href\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)[^>]*>(.*?)</a\s*>",
                    re.I | re.S)
TAG = re.compile(r"<[^>]+>")
SPACES = re.compile(r"[ \t\x0b\f\r ]+")
# Zero-width characters, which marketing mail uses by the hundred to pad the
# preview line an inbox list shows. They carry no meaning once the markup is
# gone, and a run of them is pure cost in an agent's context.
INVISIBLE = re.compile("[\u200b-\u200d\u2060\ufeff\u00ad]+")
BLANKS = re.compile(r"\n\s*\n\s*\n+")


def html_to_text(markup):
    """
    Strip HTML to readable text, keeping link targets.

    Not a parser, and deliberately not. A real one would still have to make the
    same judgement calls about which elements imply a line break, and these
    messages are machine-generated table soup where the structure carries no
    meaning worth preserving. What matters is that the words survive in order,
    that a URL the user might need to follow is not thrown away with its tag,
    and that 200KB of style rules do not reach the agent.

    Link text and target are both kept, as `text (url)`, unless they are the
    same string or the target is not a web URL — a `mailto:` or a tracking
    redirect under its own visible text adds nothing and doubles the length.
    """
    if not markup:
        return ""

    text = DOCTYPE.sub(" ", markup)
    text = COMMENTS.sub(" ", text)
    text = CONDITIONAL.sub(" ", text)
    text = DROP_ELEMENTS.sub(" ", text)

    # An unclosed <style> survives DROP_ELEMENTS, and dropping only its
    # opening tag would leak the whole stylesheet as text, which is the exact
    # failure this function exists to prevent. So drop from the orphaned tag to
    # whichever comes first of a stray closing tag, the start of the body, or
    # the end of the document, rather than trusting the markup to be balanced.
    text = UNCLOSED.sub("\n", text)

    def keep_link(match):
        href = match.group(1).strip("\"'").strip()
        label = TAG.sub("", match.group(2))
        label = html_module.unescape(label)
        label = SPACES.sub(" ", label).strip()
        if not href.lower().startswith(("http://", "https://")):
            return label
        if not label:
            return href
        if href.rstrip("/") == label.rstrip("/"):
            return label
        return f"{label} ({href})"

    text = ANCHOR.sub(keep_link, text)
    text = CELL.sub("\t", text)
    text = BREAKS.sub("\n", text)
    text = TAG.sub(" ", text)
    text = html_module.unescape(text)
    text = INVISIBLE.sub("", text)

    lines = []
    for line in text.split("\n"):
        line = SPACES.sub(" ", line).strip()
        line = re.sub(r"\s*\t\s*", "\t", line).strip("\t ")
        lines.append(line)
    text = "\n".join(lines)
    return BLANKS.sub("\n\n", text).strip()


# --------------------------------------------------------------------------
# PDF to text
# --------------------------------------------------------------------------
#
# Enough of PDF to recover the text layer, and no more. The format is a graph
# of numbered objects; text lives in page content streams as show-text
# operators whose operands are byte strings in whatever encoding the font
# declares. Three things have to work for a real-world e-ticket or invoice:
#
#   * FlateDecode, because essentially every generator compresses streams
#   * object streams (PDF 1.5+), because the page objects can be inside one
#   * ToUnicode CMaps, because subset-embedded fonts use Identity-H, where the
#     byte pairs are glyph ids with no relation to Unicode. Without the CMap a
#     Thai Airways ticket decodes to confident mojibake, which is worse than
#     failing, so a Type0 font with no usable CMap yields nothing for that run.

OBJECT = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)\bendobj", re.S)
REFERENCE = re.compile(rb"\s*(\d+)\s+\d+\s+R")
STREAM_START = re.compile(rb"stream\r?\n|stream\r")

CONTENT_TOKEN = re.compile(rb"""
    (?P<hex>   < [0-9A-Fa-f\s]* > )
  | (?P<lit>   \( (?: \\. | [^()\\] | \( (?: \\. | [^()\\] )* \) )* \) )
  | (?P<name>  / [^\s/<>\[\]()]+ )
  | (?P<num>   -? \d*\.?\d+ )
  | (?P<array> [\[\]] )
  | (?P<op>    [A-Za-z'"*][A-Za-z0-9'"*]* )
""", re.S | re.X)

STRING_ESCAPES = {
    b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b",
    b"f": b"\f", b"(": b"(", b")": b")", b"\\": b"\\",
}


def _inflate(raw):
    """
    Inflate, tolerating the two things generators get wrong: a truncated final
    block, and a byte or two of junk before the zlib header.
    """
    for attempt in (raw, raw.lstrip(b"\r\n \t")):
        try:
            return zlib.decompress(attempt)
        except zlib.error:
            pass
        try:
            return zlib.decompressobj().decompress(attempt)
        except zlib.error:
            pass
        try:
            return zlib.decompressobj(-zlib.MAX_WBITS).decompress(attempt)
        except zlib.error:
            pass
    return b""


def _stream_of(body):
    """The raw bytes between `stream` and `endstream`, or None."""
    match = STREAM_START.search(body)
    if not match:
        return None
    end = body.rfind(b"endstream")
    return body[match.end():end if end != -1 else len(body)]


def _decoded_stream(body):
    raw = _stream_of(body)
    if raw is None:
        return None
    if b"/FlateDecode" in body:
        return _inflate(raw)
    if re.search(rb"/Filter\s*/\w", body):
        # Some other filter: LZW, DCT, JPX. Not worth implementing for text.
        return b""
    return raw


def _dict_slice(body, start):
    """
    The `<< ... >>` beginning at or after `start`, brace-matched.

    Needed because resources are often an inline dictionary rather than a
    reference, and a fixed-size slice either truncates a long font table or
    swallows the next object's keys.
    """
    start = body.find(b"<<", start)
    if start == -1:
        return b""
    depth = 0
    i = start
    while i < len(body) - 1:
        pair = body[i:i + 2]
        if pair == b"<<":
            depth += 1
            i += 2
        elif pair == b">>":
            depth -= 1
            i += 2
            if depth == 0:
                return body[start:i]
        else:
            i += 1
    return body[start:]


class _Document:
    """Objects by number, with object streams expanded."""

    def __init__(self, data):
        self.objects = {}
        for match in OBJECT.finditer(data):
            # Later definitions win: an incrementally updated PDF repeats an
            # object number, and the last one written is the live one.
            self.objects[int(match.group(1))] = match.group(3)
        self._expand_object_streams()

    def _expand_object_streams(self):
        for body in list(self.objects.values()):
            if b"/ObjStm" not in body:
                continue
            payload = _decoded_stream(body)
            first = re.search(rb"/First\s+(\d+)", body)
            if not payload or not first:
                continue
            offset = int(first.group(1))
            try:
                numbers = [int(tok) for tok in payload[:offset].split()]
            except ValueError:
                continue
            pairs = list(zip(numbers[0::2], numbers[1::2]))
            for i, (number, rel) in enumerate(pairs):
                end = offset + pairs[i + 1][1] if i + 1 < len(pairs) else len(payload)
                # setdefault: a top-level definition of the same object number
                # is newer than one inside a stream, so it must not be replaced.
                self.objects.setdefault(number, payload[offset + rel:end])

    def resolve(self, token):
        if token is None:
            return None
        match = REFERENCE.match(token)
        if not match:
            return None
        return self.objects.get(int(match.group(1)))

    def deref(self, body, key):
        """
        The value of `key` in `body`, following one reference if needed, so a
        caller does not care whether it was inline or indirect.
        """
        match = re.search(rb"/" + key + rb"\s*(\d+\s+\d+\s+R|<<|\[)", body)
        if not match:
            return None
        token = match.group(1)
        if token == b"<<":
            return _dict_slice(body, match.start(1))
        if token == b"[":
            end = body.find(b"]", match.start(1))
            return body[match.start(1):end + 1 if end != -1 else len(body)]
        return self.resolve(token)


def _cmap(text):
    """
    Parse a ToUnicode CMap into {code: str}.

    Handles the three forms that occur: bfchar pairs, bfrange with a start
    value to increment, and bfrange with an explicit array of destinations.
    """
    mapping = {}

    def to_str(hex_digits):
        try:
            raw = bytes.fromhex(hex_digits.decode("latin-1"))
        except ValueError:
            return ""
        if len(raw) % 2:
            raw += b"\x00"
        return raw.decode("utf-16-be", "ignore")

    for block in re.findall(rb"beginbfchar(.*?)endbfchar", text, re.S):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            mapping[int(src, 16)] = to_str(dst)

    for block in re.findall(rb"beginbfrange(.*?)endbfrange", text, re.S):
        for low, high, array in re.findall(
            rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]", block, re.S
        ):
            start = int(low, 16)
            for i, item in enumerate(re.findall(rb"<([0-9A-Fa-f]+)>", array)):
                if start + i <= int(high, 16):
                    mapping[start + i] = to_str(item)
        for low, high, dst in re.findall(
            rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block
        ):
            start, stop = int(low, 16), int(high, 16)
            base = to_str(dst)
            if not base:
                continue
            for i in range(min(stop - start + 1, 65536)):
                mapping[start + i] = base[:-1] + chr(ord(base[-1]) + i)

    return mapping


def _fonts(doc, resources):
    """{resource name: (two_byte, cmap)} for one page's /Font dictionary."""
    fonts = {}
    if not resources:
        return fonts
    font_dict = doc.deref(resources, b"Font")
    if not font_dict:
        return fonts
    for name, ref in re.findall(rb"/([^\s/<>\[\]()]+)\s+(\d+\s+\d+\s+R)", font_dict):
        body = doc.resolve(ref)
        if body is None:
            continue
        two_byte = b"Identity-H" in body or b"/Type0" in body
        mapping = {}
        to_unicode = doc.deref(body, b"ToUnicode")
        if to_unicode is not None:
            stream = _decoded_stream(to_unicode)
            if stream:
                mapping = _cmap(stream)
        fonts[name.decode("latin-1")] = (two_byte, mapping)
    return fonts


def _literal(body):
    """Decode a PDF literal string's inner bytes, resolving escapes."""
    out = bytearray()
    i = 0
    while i < len(body):
        char = body[i:i + 1]
        if char != b"\\":
            out += char
            i += 1
            continue
        nxt = body[i + 1:i + 2]
        if nxt in STRING_ESCAPES:
            out += STRING_ESCAPES[nxt]
            i += 2
        elif nxt.isdigit():
            digits = b""
            j = i + 1
            while j < len(body) and len(digits) < 3 and body[j:j + 1].isdigit():
                digits += body[j:j + 1]
                j += 1
            out.append(int(digits, 8) & 0xFF)
            i = j
        elif nxt in (b"\n", b"\r"):
            i += 2
        else:
            out += nxt
            i += 2
    return bytes(out)


def _hex_string(body):
    digits = re.sub(rb"\s", b"", body)
    if len(digits) % 2:
        digits += b"0"
    try:
        return bytes.fromhex(digits.decode("latin-1"))
    except ValueError:
        return b""


def _show(raw, font):
    two_byte, mapping = font
    if two_byte:
        if not mapping:
            # Identity-H glyph ids with no CMap. Decoding them as characters
            # would produce plausible-looking nonsense; better to drop the run.
            return ""
        return "".join(
            mapping.get((raw[i] << 8) | raw[i + 1], "")
            for i in range(0, len(raw) - 1, 2)
        )
    if mapping:
        return "".join(mapping.get(byte, chr(byte)) for byte in raw)
    return raw.decode("latin-1", "replace")


def _page_text(content, fonts):
    """
    Run a content stream through the show-text operators.

    Line breaks come from the text position, not from the mere presence of a
    positioning operator, and that distinction is the whole difficulty. Two
    generators in this mailbox do the same job in opposite ways: the Thai
    Airways ticket emits one TJ array per line, so a break on every Td would be
    about right, while the Etihad ticket positions every single glyph with its
    own Td, so the same rule returns one character per line.

    So the text matrix is tracked instead, and a run starts a new line only
    when its baseline actually moves. Tm sets the matrix absolutely, Td and TD
    move it relative to the line start, T* and the quote operators step down by
    the leading. Horizontal gaps are left to the kerning numbers inside TJ,
    which is where a generator that does not emit space glyphs expresses them.
    """
    lines = []
    current = []
    font = (False, {})
    operands = []

    leading = 0.0
    line_x = line_y = 0.0     # start of the current text line
    x = y = 0.0               # current text position
    last_y = None
    last_x = None

    def numbers():
        out = []
        for kind, value in operands:
            if kind == "num":
                try:
                    out.append(float(value))
                except ValueError:
                    out.append(0.0)
        return out

    def newline():
        if current:
            lines.append("".join(current))
            current.clear()

    def place():
        """Decide whether this show-text run begins a new line."""
        nonlocal last_y, last_x
        if last_y is not None:
            # 1.5 user-space units: smaller than any real line gap, larger
            # than the rounding wobble within one baseline.
            if abs(y - last_y) > 1.5:
                newline()
            elif last_x is not None and x < last_x - 1.5:
                # Same baseline but moved left: a new row drawn in a second
                # column, not a continuation of this one.
                newline()
        last_y, last_x = y, x

    for match in CONTENT_TOKEN.finditer(content):
        kind = match.lastgroup
        value = match.group()
        if kind != "op":
            operands.append((kind, value))
            continue

        op = value.decode("latin-1")

        if op == "Tf":
            for kind_, val in reversed(operands):
                if kind_ == "name":
                    font = fonts.get(val[1:].decode("latin-1"), (False, {}))
                    break
        elif op == "Tm":
            nums = numbers()
            if len(nums) >= 6:
                line_x, line_y = nums[4], nums[5]
                x, y = line_x, line_y
        elif op in ("Td", "TD"):
            nums = numbers()
            if len(nums) >= 2:
                if op == "TD":
                    leading = -nums[1]
                line_x += nums[0]
                line_y += nums[1]
                x, y = line_x, line_y
        elif op == "TL":
            nums = numbers()
            if nums:
                leading = nums[0]
        elif op == "T*":
            line_y -= leading
            x, y = line_x, line_y
        elif op == "BT":
            leading = 0.0
            line_x = line_y = x = y = 0.0
            last_y = last_x = None
            newline()
        elif op == "ET":
            newline()
            last_y = last_x = None
        elif op in ("Tj", "'", '"'):
            if op in ("'", '"'):
                line_y -= leading
                x, y = line_x, line_y
            place()
            for kind_, val in reversed(operands):
                if kind_ in ("lit", "hex"):
                    raw = _literal(val[1:-1]) if kind_ == "lit" else _hex_string(val[1:-1])
                    current.append(_show(raw, font))
                    break
        elif op == "TJ":
            place()
            for kind_, val in operands:
                if kind_ == "lit":
                    current.append(_show(_literal(val[1:-1]), font))
                elif kind_ == "hex":
                    current.append(_show(_hex_string(val[1:-1]), font))
                elif kind_ == "num":
                    try:
                        if float(val) < -120:
                            current.append(" ")
                    except ValueError:
                        pass

        if op not in ("BT",):
            operands = []
        else:
            operands = []

    newline()
    return "\n".join(line for line in lines if line.strip())


def pdf_to_text(data):
    """
    Extract the text layer of a PDF. Returns "" when there is none, which for
    a scanned document is the honest answer.
    """
    if not data.lstrip()[:5].startswith(b"%PDF"):
        return ""

    doc = _Document(data)
    pages = [
        (number, body)
        for number, body in doc.objects.items()
        if re.search(rb"/Type\s*/Page\b", body)
        and not re.search(rb"/Type\s*/Pages\b", body)
    ]
    # Object number order is not page order in general, but it is the only
    # ordering available without walking the page tree, and generators emit
    # pages in order often enough that it beats an arbitrary dict order.
    pages.sort()

    chunks = []
    for _number, body in pages:
        resources = doc.deref(body, b"Resources")
        fonts = _fonts(doc, resources)

        contents = doc.deref(body, b"Contents")
        bodies = []
        if contents is None:
            pass
        elif contents.lstrip().startswith(b"["):
            for ref in re.findall(rb"\d+\s+\d+\s+R", contents):
                resolved = doc.resolve(ref)
                if resolved is not None:
                    bodies.append(resolved)
        else:
            bodies.append(contents)

        stream = b""
        for part in bodies:
            decoded = _decoded_stream(part)
            if decoded:
                stream += decoded + b"\n"

        if stream:
            text = _page_text(stream, fonts)
            if text.strip():
                chunks.append(text)

    return BLANKS.sub("\n\n", "\n\n".join(chunks)).strip()


# --------------------------------------------------------------------------
# Attachment text, and files on disk
# --------------------------------------------------------------------------

TEXTUAL = (
    "text/", "application/json", "application/xml", "application/csv",
    "application/ics", "application/x-ndjson",
)


def attachment_text(mime_type, filename, data):
    """
    (text, kind) for a downloaded attachment, or ("", "") when it is binary.

    kind names what produced the text, so the caller can say so rather than
    presenting an extracted PDF and a CSV as the same thing.

    This exists because the agent calling these tools usually cannot open a
    local file. A path alone is a dead end; the text has to come back in the
    result or the download was pointless.
    """
    mime = (mime_type or "").lower()
    name = (filename or "").lower()

    if mime == "application/pdf" or name.endswith(".pdf"):
        return pdf_to_text(data), "pdf"

    if mime.startswith("text/html") or name.endswith((".html", ".htm")):
        return html_to_text(decode_text(data)), "html"

    if mime.startswith(TEXTUAL) or name.endswith(
        (".txt", ".csv", ".tsv", ".ics", ".json", ".xml", ".log", ".md", ".eml")
    ):
        return decode_text(data), "text"

    return "", ""


UNSAFE = re.compile(r"[^A-Za-z0-9._ ()\[\]-]+")


def safe_filename(name, fallback="attachment"):
    """
    A filename that cannot escape its directory or surprise the shell.

    Takes the basename on both separators, because the name comes from mail
    headers a sender controls and `../../.ssh/authorized_keys` is a filename as
    far as MIME is concerned. Leading dots go too, so nothing lands as a hidden
    file, and the result is length-limited to stay under the filesystem cap
    while leaving room for the de-duplicating suffix.
    """
    name = (name or "").replace("\\", "/").split("/")[-1].strip()
    name = UNSAFE.sub("_", name).strip(" ._")
    if not name:
        name = fallback
    stem, dot, extension = name.rpartition(".")
    if dot and len(extension) <= 12:
        return f"{stem[:120] or fallback}.{extension}"
    return name[:120]


def unique_path(directory, filename):
    """
    A path in `directory` that does not exist yet, suffixing the stem rather
    than overwriting. Downloading the same e-ticket twice should leave two
    files, not silently replace the first; the caller has no way to know
    whether the existing file was the same attachment.
    """
    candidate = os.path.join(directory, filename)
    if not os.path.exists(candidate):
        return candidate
    stem, dot, extension = filename.rpartition(".")
    if not dot:
        stem, extension = filename, ""
    suffix = f".{extension}" if extension else ""
    for n in range(2, 1000):
        candidate = os.path.join(directory, f"{stem}-{n}{suffix}")
        if not os.path.exists(candidate):
            return candidate
    raise OSError(f"could not find a free filename for {filename} in {directory}")


def human_size(count):
    size = float(count)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{count} B"


def capped(text, limit):
    """
    (text, note). One place decides what truncation looks like, so every tool
    reports it the same way and the agent is never silently handed a prefix.
    """
    if len(text) <= limit:
        return text, ""
    return text[:limit], (
        f"\n\n[truncated: showing the first {limit:,} of {len(text):,} characters]"
    )
