# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""Finding the best key for a song on the TIA.

The TIA can't play just any pitch. It divides its sound clock (31,440 Hz) by AUDF + 1, and
then by the length of the waveform AUDC picks. So each AUDC only gives you 32 notes, and
they get really far apart at the top.

So instead of playing the song exactly as written, we shift the whole thing around until
its notes land as close as we can get to pitches the TIA actually has:

  - transpose it anywhere from -12 to +12 semitones
  - nudge it sharp or flat, -50 to +50 cents, in 2-cent steps
  - move each voice up or down an octave

Every combination gets a score (lower is better) and we keep the best one. The score looks
at how far off the notes are (long notes count more), whether the jumps between notes
still sound right, the single worst note, and whether each voice ended up somewhere it
sounds good. Moving the key costs a little too, so the song stays near its own key.

This is the first version's fit, unchanged, plus two extras its songs never needed:
  - if nothing fits the normal ranges, we try again with wider ones
  - fold: a bass note that's a quarter tone or more off can drop an octave, if the TIA
    has a closer pitch down there (low pitches are packed tighter). It's off unless you
    ask for it, so the first version's songs still come out the same.
"""
import bisect
import math

from . import tia

CLOCK = tia.SAMPLE_RATE                         # 31,440 sound clocks a second
PERIOD = {4: 2, 12: 6, 6: 31, 1: 15, 7: 31}     # AUDC -> how many clocks one AUDF step lasts
VOICE_SEL = ((12, 6, 1), (4, 12, 6))            # the 3 AUDCs each voice can pick from (bass, melody)
BIAS = {4: 0, 12: 0, 6: 3, 1: 6}                # a few cents' handicap for the buzzier waveforms

VOICE_GRID = {'mel': VOICE_SEL[1], 'bass': VOICE_SEL[0]}
VOICE_HZ = {'mel': (160, 1400), 'bass': (32, 700)}      # each voice has to fit in here...
WIDE_HZ = {'mel': (100, 2000), 'bass': (30, 1000)}      # ...or in here, if nothing fits
VOICE_HOME = {'mel': 700.0, 'bass': 150.0}              # where each voice sounds best
VOICE_OCT = {'mel': (-12, 0, 12), 'bass': (-12, 0)}     # octave moves we'll try
VOICE_WEIGHT = {'mel': 1.0, 'bass': 0.5}                # the melody's tuning matters more
FOLD_AT = 25            # a bass note has to be this many cents off before it can drop...
FOLD_GAIN = 10          # ...and it has to land at least this much closer down there


def grid(audcs):
    """Every pitch a voice can play, lowest first.

    Each one is (cents away from A440, which of the voice's AUDCs, AUDF, Hz).
    """
    pitches = []
    for pick, audc in enumerate(audcs):
        for audf in range(32):
            hz = CLOCK / PERIOD[audc] / (audf + 1)
            pitches.append((1200 * math.log2(hz / 440.0), pick, audf, hz))
    return sorted(pitches)


def nearest(pitches, pitch_cents, cents, audcs=None):
    """Find the pitch closest to `cents`. Returns (how far off it is, the pitch).

    The buzzy waveforms get a small handicap (BIAS), so they only win when they really are
    closer. `pitch_cents` is just the first column of `pitches`, so we can bisect it.
    """
    i = bisect.bisect_left(pitch_cents, cents)
    best = None
    # The answer is always close by, so we only check a few pitches on each side
    for j in range(max(0, i - 6), min(len(pitches), i + 6)):
        error = pitches[j][0] - cents
        score = abs(error) + (BIAS[audcs[pitches[j][1]]] if audcs else 0)
        if best is None or score < best[0]:
            best = (score, error, pitches[j])
    return best[1:]


def hz_of(note):
    return 440.0 * 2 ** ((note - 69) / 12)


def usage(events):
    """Count up how a voice uses its notes.

    Returns ({note: frames it's heard}, {(from, to): times we jump from one to the other}).
    A long rest (over 20 frames) breaks the chain, so a jump across it doesn't count.
    """
    heard, steps, last = {}, {}, None
    for event in events:
        if event[0] == 'note':
            note, frames = event[1], event[2]
            heard[note] = heard.get(note, 0) + frames
            if last is not None and last != note:
                steps[(last, note)] = steps.get((last, note), 0) + 1
            last = note
        elif event[0] == 'rest' and event[1] > 20:
            last = None
    return heard, steps


def fit(voices, force=None, fold=False):
    """Find the key, detune and octaves that make the song sound best on the TIA.

    voices  {'mel': events, 'bass': events}
    force   pin any of the settings yourself, like {'t': 2, 'd': -10, 'oct': {'bass': -12}}
    fold    let off-pitch bass notes drop an octave (see the top of the file)

    Gives back a dict:
      't'     how many semitones the song moved
      'd'     the detune, in cents
      'oct'   {voice: octave move}
      'map'   {voice: {MIDI note: (AUDC pick, AUDF, Hz, cents off)}}
      'fold'  {voice: {MIDI note: -12}} for the bass notes that got dropped
      'wide'  True if it only fit in the wider ranges
    """
    try:
        out = _search(voices, force, VOICE_HZ, fold)
        out['wide'] = False
    except ValueError:
        # Nothing fits the normal ranges. Try again with roomier ones; the notes out past
        # the usual range will just come out a bit more out of tune.
        out = _search(voices, force, WIDE_HZ, fold)
        out['wide'] = True
    return out


def _search(voices, force, ranges, fold=False):
    pitches = {voice: grid(VOICE_GRID[voice]) for voice in voices}
    pitch_cents = {voice: [p[0] for p in pitches[voice]] for voice in voices}
    usage_of = {voice: usage(events) for voice, events in voices.items()}

    def closest(voice, cents):
        """The nearest pitch for one note: (cents off, the pitch, semitones moved).

        With fold on, a bass note that's FOLD_AT cents or more off (and not already down
        low) drops an octave if that lands it at least FOLD_GAIN cents closer.
        """
        error, pitch = nearest(pitches[voice], pitch_cents[voice], cents, VOICE_GRID[voice])
        if fold and voice == 'bass' and abs(error) >= FOLD_AT and 440.0 * 2 ** (cents / 1200) > VOICE_HOME[voice]:
            lower_error, lower_pitch = nearest(pitches[voice], pitch_cents[voice], cents - 1200, VOICE_GRID[voice])
            if abs(lower_error) <= abs(error) - FOLD_GAIN:
                return lower_error, lower_pitch, -12
        return error, pitch, 0

    def rms(pairs):
        total_weight = sum(weight for _, weight in pairs)
        return math.sqrt(sum(e * e * weight for e, weight in pairs) / total_weight) if total_weight else 0.0

    def score(voice, shift, detune, octave):
        """How bad this voice sounds with these settings, lower is better. None if a note
        falls outside the voice's range."""
        heard, steps = usage_of[voice]
        notes = list(heard)
        freqs = [hz_of(note + shift + octave) * 2 ** (detune / 1200) for note in notes]
        low, high = ranges[voice]
        if min(freqs) < low or max(freqs) > high:
            return None
        errors = {note: closest(voice, (note + shift + octave - 69) * 100 + detune)[0] for note in notes}

        # How far off the notes are, with the long ones counting more
        total = rms([(errors[note], heard[note]) for note in notes])
        # Whether the jumps between notes are still the right size
        total += rms([(errors[b] - errors[a], count) for (a, b), count in steps.items()])
        # The single worst note
        total += max(abs(e) for e in errors.values()) / 3
        # And how far the voice ended up from where it sounds best
        middle = math.exp(sum(math.log(f) * heard[note] for f, note in zip(freqs, notes)) / sum(heard.values()))
        total += 12 * abs(math.log2(middle / VOICE_HOME[voice]))
        return total * VOICE_WEIGHT[voice]

    # Try every key and detune, and keep whichever sounds best
    best = None
    shifts = [force['t']] if force and 't' in force else range(-12, 13)
    detunes = [force['d']] if force and 'd' in force else range(-50, 51, 2)
    for shift in shifts:
        for detune in detunes:
            total, octaves = abs(shift) * 0.5, {}       # half a point for each semitone moved
            for voice in voices:
                tries = [force['oct'][voice]] if force and 'oct' in force else VOICE_OCT[voice]
                options = [(score(voice, shift, detune, octave), octave) for octave in tries]
                options = [x for x in options if x[0] is not None]
                if not options:
                    total = None        # this voice doesn't fit at all in this key
                    break
                cost, octave = min(options)
                total += cost
                octaves[voice] = octave
            if total is not None and (best is None or total < best[0]):
                best = (total, shift, detune, octaves)
    if best is None:
        raise ValueError('no key fits: a voice spans more than the TIA can play '
                         '(melody %d-%d Hz, bass %d-%d Hz); play fewer bars, or move a passage'
                         % (ranges['mel'] + ranges['bass']))

    # Now write down where every note landed with the winning settings
    _, shift, detune, octaves = best
    out = {'t': shift, 'd': detune, 'oct': octaves, 'map': {}, 'fold': {}}
    for voice in voices:
        out['map'][voice], out['fold'][voice] = {}, {}
        for note in usage_of[voice][0]:
            error, pitch, moved = closest(voice, (note + shift + octaves[voice] - 69) * 100 + detune)
            out['map'][voice][note] = (pitch[1], pitch[2], pitch[3], error)
            if moved:
                out['fold'][voice][note] = moved
    return out
