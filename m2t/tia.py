# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
#
# Its sound model is translated from Stella's AudioChannel, which is
# Copyright (c) 1995-2024 by Bradford W. Mott, Stephen Anthony and the Stella Team, under the
# GNU General Public License version 2 or any later version.
"""What the TIA's two sound channels sound like, the way Stella 7.0 plays them.

midi2tia uses this for its WAV previews. You hand it rows and get a WAV back:

    rows -> render() -> write_wav()

A row is what one channel's three registers hold for one TV frame: (AUDC, AUDV, AUDF).

The channel is Stella's AudioChannel, translated into Python. Inside there's a 5-bit
divider that lets everything else take a step once every AUDF + 1 clocks, a 4-bit pulse
counter and a 5-bit noise counter, and AUDC picks how the two counters feed back into each
other. So a WAV made from some rows sounds just like Stella playing the same rows. Stella
is GPL version 2 or later, and so is this file. Its code is the same as the tia_sound.py
of midi2tia's first version (only the comments differ).

Each frame's rows go in at line 233, the way a music driver running in the overscan would
write them. The output is 16-bit mono at the TIA's own sound rate: two samples a scanline,
which comes to 31,440 a second at 60 frames a second.

The two channels aren't just added together. Stella adds up their volumes (s, 0 to 30)
and plays 2s / (30 + s) of full scale (the mixing table in Stella's Audio.cxx), so we do
the same. After that, a simple high-pass filter stands in for the TV's AC-coupled input,
so a WAV player doesn't click every time the level jumps. Standard library only.
"""
import struct
import wave

CLOCKS_PER_FRAME = 262 * 2      # 262 scanlines, two sound clocks on each
SAMPLE_RATE = CLOCKS_PER_FRAME * 60     # one sample per sound clock: 31,440 a second
WRITE_CLOCK = 233 * 2           # when the rows go in: the start of line 233, in the overscan
# Stella's mixing table: how loud the output is for each total volume, 0 to 30
MIX = [2.0 * s / (30.0 + s) for s in range(31)]


class Channel:
    """One TIA sound channel. Call phase0() and then phase1() once for every sound clock.

    The names follow Stella's. The divider counts up to AUDF, and each time it gets there
    the pulse and noise counters take a step. What you hear is the pulse counter's low bit,
    times the volume.
    """

    def __init__(self):
        self.audc = self.audv = self.audf = 0
        self.clock_enable = False
        self.noise_feedback = False
        self.noise_counter_bit4 = False
        self.pulse_counter_hold = False
        self.div_counter = 0
        self.pulse_counter = 0
        self.noise_counter = 0

    def set(self, audc, audv, audf):
        # Like the real registers, these only keep their low bits: 4, 4 and 5 of them
        self.audc, self.audv, self.audf = audc & 0x0F, audv & 0x0F, audf & 0x1F

    def phase0(self):
        # The first half of a clock. If the divider said "step" last time, get ready for
        # phase1: work out whether the pulse counter sits still this step, and which bit
        # the noise counter takes in next.
        if self.clock_enable:
            self.noise_counter_bit4 = bool(self.noise_counter & 0x01)
            # AUDC's low 2 bits say when the pulse counter moves: 0 or 1, every step;
            # 2, only when the noise counter comes round to one pattern; 3, only when the
            # noise counter's low bit is set
            m = self.audc & 0x03
            if m in (0, 1):
                self.pulse_counter_hold = False
            elif m == 2:
                self.pulse_counter_hold = (self.noise_counter & 0x1E) != 0x02
            else:
                self.pulse_counter_hold = not self.noise_counter_bit4
            # The noise counter's next bit. With those low bits at 0 it mixes in the pulse
            # counter; otherwise it's a plain 5-bit noise generator that never sticks at 0.
            if m == 0:
                self.noise_feedback = bool(
                    ((self.pulse_counter ^ self.noise_counter) & 0x01)
                    or not (self.noise_counter or (self.pulse_counter != 0x0A))
                    or not (self.audc & 0x0C))
            else:
                self.noise_feedback = bool(
                    ((1 if self.noise_counter & 0x04 else 0) ^ (self.noise_counter & 0x01))
                    or self.noise_counter == 0)
        # Then tick the divider. It counts up to AUDF, says "step" and starts again at 0
        # (it also wraps at 31, in case AUDF dropped below it).
        self.clock_enable = self.div_counter == self.audf
        if self.div_counter == self.audf or self.div_counter == 0x1F:
            self.div_counter = 0
        else:
            self.div_counter += 1

    def phase1(self):
        # The second half of a clock: if it's a step, the counters move
        if self.clock_enable:
            # AUDC's high 2 bits pick the bit the pulse counter takes in (fb)
            m = self.audc >> 2
            if m == 0:
                fb = bool(((1 if self.pulse_counter & 0x02 else 0) ^ (self.pulse_counter & 0x01))
                          and self.pulse_counter != 0x0A and (self.audc & 0x03))
            elif m == 1:
                fb = not (self.pulse_counter & 0x08)
            elif m == 2:
                fb = not self.noise_counter_bit4
            else:
                fb = not ((self.pulse_counter & 0x02) or not (self.pulse_counter & 0x0E))
            # The noise counter shifts right, taking in the bit phase0 worked out
            self.noise_counter >>= 1
            if self.noise_feedback:
                self.noise_counter |= 0x10
            # And the pulse counter steps too, unless phase0 said to hold it. Stella keeps it
            # this way: shifted right with the low 3 bits flipped, and fb as the new top bit.
            if not self.pulse_counter_hold:
                self.pulse_counter = (~(self.pulse_counter >> 1)) & 0x07
                if fb:
                    self.pulse_counter |= 0x08
        # What the channel puts out right now: its volume, or nothing
        return (self.pulse_counter & 0x01) * self.audv


def render(rows0, rows1, tail_frames=30, gain=0.9):
    """Play two channels' rows, and give back the sound as a list of floats from -1 to 1.

    rows0 and rows1 are lists of (AUDC, AUDV, AUDF), one for each TV frame. Each channel
    goes quiet (AUDV 0) the frame after its last row, and the sound carries on for another
    tail_frames frames after the longer one does. gain turns it all down a little, so
    there's some headroom.
    """
    chans = [Channel(), Channel()]
    rows = [list(rows0), list(rows1)]
    frames = max(len(rows[0]), len(rows[1])) + 1 + tail_frames
    out = []
    hp_x = hp_y = 0.0           # the high-pass filter's last input and output
    c0, c1 = chans
    for f in range(frames):
        for c in range(CLOCKS_PER_FRAME):
            # At line 233 each channel gets this frame's row, or goes quiet once they run out
            if c == WRITE_CLOCK:
                for ch in (0, 1):
                    if f < len(rows[ch]):
                        chans[ch].set(*rows[ch][f])
                    elif f == len(rows[ch]):
                        chans[ch].audv = 0
            # One clock of both channels, their volumes added up and mixed the way Stella does
            c0.phase0()
            v = c0.phase1()
            c1.phase0()
            v += c1.phase1()
            x = MIX[v] * gain
            y = x - hp_x + 0.995 * hp_y          # the high-pass: the TV's AC coupling
            hp_x, hp_y = x, y
            out.append(max(-1.0, min(1.0, y)))
    return out


def write_wav(path, samples):
    # Save the samples as a 16-bit mono WAV at the TIA's sound rate
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(b''.join(struct.pack('<h', int(s * 32000)) for s in samples))
