# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""Throwing awkward MIDI files at the reader.

Each file here is put together by hand to trip the reader up in some way:

  - running status that carries on across a meta event
  - a note that's never ended
  - several channels in one track (format 0)
  - a program change that sits in a different track from its notes
  - a chunk type the reader doesn't know
  - a file that's cut off partway through

    python tests/test_smf.py
"""
import os
import struct
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from m2t import smf                                             # noqa: E402

fails = []


def check(what, ok, detail=''):
    """Print how one check went, and remember it if it failed."""
    print('  %-4s %s%s' % ('ok' if ok else 'FAIL', what, (': %s' % detail) if not ok else ''))
    if not ok:
        fails.append(what)


def vlq(value):
    """A number the way MIDI writes it: 7 bits a byte, the biggest part first, and the top
    bit set on every byte but the last."""
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.insert(0, 0x80 | (value & 0x7F))
        value >>= 7
    return bytes(out)


def track(events):
    """Make an MTrk chunk out of a list of (delta time, event bytes). The end of track gets
    added for you."""
    body = b''.join(vlq(delta) + event for delta, event in events) + vlq(0) + b'\xFF\x2F\x00'
    return b'MTrk' + struct.pack('>I', len(body)) + body


def midi_file(fmt, tracks, tpq=96, extra=b''):
    """Put a header in front of some chunks to make a whole file. Anything in `extra` goes
    in right after the header."""
    return b'MThd' + struct.pack('>IHHH', 6, fmt, len(tracks), tpq) + extra + b''.join(tracks)


def read_bytes(data):
    """Hand some bytes to the reader. It only reads files, so they take a quick trip through
    a temporary one."""
    fd, path = tempfile.mkstemp(suffix='.mid')
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
    try:
        return smf.read(path)
    finally:
        os.remove(path)


print('The MIDI reader on awkward files')

# Running status: a 90 (note on), then bare data bytes with no status byte of their own.
# A meta event comes in between, and then there's more running status after it.
notes_track = track([(0, b'\x90\x3C\x40'), (0, b'\x40\x40'), (48, b'\x3C\x00'),
                     (0, b'\xFF\x01\x03abc'), (0, b'\x40\x00'), (0, b'\x43\x50'),
                     (48, b'\x43\x00')])
song = read_bytes(midi_file(0, [notes_track]))
check('running status across a meta event: 3 notes',
      [note[:3] for note in song.tracks[0]['notes']] == [(0, 48, 60), (0, 48, 64), (48, 48, 67)],
      song.tracks[0]['notes'])

# A note that's never ended should end where the track does, with a warning
notes_track = track([(0, b'\x90\x3C\x40'), (96, b'\x80\x3C\x00'), (0, b'\x90\x3E\x40'),
                     (200, b'\xFF\x01\x00')])
song = read_bytes(midi_file(0, [notes_track]))
check('a hanging note ends at the track\'s end',
      song.tracks[0]['notes'][-1][:3] == (96, 200, 62)
      and any('never ended' in warning for warning in song.warnings),
      (song.tracks[0]['notes'], song.warnings))

# Format 0 with three channels in the one track (one of them drums), and program changes
notes_track = track([(0, b'\xC0\x28'), (0, b'\xC1\x21'), (0, b'\x90\x48\x40'),
                     (0, b'\x91\x30\x40'), (0, b'\x99\x24\x40'), (96, b'\x80\x48\x00'),
                     (0, b'\x81\x30\x00'), (0, b'\x89\x24\x00')])
song = read_bytes(midi_file(0, [notes_track]))
check('format 0: one part a channel, numbered 1-3',
      [(part['n'], part['chan']) for part in song.parts] == [(1, 0), (2, 1), (3, 9)],
      [(part['n'], part['chan']) for part in song.parts])
check('instruments: Violin, Finger Bass, Drums',
      [smf.instrument(part) for part in song.parts] == ['Violin', 'Finger Bass', 'Drums'],
      [smf.instrument(part) for part in song.parts])

# Format 1: the program change sits in the conductor track (along with the tempo), but it's
# meant for the channel the notes in track 2 use
conductor = track([(0, b'\xFF\x51\x03\x07\xA1\x20'), (0, b'\xC0\x49')])
flute_track = track([(0, b'\x90\x4C\x40'), (96, b'\x80\x4C\x00')])
song = read_bytes(midi_file(1, [conductor, flute_track]))
check('format 1: a program change in another track',
      [smf.instrument(part) for part in song.parts] == ['Flute'] and song.first_tempo() == 500000,
      ([smf.instrument(part) for part in song.parts], song.first_tempo()))

# A chunk the reader doesn't know, between the tracks, should just get skipped
junk = b'XFIR' + struct.pack('>I', 4) + b'abcd'
song = read_bytes(midi_file(1, [conductor, junk, flute_track]))
check('an unknown chunk is skipped',
      len(song.parts) == 1 and any('skipped' in warning for warning in song.warnings),
      song.warnings)

# A file that's cut off in the middle of a track should still keep the notes before the cut
whole = midi_file(0, [track([(0, b'\x90\x3C\x40'), (48, b'\x80\x3C\x00'), (0, b'\x90\x3E\x40'),
                             (48, b'\x80\x3E\x00')])])
song = read_bytes(whole[:-9])
check('a file cut short: the notes before the cut',
      [note[2] for note in song.tracks[0]['notes']][:1] == [60] and song.warnings,
      (song.tracks[0]['notes'], song.warnings))

# And note names, both ways
check('key names: C4 60, F#3 54, Bb2 46, 69 69',
      [smf.key_of(name) for name in ('C4', 'F#3', 'Bb2', '69')] == [60, 54, 46, 69]
      and smf.name(61) == 'C#4')

print()
if fails:
    print('FAILED: %d' % len(fails))
    sys.exit(1)
print('PASSED: the reader handles every awkward file')
