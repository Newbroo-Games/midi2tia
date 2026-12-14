# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""Reading MIDI files, with nothing but the standard library.

Call read(path) and you get back a Song. It has the file's timing (ticks a quarter note,
tempo changes, time signatures), every track's notes, and its parts. A part is one track
and one channel that actually has notes on it. Parts are numbered from 1, and each one
remembers which instrument its channel was set to (General MIDI program changes), so
--list can show you what's what.

Every note is a tuple: (start tick, length in ticks, MIDI key, velocity, channel 0-15).
Channel 9 is General MIDI's drum channel (--list shows it as 10, since people count
channels from 1).

It reads formats 0, 1 and 2, running status, and any number of ticks a quarter, but not
SMPTE time. Chunks it doesn't know are skipped, and a note that's still sounding when its
track runs out just ends there.

This started out as the first version's midi.py (2026-11-11), and for any valid file it
still reads exactly the same notes.
"""
import struct

DRUM_CHANNEL = 9        # General MIDI's drums (channel 10, counting from 1)

# General MIDI's instruments, in program number order (0 to 127)
GM_INSTRUMENTS = [
    'Acoustic Grand Piano', 'Bright Acoustic Piano', 'Electric Grand Piano', 'Honky-tonk Piano',
    'Electric Piano 1', 'Electric Piano 2', 'Harpsichord', 'Clavinet',
    'Celesta', 'Glockenspiel', 'Music Box', 'Vibraphone', 'Marimba', 'Xylophone',
    'Tubular Bells', 'Dulcimer',
    'Drawbar Organ', 'Percussive Organ', 'Rock Organ', 'Church Organ', 'Reed Organ',
    'Accordion', 'Harmonica', 'Tango Accordion',
    'Nylon Guitar', 'Steel Guitar', 'Jazz Guitar', 'Clean Guitar', 'Muted Guitar',
    'Overdriven Guitar', 'Distortion Guitar', 'Guitar Harmonics',
    'Acoustic Bass', 'Finger Bass', 'Pick Bass', 'Fretless Bass', 'Slap Bass 1', 'Slap Bass 2',
    'Synth Bass 1', 'Synth Bass 2',
    'Violin', 'Viola', 'Cello', 'Contrabass', 'Tremolo Strings', 'Pizzicato Strings',
    'Orchestral Harp', 'Timpani',
    'String Ensemble 1', 'String Ensemble 2', 'Synth Strings 1', 'Synth Strings 2',
    'Choir Aahs', 'Voice Oohs', 'Synth Voice', 'Orchestra Hit',
    'Trumpet', 'Trombone', 'Tuba', 'Muted Trumpet', 'French Horn', 'Brass Section',
    'Synth Brass 1', 'Synth Brass 2',
    'Soprano Sax', 'Alto Sax', 'Tenor Sax', 'Baritone Sax', 'Oboe', 'English Horn', 'Bassoon',
    'Clarinet',
    'Piccolo', 'Flute', 'Recorder', 'Pan Flute', 'Blown Bottle', 'Shakuhachi', 'Whistle',
    'Ocarina',
    'Square Lead', 'Sawtooth Lead', 'Calliope Lead', 'Chiff Lead', 'Charang Lead', 'Voice Lead',
    'Fifths Lead', 'Bass + Lead',
    'New Age Pad', 'Warm Pad', 'Polysynth Pad', 'Choir Pad', 'Bowed Pad', 'Metallic Pad',
    'Halo Pad', 'Sweep Pad',
    'Rain FX', 'Soundtrack FX', 'Crystal FX', 'Atmosphere FX', 'Brightness FX', 'Goblins FX',
    'Echoes FX', 'Sci-fi FX',
    'Sitar', 'Banjo', 'Shamisen', 'Koto', 'Kalimba', 'Bagpipe', 'Fiddle', 'Shanai',
    'Tinkle Bell', 'Agogo', 'Steel Drums', 'Woodblock', 'Taiko Drum', 'Melodic Tom',
    'Synth Drum', 'Reverse Cymbal',
    'Guitar Fret Noise', 'Breath Noise', 'Seashore', 'Bird Tweet', 'Telephone Ring',
    'Helicopter', 'Applause', 'Gunshot',
]

NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']


def name(key):
    """A MIDI key's name: 60 is C4, 69 is A4."""
    return NOTE_NAMES[key % 12] + str(key // 12 - 1)


def key_of(text):
    """Turn a note name like C4, F#3 or Bb2 into its MIDI key. A plain number like 60 works
    too."""
    spelled = text.strip()
    if spelled.lstrip('-').isdigit():
        return int(spelled)
    letter = spelled[0].upper()
    if letter not in 'CDEFGAB':
        raise ValueError('not a note name: ' + text)
    key = NOTE_NAMES.index(letter)
    # Then any number of sharps and flats, and whatever's left is the octave
    i = 1
    while i < len(spelled) and spelled[i] in '#b':
        key += 1 if spelled[i] == '#' else -1
        i += 1
    return key + 12 * (int(spelled[i:]) + 1)


class Song:
    """Everything read() found in a MIDI file."""

    def __init__(self):
        self.format = 1         # the file's format: 0, 1 or 2
        self.tpq = 480          # ticks a quarter note
        self.tempos = []        # (tick, microseconds a quarter note)
        self.timesigs = []      # (tick, top number, bottom number), so 6/8 is (tick, 6, 8)
        self.tracks = []        # each track: {'name': its name, 'notes': [note, ...]}
        self.parts = []         # what's in a part is spelled out in read()
        self.warnings = []      # anything odd we ran into, for --list to show

    def seconds(self, tick):
        """When a tick comes along, in seconds, going through the tempo changes on the way."""
        tempos = sorted(self.tempos) or [(0, 500000)]
        if tempos[0][0] > 0:
            tempos.insert(0, (0, 500000))       # 120 bpm until the file says otherwise
        # Add up each stretch at its own tempo until we get to the tick
        elapsed, last_tick, tempo = 0.0, 0, tempos[0][1]
        for change_tick, new_tempo in tempos[1:]:
            if change_tick >= tick:
                break
            elapsed += (change_tick - last_tick) * tempo / self.tpq / 1e6
            last_tick, tempo = change_tick, new_tempo
        return elapsed + (tick - last_tick) * tempo / self.tpq / 1e6

    def first_tempo(self):
        """The tempo the song starts at, in microseconds a quarter note.

        If nothing's set right at the start we take the first one the file gives, and if it
        gives none at all, 500000 (120 bpm).
        """
        at_start = [tempo for tick, tempo in sorted(self.tempos) if tick == 0]
        return at_start[-1] if at_start else (sorted(self.tempos)[0][1] if self.tempos else 500000)

    def bar_ticks(self):
        """How many ticks a bar lasts, going by the first time signature (4/4 if there's
        none)."""
        top, bottom = (self.timesigs[0][1], self.timesigs[0][2]) if self.timesigs else (4, 4)
        return self.tpq * 4 * top // bottom

    def end_tick(self):
        """The tick where the last note ends."""
        return max((note[0] + note[1] for track in self.tracks for note in track['notes']),
                   default=0)

    def part(self, number):
        """Look up a part by its number, the one --list shows."""
        for part in self.parts:
            if part['n'] == number:
                return part
        raise KeyError('no part %d (the file has %d; --list shows them)'
                       % (number, len(self.parts)))


def _read_number(data, i):
    """Read one of MIDI's variable-length numbers, starting at data[i].

    They come 7 bits a byte, the top bits first, and every byte but the last has its high
    bit set. Gives back the number and where the next thing starts.
    """
    number = 0
    while True:
        byte = data[i]
        i += 1
        number = (number << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return number, i


def read(path):
    """Read a MIDI file into a Song.

    Each of its parts is a dict:
      'n'        its number, counting from 1 (what --list shows and --melody takes)
      'track'    the track it's from, counting from 0
      'chan'     its channel, 0-15
      'name'     the track's name ('' if it hasn't got one)
      'program'  the General MIDI instrument its channel was set to, or None
      'notes'    its notes, sorted by when they start
    """
    with open(path, 'rb') as f:
        data = f.read()
    if data[:4] != b'MThd':
        raise ValueError('not a MIDI file: ' + str(path))
    header_length, file_format, track_count, division = struct.unpack('>IHHH', data[4:14])
    song = Song()
    song.format = file_format
    if division & 0x8000:
        raise ValueError('SMPTE time division is not supported')
    song.tpq = division
    chunk_at = 8 + header_length
    programs = []           # for each track: {channel: the first program it was set to}
    while len(song.tracks) < track_count and chunk_at + 8 <= len(data):
        # A chunk is a 4-letter tag, its length in 4 bytes, then that many bytes
        tag = data[chunk_at:chunk_at + 4]
        chunk_length = struct.unpack('>I', data[chunk_at + 4:chunk_at + 8])[0]
        at, end = chunk_at + 8, min(chunk_at + 8 + chunk_length, len(data))
        chunk_at = chunk_at + 8 + chunk_length
        if tag != b'MTrk':
            song.warnings.append('skipped a %r chunk' % tag)
            continue

        # Walk through the track's events one at a time
        tick, running_status = 0, 0
        # The notes that have started but not ended yet: {(channel, key): [(start tick,
        # velocity), ...]}
        sounding = {}
        track = {'name': '', 'notes': []}
        track_programs = {}
        try:
            while at < end:
                delta, at = _read_number(data, at)
                tick += delta
                byte = data[at]
                if byte == 0xFF:
                    # A meta event: FF, its type, a length, then that many bytes
                    meta_type = data[at + 1]
                    length, at = _read_number(data, at + 2)
                    body = data[at:at + length]
                    at += length
                    if meta_type == 0x51 and length >= 3:           # a tempo change
                        song.tempos.append((tick, int.from_bytes(body[:3], 'big')))
                    elif meta_type == 0x58 and length >= 2:         # a time signature
                        song.timesigs.append((tick, body[0], 2 ** body[1]))
                    elif meta_type == 0x03 and not track['name']:   # the track's name
                        track['name'] = body.decode('latin-1').strip()
                    elif meta_type == 0x2F:                         # the end of the track
                        break
                    continue
                if byte in (0xF0, 0xF7):
                    # Sysex: we just skip over it
                    length, at = _read_number(data, at + 1)
                    at += length
                    continue
                # A byte with its high bit set is a new status. Without one, the last status
                # carries on (running status), and this byte is already the first data byte.
                if byte & 0x80:
                    running_status = byte
                    at += 1
                status = running_status
                command, channel = status & 0xF0, status & 0x0F
                # Most events carry two data bytes; program changes and channel pressure
                # carry one
                if command in (0x80, 0x90, 0xA0, 0xB0, 0xE0):
                    data1, data2 = data[at], data[at + 1]
                    at += 2
                else:
                    data1, data2 = data[at], 0
                    at += 1
                if command == 0x90 and data2 > 0:
                    # A note starts (data1 is the key, data2 the velocity)
                    sounding.setdefault((channel, data1), []).append((tick, data2))
                elif command == 0x80 or (command == 0x90 and data2 == 0):
                    # A note ends (a note on with velocity 0 counts as an end too). If that
                    # key is sounding more than once, the oldest one ends.
                    waiting = sounding.get((channel, data1))
                    if waiting:
                        start, velocity = waiting.pop(0)
                        track['notes'].append((start, tick - start, data1, velocity, channel))
                elif command == 0xC0:
                    # A program change: only the first one on each channel counts
                    track_programs.setdefault(channel, data1)
        except IndexError:
            song.warnings.append('track %d is cut short' % len(song.tracks))

        # Anything still sounding when the track ran out ends right there
        hanging = sum(len(waiting) for waiting in sounding.values())
        if hanging:
            song.warnings.append('track %d: %d notes never ended (ended at the track\'s end)'
                                 % (len(song.tracks), hanging))
            for (channel, key), waiting in sounding.items():
                for start, velocity in waiting:
                    track['notes'].append((start, tick - start, key, velocity, channel))
        track['notes'].sort()
        song.tracks.append(track)
        programs.append(track_programs)

    # A track that never set a channel's instrument borrows it from any track that did
    # (lots of files put all their program changes in one track, like a conductor track).
    # The first track to set it wins.
    program_anywhere = {}
    for track_programs in programs:
        for channel, program in track_programs.items():
            program_anywhere.setdefault(channel, program)

    # Now split each track into parts, one for each channel it plays on
    number = 0
    for track_index, track in enumerate(song.tracks):
        for channel in sorted({note[4] for note in track['notes']}):
            number += 1
            program = programs[track_index].get(channel, program_anywhere.get(channel))
            song.parts.append({'n': number, 'track': track_index, 'chan': channel,
                               'name': track['name'], 'program': program,
                               'notes': [note for note in track['notes'] if note[4] == channel]})
    return song


def instrument(part):
    """The name of a part's instrument, to show people."""
    if part['chan'] == DRUM_CHANNEL:
        return 'Drums'
    if part['program'] is None:
        return '(no program)'
    return GM_INSTRUMENTS[part['program']]
