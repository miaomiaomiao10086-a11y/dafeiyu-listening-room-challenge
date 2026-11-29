"""Render the two scores in this room with Python's standard library."""
from array import array
from functools import lru_cache
from math import exp, pi, sin, tanh
from pathlib import Path
import random
import sys
import wave

RATE = 22050
TAU = 2 * pi
DESTINATION = Path(__file__).resolve().parent


@lru_cache(maxsize=320)
def voice(kind, pitch, samples):
    f = 440 * 2 ** ((pitch - 69) / 12)
    output = array("f")
    rng = random.Random(23 + pitch * 15 + samples)
    duration = samples / RATE
    last = 0
    for i in range(samples):
        t = i / RATE
        p = TAU * f * t
        release = min(1, max(0, (duration - t) / min(0.16, duration * 0.3)))
        if kind == "keys":
            y = (sin(p + 1.4 * exp(-9*t) * sin(2*p)) + .21*sin(2*p)) * exp(-2.6*t)
            attack = .008
        elif kind == "reed":
            breath = .038*sin(TAU*4.5*t)
            y = (.8*sin(p + breath) + .17*sin(2*p + breath) + .065*sin(3*p)) * (.73+.27*exp(-5*t))
            attack = .043
        elif kind == "pluck":
            y = (sin(p) + .40*sin(2*p) + .19*sin(3*p) + .08*sin(5*p)) * exp(-4.7*t)
            attack = .005
        elif kind == "bell":
            y = (sin(p) + .4*exp(-4*t)*sin(2.01*p) + .2*exp(-7*t)*sin(3.98*p))*exp(-2.4*t)
            attack = .006
        elif kind == "bass":
            y = (sin(p) + .23*sin(2*p)) * (.6+.4*exp(-4*t))
            attack = .017
        elif kind == "kick":
            y = sin(TAU*(48*t + 2.4*(1-exp(-20*t)))) * exp(-14*t)
            attack = .002
        else:
            noise = rng.uniform(-1, 1)
            y = (noise-last)*.55*exp(-30*t)
            last = noise
            attack = .002
        output.append(y * min(1,t/attack) * release)
    return output


def render(filename, bpm, chords, score, color):
    beat = 60 / bpm
    duration = len(chords)*4*beat + 1.8
    count = round(duration*RATE)
    left, right = (array("f", [0])*count for _ in range(2))

    def note(start, length, kind, pitch, gain, pan=0):
        offset = round(start*beat*RATE)
        envelope = voice(kind, pitch, max(1, round(length*beat*RATE)))
        lg, rg = gain*(1-pan*.4), gain*(1+pan*.4)
        for i, value in enumerate(envelope[:max(0,count-offset)]):
            left[offset+i] += value*lg
            right[offset+i] += value*rg

    for bar, (bass, upper) in enumerate(chords):
        start = bar * 4
        end = bar == len(chords)-1
        lift = 1.12 if 6 <= bar < len(chords)-2 else 1
        note(start, 3.6 if end else 1.55, "bass", bass, .15)
        if not end:
            note(start+2, 1.35, "bass", bass+(7 if bar%4==2 else 0), .115)
        if color == "sea":
            for step, n in enumerate((0,1,2,1,0,2,1,2) if not end else (0,1,2)):
                note(start+step/2+.015*(step%2), 1.1, "keys", upper[n], .085*lift, -.45)
            if 3 <= bar < len(chords)-2:
                for step in (1,2.5,3):
                    note(start+step,.23,"brush",42,.029,.65)
        else:
            for step in ((.5,1.75,2.5,3.5) if not end else (0,)):
                for j, pitch in enumerate(upper):
                    note(start+step+j*.028, .8 if not end else 1.9,"pluck",pitch,.080*lift,-.55)
            if not end:
                for step in ((0,2.75) if bar%4==3 else (0,2)):
                    note(start+step,.36,"kick",36,.12)
                for step in (.5,1,1.5,2.5,3,3.5):
                    note(start+step,.22,"brush",42,.033 if step%1 else .049,.72)
        for at, length, pitch in score[bar]:
            kind = "reed" if color == "sea" else "keys"
            note(start+at,length,kind,pitch,.158*lift,.22)
            if color == "sea" and bar in (3,7,11,15):
                note(start+at+.32,length*.8,"bell",pitch+12,.033,-.7)
            if color == "bay" and bar in (5,6,11,12,13):
                note(start+at+.16,length,"bell",pitch+12,.034,.7)

    frames = array("h")
    delay = round(.17*RATE)
    for i,(l,r) in enumerate(zip(left,right)):
        if i >= delay:
            l += right[i-delay]*.13
            r += left[i-delay]*.13
        fade = min(1,(count-i)/(.56*RATE))
        frames.extend((round(30000*tanh(l*1.28)*fade), round(30000*tanh(r*1.28)*fade)))
    if sys.byteorder != "little":
        frames.byteswap()
    with wave.open(str(DESTINATION / filename),"wb") as out:
        out.setparams((2,2,RATE,0,"NONE","not compressed"))
        out.writeframes(frames.tobytes())


def phrase(*items):
    return tuple(items)


def main():
    # Sixteen bars with an opening phrase, answer, higher middle and cadence.
    d = (38,(57,61,66)); bm = (35,(54,59,62)); g = (31,(55,59,62))
    a = (33,(55,61,64)); em = (40,(55,59,64)); fs = (42,(57,61,66))
    sea = [
        phrase((.5,.9,69),(1.75,.65,66),(2.5,1.4,64)),
        phrase((0,1.4,62),(1.5,.45,66),(2,1.6,69)),
        phrase((.5,.95,71),(1.5,.7,69),(2.5,1.3,67)),
        phrase((0,1.4,64),(2,.9,61),(3,.6,64)),
        phrase((0,1.45,66),(1.5,.48,69),(2,1.65,74)),
        phrase((.5,.9,73),(1.5,.75,69),(2.5,1.15,66)),
        phrase((0,1.2,67),(1.5,.68,71),(2.5,1.3,69)),
        phrase((0,.7,64),(1,.65,67),(2,1.7,69)),
        phrase((0,.9,71),(1.25,.65,74),(2,1.65,78)),
        phrase((.5,.9,76),(1.5,.65,73),(2.5,1.3,69)),
        phrase((0,1.4,74),(1.75,.6,71),(2.5,1.2,67)),
        phrase((0,1.4,68),(1.5,.5,69),(2,1.55,73)),
        phrase((0,.9,71),(1.5,.9,67),(2.5,1.2,64)),
        phrase((0,1.1,67),(1.5,.7,69),(2.5,1.1,73)),
        phrase((0,1.45,69),(1.5,.6,66),(2.5,1.1,64)),
        phrase((0,3.6,62))]
    render("潮汐来信.wav",78,[d,bm,g,a,d,fs,g,a,bm,fs,g,a,em,a,d,d],sea,"sea")
    c=(36,(55,59,64)); am=(33,(55,60,64)); f=(41,(57,60,65)); g7=(31,(55,59,65))
    dm=(38,(57,60,65)); em7=(40,(55,59,62))
    bay=[
        phrase((.5,.45,67),(1,.6,72),(2,.35,71),(2.5,.8,67)),
        phrase((0,.65,69),(1,.4,72),(1.75,.55,76),(3,.7,74)),
        phrase((.5,.55,72),(1.25,.4,69),(2,.95,65),(3.25,.48,69)),
        phrase((0,.7,67),(1.5,.4,62),(2.25,.45,65),(3,.65,67)),
        phrase((0,.5,72),(1,.5,74),(1.75,1.1,76),(3.25,.45,72)),
        phrase((.5,.7,71),(1.5,.4,67),(2.25,.9,74)),
        phrase((0,.65,69),(1,.6,72),(2,.45,77),(2.75,.85,76)),
        phrase((.5,.45,74),(1.25,.45,71),(2,1.25,67)),
        phrase((0,.6,76),(1,.45,74),(1.75,.6,72),(3,.6,69)),
        phrase((.25,.6,72),(1,.75,77),(2,.5,76),(3,.6,72)),
        phrase((0,.9,74),(1.5,.55,69),(2.25,.4,65),(3,.7,69)),
        phrase((.5,.45,71),(1,.45,74),(1.75,.9,79),(3,.5,77)),
        phrase((0,.65,76),(1,.6,72),(2,.5,71),(3,.5,67)),
        phrase((.5,.45,69),(1,.55,72),(2,1.25,77)),
        phrase((0,.7,74),(1.25,.55,71),(2,.6,67),(3,.55,62)),
        phrase((0,3.25,72))]
    render("码头晚班车.wav",84,[c,am,f,g7,c,em7,dm,g7,am,f,dm,g7,c,f,g7,c],bay,"bay")


if __name__ == "__main__":
    main()
