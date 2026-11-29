"""Local line-timed LRC text with a single display row per playback timestamp."""
from bisect import bisect_right
from pathlib import Path
import re


STAMP = re.compile(r"\[(\d{1,3}):([0-5]\d)(?:[.:](\d{1,3}))?\]")
OFFSET = re.compile(r"^\s*\[offset:\s*([+-]?\d+)\s*\]\s*$", re.I | re.M)
FILE_LIMIT = 2 * 1024 * 1024


class TimedText:
    def __init__(self, entries=()):
        groups = {}
        for time_ms, text in entries:
            words = groups.setdefault(time_ms, {})
            if text:
                words[text] = None
        self.entries = [(ms, "  /  ".join(words)) for ms, words in sorted(groups.items())]
        self.times = [ms for ms, _ in self.entries]

    @classmethod
    def parse(cls, text):
        offsets = OFFSET.findall(text)
        offset = int(offsets[-1]) if offsets else 0
        entries = []
        for raw in text.splitlines():
            line = raw.lstrip("\ufeff \t")
            times = []
            cursor = 0
            while match := STAMP.match(line, cursor):
                mins, secs, fraction = match.groups()
                millis = (int(mins) * 60 + int(secs)) * 1000 + int((fraction or "0").ljust(3, "0"))
                times.append(max(0, millis - offset))
                cursor = match.end()
                while cursor < len(line) and line[cursor].isspace():
                    cursor += 1
            # Timestamped blank lines end the previous text. Untimed blanks make no cue.
            words = line[cursor:].rstrip()
            entries.extend((time_ms, words) for time_ms in times)
        return cls(entries)

    @classmethod
    def read(cls, path):
        with Path(path).open("rb") as file:
            raw = file.read(FILE_LIMIT + 1)
        if len(raw) > FILE_LIMIT:
            raise ValueError("时间轴文件超过 2 MB")
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            encodings = ("utf-16",)
        elif b"\0" in raw:
            encodings = ("utf-16-le", "utf-16-be")
        else:
            encodings = ("utf-8-sig", "gb18030")
        for encoding in encodings:
            try:
                text = raw.decode(encoding)
            except UnicodeError:
                continue
            result = cls.parse(text)
            if result.entries:
                return result
        raise ValueError("没有读到 [00:00.00] 格式的时间行")

    def index_at(self, ms):
        return bisect_right(self.times, ms) - 1

    def at(self, ms):
        index = self.index_at(ms)
        return self.entries[index][1] if index >= 0 else ""
