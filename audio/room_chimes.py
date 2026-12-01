"""Generate the three short pickup tones heard in the living room."""

from array import array
import math
from pathlib import Path
import sys
import wave


def write_chimes(folder):
    sample_rate = 22050
    duration = 0.46
    for number, frequency in enumerate((523.251, 659.255, 783.991), 1):
        samples = array("h")
        for index in range(round(sample_rate * duration)):
            t = index / sample_rate
            angle = math.tau * frequency * t
            envelope = min(1, t / 0.008, (duration - t) / 0.04) * math.exp(-8 * t)
            tone = math.sin(angle) + 0.24 * math.exp(-9 * t) * math.sin(2 * angle)
            samples.append(round(16000 * envelope * tone))
        if sys.byteorder != "little":
            samples.byteswap()
        with wave.open(str(folder / f"note-{number}.wav"), "wb") as output:
            output.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
            output.writeframes(samples.tobytes())


if __name__ == "__main__":
    write_chimes(Path(__file__).resolve().parent)
