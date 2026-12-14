# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""Picking a melody and a bass out of a MIDI file, and timing them in frames.

The TIA only has two sound channels, so the whole song has to come down to two voices: the
melody (channel 1) and the bass (channel 0). Each one plays a single note at a time, so we
have to choose which notes make it in:
  - the melody takes the top line of the notes it's given (where a chord starts, its highest note)
  - the bass takes the bottom line (where a chord starts, its lowest note)

There are two ways to read a line (the `lines` setting):
  'onset'     the first version's way. A note joins the line if it's the highest (or lowest,
              for the bass) of the notes starting with it, unless the line's note before is
              higher (lower) and still sounding.
  'sounding'  a note only joins the line if nothing higher (lower) is sounding when it
              starts. This is for a part with both hands in it: a right-hand note between
              two left-hand notes can't take over the bass while the left hand's note is
              still going.
Either way, a note in the line ends where the line's next note starts.

When one part has both hands in it (a piano piece in a single track), the melody and the
bass end up reading the same notes, and `split` decides who gets what:
  'deal'      (the usual one) a note on top of whatever's sounding goes to the melody, one at
              the bottom goes to the bass, and a note sounding on its own goes to whichever
              voice played closer to it last. So the top of an arpeggio during a rest in the
              right hand stays in the bass, and a right-hand run with the left hand quiet
              stays in the melody.
  a MIDI key  a fixed split between the hands: the melody gets that key and up, the bass
              gets everything below it.

What comes out is a list of events for each voice, both the same length in frames:
  ('note', key, frames, slurred)   play a MIDI key for this many frames (slurred: runs
                                   straight into the next note, no release gap)
  ('rest', frames)                 stay quiet this many frames
  ('env', name)                    use this volume shape (from envelopes.py) from here on
  ('att', attenuation)             play this many volume levels quieter from here on

This is the first version's arrange, plus `split` and the 'sounding' lines. With
lines='onset' and no split, you get exactly the first version's events.
"""
import math

VEL_REF = 0.9           # a voice's "loud" velocity: the one 90% of its notes are at or under
VEL_MOST = 6            # the most levels we'll ever turn a soft note down
VEL_STEP = 2            # a smaller change than this isn't worth it: the note keeps the level before


def velocity_att(velocities, per_halving):
    """Work out how much quieter each velocity in one voice should play.

    Returns {velocity: attenuation}. The voice's loud notes (see VEL_REF) get 0, and each
    time the velocity halves below that, a note gets `per_halving` levels quieter, up to
    VEL_MOST at most.
    """
    if not velocities:
        return {}
    loud = sorted(velocities)[int(VEL_REF * (len(velocities) - 1))]
    # Round to the nearest level, and keep it between 0 and VEL_MOST
    return {velocity: min(VEL_MOST, max(0, int(math.floor(
                per_halving * math.log2(loud / velocity) + 0.5))))
            for velocity in set(velocities)}


# The spec is a dict of settings for arrange(). Only melody_from, bass_from and fpq have to
# be there; everything else is optional.
#   melody_from, bass_from   the notes each voice picks from: a list of parts, each one a list
#               of notes (start tick, length in ticks, key, velocity, channel)
#   split       'deal', or a MIDI key: melody_from's notes from that key up, bass_from's below it
#   lines       'onset' (the default) or 'sounding'
#   bars        which bars to play, as [(first, last), ...] in order (a pickup bar counts as bar 1)
#   fpq         frames per quarter note (there are 60 frames a second), which sets the tempo
#   env         {'mel': name, 'bass': name}: the envelope each voice starts with
#   mel_env_at, bass_env_at  {source bar: envelope name from there on}
#   tail        how many frames to hold the last notes past where they're written to end
#   final_env   {voice: name}: the envelope for each voice's last note (usually a fade)
#   mel_att, bass_att        {source bar: attenuation from there on} (the dynamics)
#   velocity    how many levels quieter a note gets each time its MIDI velocity halves (0 or
#               missing turns it off). Each voice is measured against its own loud notes (the
#               velocity VEL_REF of its notes are at or under). Those play as normal, and a
#               softer note plays that many levels quieter per halving (VEL_MOST at most), on
#               top of mel_att / bass_att.
#   mel_shift, bass_shift    [(first, last, semitones[, lowest key, highest key])]: move the
#               notes in those bars by that many semitones (only the keys in that range, if
#               one's given). first and last are bars, or (bar, beat) pairs to start or stop
#               partway through a bar.
#   mel_fill, bass_fill      a gap of this many 16ths or less gets filled by stretching the
#               note before it
#   mel_min, bass_min        a note shorter than this many frames gets added onto the note
#               before it
#   bass_from_inner          the melody parts' notes under their top line go to the bass too
#   last_key    {voice: MIDI key}: swap in a different last note for that voice
#   append      notes to add after the last bar: {voice: [(key, or None for a rest, 16ths),
#               ('att', attenuation)]}
#   force       pick the fit's settings by hand: {'t': semitones, 'd': cents, 'oct': {...}}


def notes_in(pools, t0, t1):
    """Every note that starts between ticks t0 and t1 (not counting t1).

    `pools` is a list of note lists, one per part. Gives back a list of (start, end, key),
    with any note that runs past t1 cut off there.
    """
    out = []
    for notes in pools:
        for start, duration, key, velocity, channel in notes:
            if t0 <= start < t1 and duration > 0:
                out.append((start, min(start + duration, t1), key))
    return out


def top_line(notes):
    """The melody's line, read the 'onset' way.

    Wherever notes start, we take the highest one, unless the line's note before it is
    higher and still sounding. Each note gets cut off where the next one in the line starts.
    """
    highest = {}                    # start tick: (end, key) of the highest note starting there
    for start, end, key in notes:
        if start not in highest or key > highest[start][1]:
            highest[start] = (end, key)
    line = []
    for start in sorted(highest):
        end, key = highest[start]
        if line and line[-1][1] > start:
            # The note before is still sounding. If it's higher, it wins and we skip this
            # one; if not, it gets cut off here.
            if line[-1][2] > key:
                continue
            line[-1] = (line[-1][0], start, line[-1][2])
        line.append((start, end, key))
    return line


def bottom_line(notes):
    """The bass's line, read the 'onset' way.

    Wherever notes start, we take the lowest one. Each note gets cut off where the next one
    in the line starts.
    """
    lowest = {}                     # start tick: (end, key) of the lowest note starting there
    for start, end, key in notes:
        if start not in lowest or key < lowest[start][1]:
            lowest[start] = (end, key)
    line = []
    for start in sorted(lowest):
        end, key = lowest[start]
        if line and line[-1][1] > start:
            line[-1] = (line[-1][0], start, line[-1][2])
        line.append((start, end, key))
    return line


def sounding_line(notes, top):
    """A line read the 'sounding' way: the top line if `top` is true, else the bottom one.

    A note only joins the line if nothing higher (or lower, for the bottom line) is sounding
    when it starts, counting the other notes that start at the same moment. Each note gets
    cut off where the next one in the line starts.
    """
    better = (lambda a, b: a > b) if top else (lambda a, b: a < b)
    # The best note starting at each tick (on a tie, the one that lasts longer)
    best = {}
    for start, end, key in notes:
        if (start not in best or better(key, best[start][1])
                or (key == best[start][1] and end > best[start][0])):
            best[start] = (end, key)
    starts = sorted(best)
    in_order = sorted(notes)
    line, sounding, i = [], [], 0
    for start in starts:
        # Catch up on the notes that started before this one, and drop the ones that ended
        while i < len(in_order) and in_order[i][0] < start:
            sounding.append(in_order[i])
            i += 1
        sounding = [note for note in sounding if note[1] > start]
        end, key = best[start]
        # Something better is still ringing, so this note doesn't make the line
        if any(better(note[2], key) for note in sounding):
            continue
        if line and line[-1][1] > start:
            line[-1] = (line[-1][0], start, line[-1][2])
        line.append((start, end, key))
    return line


def line_of(notes, voice, rule):
    """Read one voice's line out of its notes, the 'onset' or the 'sounding' way."""
    if rule == 'sounding':
        return sounding_line(notes, voice == 'mel')
    return top_line(notes) if voice == 'mel' else bottom_line(notes)


def split_pools(pools, split, upper):
    """Keep only the notes on one side of a split key.

    With `upper` it's the notes from `split` up, otherwise the ones below it. With no fixed
    split (None or 'deal'), every note stays.
    """
    if split is None or split == 'deal':
        return pools
    if upper:
        return [[note for note in part if note[2] >= split] for part in pools]
    return [[note for note in part if note[2] < split] for part in pools]


def deal(mel, bass):
    """Share out the notes of a part that has both hands in it (split='deal').

    `mel` and `bass` are the top and bottom lines read from the same notes. Each note gets
    checked against whichever voice played closer to it just before:
      - a note sounding alone (it's on top and at the bottom at once) goes to the closer voice
      - a note on top that's closer to the bass gets left out: it's the other hand's inner
        note, during a rest in the melody's hand. Same for a note at the bottom that's
        closer to the melody.

    Gives back (the melody line, the bass line, counts), where counts is
    {'mel': lone notes given to the melody, 'bass': lone notes given to the bass,
     'mel_out': top notes left out, 'bass_out': bottom notes left out}.
    """
    # The lone notes are the ones in both lines, by (start, key)
    lone = {(note[0], note[2]) for note in mel} & {(note[0], note[2]) for note in bass}

    def middle(line):
        own = sorted(note[2] for note in line if (note[0], note[2]) not in lone)
        return own[len(own) // 2] if own else None
    # Each voice starts out as if it last played the middle of its own notes. A voice with
    # none of its own goes an octave from the other (or 72 and 48 if neither has any).
    last = {'mel': middle(mel), 'bass': middle(bass)}
    if last['mel'] is None and last['bass'] is None:
        last = {'mel': 72, 'bass': 48}
    elif last['mel'] is None:
        last['mel'] = last['bass'] + 12
    elif last['bass'] is None:
        last['bass'] = last['mel'] - 12
    # Go through both lines' notes in time order, the melody's first when they start together
    events = sorted([(note[0], 0, note) for note in mel] + [(note[0], 1, note) for note in bass])
    given, keep = {}, {'mel': set(), 'bass': set()}
    counts = {'mel': 0, 'bass': 0, 'mel_out': 0, 'bass_out': 0}
    for start, which, note in events:
        key = note[2]
        near_mel = abs(key - last['mel']) < abs(key - last['bass'])
        if (start, key) in lone:
            # It shows up in both lines, so we hand it out the first time we see it
            if (start, key) not in given:
                given[(start, key)] = 'mel' if near_mel else 'bass'
                counts[given[(start, key)]] += 1
                keep[given[(start, key)]].add((start, key))
            last[given[(start, key)]] = key
            continue
        voice = 'mel' if which == 0 else 'bass'
        # Keep it if it's closer to its own voice (or right in between the two)
        if (voice == 'mel') == near_mel or abs(key - last['mel']) == abs(key - last['bass']):
            keep[voice].add((start, key))
            last[voice] = key
        else:
            counts[voice + '_out'] += 1
    mel_kept = [note for note in mel if (note[0], note[2]) in keep['mel']]
    bass_kept = [note for note in bass if (note[0], note[2]) in keep['bass']]
    return mel_kept, bass_kept, counts


def pick_lines(song, spec):
    """Read both voices' lines, one stretch of bars at a time.

    Gives back a list with an entry for each (first, last) in the spec's bars:
      (t0, t1, the notes the melody was given, the notes the bass was given,
       {'mel': the melody's line, 'bass': the bass's line}, deal()'s counts or {})
    where t0 and t1 are where that stretch starts and ends, in ticks.
    """
    bar = song.bar_ticks()
    rule = spec.get('lines', 'onset')
    split = spec.get('split')
    # No bars given means the whole song. -(-a // b) divides rounding up, so a last bar
    # that's only partly filled still counts.
    bars = spec.get('bars') or [(1, max(1, -(-song.end_tick() // bar)))]
    out = []
    for first, last in bars:
        t0, t1 = (first - 1) * bar, last * bar
        upper = notes_in(split_pools(spec['melody_from'], split, True), t0, t1)
        lower = notes_in(split_pools(spec['bass_from'], split, False), t0, t1)
        if spec.get('bass_from_inner'):
            # The melody parts' notes that didn't make the top line go to the bass too. The
            # top line cuts some notes short, so we also match on the start and the key.
            melody = set(top_line(upper))
            lower += [note for note in upper if note not in melody and not any(
                top[0] == note[0] and top[2] == note[2] for top in melody)]
        mel, bass, dealt = line_of(upper, 'mel', rule), line_of(lower, 'bass', rule), {}
        if split == 'deal':
            mel, bass, dealt = deal(mel, bass)
        out.append((t0, t1, upper, lower, {'mel': mel, 'bass': bass}, dealt))
    return out


def arrange(song, spec):
    """Turn a song into the two voices' events.

    `song` is an smf.Song, and `spec` holds the settings listed above. Gives back
    {'mel': events, 'bass': events}, with the events described at the top of the file.
    """
    bar = song.bar_ticks()
    fpq = spec['fpq']
    picked = pick_lines(song, spec)

    def frame(tick):
        """The frame a tick lands on, rounded to the nearest one."""
        return int(math.floor(tick * fpq / song.tpq + 0.5))

    beat = song.tpq * 4 // ((song.timesigs[0][2]) if song.timesigs else 4)     # ticks in a beat

    def within(start, first, last):
        """Is a note starting at this tick between first and last? Those can be bars, or
        (bar, beat) pairs."""
        here = (start // bar + 1, start % bar // beat + 1)
        begin = first if isinstance(first, tuple) else (first, 1)
        until = last if isinstance(last, tuple) else (last, 10 ** 6)
        return begin <= here <= until

    # With velocity on, look up how hard each note was played. If two parts have a note at
    # the same tick and key, the louder one counts.
    per_halving = spec.get('velocity') or 0
    velocity_of = {}                                        # (start, key): its velocity
    if per_halving:
        for notes in spec['melody_from'] + spec['bass_from']:
            for start, duration, key, velocity, channel in notes:
                velocity_of[(start, key)] = max(velocity, velocity_of.get((start, key), 0))
    voices = {}
    for voice in ('mel', 'bass'):
        # Join the voice's line up across all the stretches of bars, as one run of ticks,
        # and move any notes the spec shifts. Each note here is
        # (start, end, key, the bar it came from, velocity).
        line, offset = [], 0
        for t0, t1, _, _, lines, _ in picked:
            for start, end, key in lines[voice]:
                source_bar = start // bar + 1
                velocity = velocity_of.get((start, key), 0)
                for first, last, semitones, *keys in spec.get(voice + '_shift', []):
                    low, high = keys if keys else (0, 127)
                    if within(start, first, last) and low <= key <= high:
                        key += semitones
                line.append((start - t0 + offset, end - t0 + offset, key, source_bar, velocity))
            offset += t1 - t0

        # Fill the small gaps by stretching the note before up to the next one
        fill = spec.get(voice + '_fill', 0) * song.tpq // 4         # 16ths into ticks
        for i in range(len(line) - 1):
            start, end, key, source_bar, velocity = line[i]
            if 0 < line[i + 1][0] - end <= fill:
                line[i] = (start, line[i + 1][0], key, source_bar, velocity)
        total = frame(offset)
        shortest = spec.get(voice + '_min', 1)
        soft = (velocity_att([note[4] for note in line if note[4]], per_halving)
                if per_halving else {})

        # Now turn the line into events, in frames
        events, now = [], 0
        dynamics = dict(spec.get(voice + '_att', {}))
        env_changes = dict(spec.get(voice + '_env_at', {}))
        events.append(('env', spec['env'][voice]))
        base = dynamics.pop(0, 0)               # a bar 0 entry, if there is one, is where we start
        events.append(('att', base))
        att = base                                          # the attenuation playing right now
        for start, end, key, source_bar, velocity in line:
            start_frame, end_frame = frame(start), frame(end)
            if end_frame <= start_frame:
                continue                                    # too short to get a frame
            # Any dynamics or envelope changes that kick in by this note's bar
            for from_bar in sorted(dynamics):
                if from_bar <= source_bar:
                    base = att = dynamics.pop(from_bar)
                    events.append(('att', base))
            for from_bar in sorted(env_changes):
                if from_bar <= source_bar:
                    events.append(('env', env_changes.pop(from_bar)))
            # A note that's too short gets added onto the note right before it
            if (end_frame - start_frame < shortest and start_frame == now
                    and events[-1][0] == 'note'):
                before = events[-1]
                events[-1] = before[:2] + (before[2] + end_frame - start_frame,) + before[3:]
                now = end_frame
                continue
            if start_frame > now:
                events.append(('rest', start_frame - now))
            # Turn the note down for its velocity, if that changes the level enough to matter
            if soft and abs(base + soft.get(velocity, 0) - att) >= VEL_STEP:
                att = base + soft.get(velocity, 0)
                if events[-1][0] == 'att':
                    events[-1] = ('att', att)
                else:
                    events.append(('att', att))
            events.append(('note', key, end_frame - start_frame, False))
            now = end_frame
        if total > now:
            events.append(('rest', total - now))
        # Anything to tack on after the last bar: (key, 16ths) for a note, (None, 16ths) for
        # a rest, or ('att', attenuation)
        for key, amount in spec.get('append', {}).get(voice, []):
            frames = amount * fpq // 4
            if key == 'att':
                events.append(('att', amount))
            else:
                events.append(('rest', frames) if key is None else ('note', key, frames, False))
        voices[voice] = events

    # The ending: each voice's last note soaks up any rests after it and is held `tail`
    # frames longer, in the final envelope if there is one
    tail = spec.get('tail', 0)
    for voice, events in voices.items():
        note_spots = [i for i, event in enumerate(events) if event[0] == 'note']
        if not note_spots:
            raise ValueError('the %s has no notes in these bars'
                             % ('melody' if voice == 'mel' else 'bass'))
        last = max(note_spots)
        trailing = sum(event[1] for event in events[last + 1:] if event[0] == 'rest')
        _, key, frames, slurred = events[last]
        key = spec.get('last_key', {}).get(voice, key)
        events[last:] = [('note', key, frames + trailing + tail, slurred)]
        if spec.get('final_env', {}).get(voice):
            events.insert(last, ('env', spec['final_env'][voice]))
    return voices


def length(events):
    """How many frames a voice lasts: its notes and rests added up."""
    return sum(event[2] if event[0] == 'note' else event[1]
               for event in events if event[0] in ('note', 'rest'))


def keep_apart(voices, heard, gap=2):
    """Keep the bass under the melody.

    The fit moves each voice's octave on its own, which can squeeze the two together. So
    when a bass note would start on the same note as the melody note sounding then, above
    it, or `gap` semitones or less under it, we drop that bass note an octave. That way the
    two voices never meet or cross.

    `heard(voice, key)` says what a key really plays as, after the fit's key, octave and
    fold. Gives back (the voices, the moves), each move being
    (frame, key, moved key, the key as it was heard before).
    """
    # Where each melody note sounds: (start frame, end frame, key)
    melody, now = [], 0
    for event in voices['mel']:
        if event[0] == 'note':
            melody.append((now, now + event[2], event[1]))
        if event[0] in ('note', 'rest'):
            now += event[2] if event[0] == 'note' else event[1]
    bass, moves, now, i = [], [], 0, 0
    for event in voices['bass']:
        if event[0] == 'note':
            # Skip ahead to the melody note sounding as this one starts (if there is one)
            while i < len(melody) and melody[i][1] <= now:
                i += 1
            if (i < len(melody) and melody[i][0] <= now
                    and heard('bass', event[1]) >= heard('mel', melody[i][2]) - gap):
                moves.append((now, event[1], event[1] - 12, heard('bass', event[1])))
                event = (event[0], event[1] - 12) + tuple(event[2:])
            now += event[2]
        elif event[0] == 'rest':
            now += event[1]
        bass.append(event)
    return dict(voices, bass=bass), moves


# ------------------------------------------------------------- picking settings for you

def suggest_fpq(song, pools, bars=None):
    """Pick a tempo in frames per quarter note, as close to the MIDI file's own as we can.

    The catch is that the notes have to land on whole frames, or the rhythm comes out
    uneven. So we find the simplest grid nearly all the notes sit on (a grid counts if 98%
    of the notes start on it), and round the tempo to one where each step of that grid is a
    whole number of frames.

    Gives back (frames a quarter, grid steps a quarter, how many notes are off that grid).
    """
    starts = [note[0] for part in pools for note in part]
    if bars:
        bar = song.bar_ticks()
        starts = [start for start in starts
                  if any((first - 1) * bar <= start < last * bar for first, last in bars)]
    own_fpq = 60.0 * song.first_tempo() / 1e6               # frames a quarter at the file's tempo
    steps, off_grid = 4, None
    # Try the grids coarsest first, and stop at the first one that fits
    for per_quarter in (1, 2, 4, 8, 3, 6, 12, 16, 24, 32, 48):
        if song.tpq % per_quarter:
            continue                                        # its step isn't a whole number of ticks
        step = song.tpq // per_quarter
        missed = sum(1 for start in starts if start % step)
        if missed <= 0.02 * len(starts):
            steps, off_grid = per_quarter, missed
            break
    if off_grid is None:
        # No grid fits, so it's probably a live performance. Count the notes off the 16ths.
        off_grid = (sum(1 for start in starts if start % (song.tpq // 4)) if song.tpq % 4 == 0
                    else len(starts))
    # The tempo has to be a multiple of this, so a grid step and a 16th both come out whole frames
    unit = steps * 4 // math.gcd(steps, 4)
    fpq = max(unit, int(round(own_fpq / unit)) * unit)
    return fpq, steps, off_grid
