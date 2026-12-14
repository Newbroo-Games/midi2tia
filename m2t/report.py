# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""What midi2tia tells you about a song.

There are two reports here. The --list table looks at a MIDI file and gives one line for
each part in it (its instrument, its range, how many chords, which bars), so you can see
which parts to pick. We also take a guess at which parts are the melody and the bass.

The tuning report comes after a song is built. It tells you how the song was moved to fit
the TIA (the key, the detune, the octaves), what happened to the notes, how many bytes it
takes, and then where every pitch landed and how far off it is.

The docs quote these lines word for word, so change the wording with care.
"""
import math

from . import smf, fit as fitmod, player, drums as drummod
from .arrange import pick_lines

VOICE_NAME = {'mel': 'melody', 'bass': 'bass'}


def clock(seconds):
    """A time as minutes and seconds, like 1:05.3."""
    return '%d:%04.1f' % (seconds // 60, seconds % 60)


def part_summary(song, part):
    """A few facts about one part, for the --list table.

    Gives back a dict: 'notes' how many, 'lo' and 'hi' its lowest and highest key,
    'chords' how many times 2 or more notes start together, 'bar0' and 'bar1' the first
    and last bars it plays in, and 'mean' its average key (the long notes count more).
    """
    notes = part['notes']
    bar = song.bar_ticks()
    starts = {}         # how many notes start on each tick
    for note in notes:
        starts[note[0]] = starts.get(note[0], 0) + 1
    mean = sum(note[2] * note[1] for note in notes) / max(1, sum(note[1] for note in notes))
    return {'notes': len(notes),
            'lo': min(note[2] for note in notes), 'hi': max(note[2] for note in notes),
            'chords': sum(1 for count in starts.values() if count > 1),
            'bar0': notes[0][0] // bar + 1,
            'bar1': max(note[0] + note[1] - 1 for note in notes) // bar + 1,
            'mean': mean}


def listing(song, path):
    """The --list text, as a list of lines: one about the file, then one for each part."""
    lines = []
    bar = song.bar_ticks()
    top, bottom = (song.timesigs[0][1], song.timesigs[0][2]) if song.timesigs else (4, 4)
    bpm = 60e6 / song.first_tempo()
    end = song.end_tick()
    # The bar count is rounded up, so a last bar that's only partly there still counts
    lines.append('%s: format %d, %d ticks a quarter, %d/%d, %.0f bpm, %d bars, %s' % (
        path, song.format, song.tpq, top, bottom, bpm, -(-end // bar), clock(song.seconds(end))))
    # Then anything in the file that midi2tia can't follow, so you know about it
    if len({tempo for _, tempo in song.tempos}) > 1:
        lines.append('  %d tempo changes (midi2tia plays one tempo: --fpq)'
                     % (len(song.tempos) - 1))
    if len(song.timesigs) > 1:
        lines.append('  %d time signature changes (bars are counted in the first one)'
                     % (len(song.timesigs) - 1))
    for warning in song.warnings:
        lines.append('  warning: ' + warning)
    lines.append('')
    lines.append('part  track  ch  instrument            name                    notes  range      chords  bars')
    for part in song.parts:
        summary = part_summary(song, part)
        lines.append('%4d  %5d  %2d  %-20s  %-22s  %5d  %-4s-%-4s  %6d  %d-%d' % (
            part['n'], part['track'], part['chan'] + 1, smf.instrument(part)[:20],
            (part['name'] or '-')[:22],
            summary['notes'], smf.name(summary['lo']), smf.name(summary['hi']), summary['chords'],
            summary['bar0'], summary['bar1']))
    return lines


def guess_parts(song):
    """Guess which parts are the melody and the bass, and give back their numbers.

    We only look at parts with 8 notes or more, leave out the drums, and skip anything with
    under a tenth as many notes as the busiest part. Then it's the track names first
    ("melody", "lead", "vocal" and so on, or "bass"), then a bass instrument, and whatever's
    still missing goes by pitch: the highest part is the melody, the lowest the bass.
    """
    parts = [part for part in song.parts
             if part['chan'] != smf.DRUM_CHANNEL and len(part['notes']) >= 8]
    if not parts:
        return None, None
    most = max(len(part['notes']) for part in parts)
    parts = [part for part in parts if len(part['notes']) >= most * 0.1] or parts

    def named(words):
        """The first part whose track name has one of these words in it."""
        for part in parts:
            if any(word in (part['name'] or '').lower() for word in words):
                return part
    # Look at the track names first. For the bass, a bass instrument will do too (General
    # MIDI's basses are programs 32 to 39)
    melody = named(('melody', 'lead', 'vocal', 'voice', 'solo', 'sing'))
    bass = named(('bass',)) or next((part for part in parts if part['program'] is not None
                                     and 32 <= part['program'] <= 39), None)
    # Whatever's still missing goes by average pitch: the highest is the melody, the lowest
    # the bass
    mean = {part['n']: part_summary(song, part)['mean'] for part in parts}
    if melody is None:
        melody = max((part for part in parts if part is not bass),
                     key=lambda part: mean[part['n']], default=bass)
    if bass is None:
        rest = [part for part in parts if part is not melody]
        bass = min(rest, key=lambda part: mean[part['n']]) if rest else melody
    return melody['n'], bass['n']


def drum_parts(song):
    """The numbers of the parts on the drum channel that have 8 notes or more."""
    return [part['n'] for part in song.parts
            if part['chan'] == smf.DRUM_CHANNEL and len(part['notes']) >= 8]


def drum_lines(data, built):
    """The tuning report's lines about the drums, for a song built with them.

    `data` is the whole set player.build() made, and `built` is this song's entry in it.
    """
    info = built['song'].get('drum_info', {})
    counts = info.get('stats', {})
    hits = built['drum_hits']
    rows = {i + 1: row for i, row in enumerate(data['kit_rows'])}
    sound_ids = {sound: i + 1 for i, sound in enumerate(data['kit_names'])}
    # Add up how many frames the drums take channel 0 away from the bass: each hit lasts
    # as long as its sound, unless the next hit (or the end of the song) cuts it short
    covered = 0
    for i, (frame, sound) in enumerate(hits):
        next_frame = hits[i + 1][0] if i + 1 < len(hits) else built['frames']
        covered += min(len(rows[sound_ids[sound]]), next_frame - frame, built['frames'] - frame)
    lines = ['drums: %s, kit %s (%s)' % (info.get('parts', '?'), info.get('kit', '?'),
                                        drummod.KIT_NOTES.get(info.get('kit'), ''))]
    lines.append('  %d hits given, %d played (%s)' % (
        counts.get('given', 0), len(hits), ', '.join('%s %d' % (sound, counts['by_sound'][sound])
                                                     for sound in drummod.PRIORITY
                                                     if counts.get('by_sound', {}).get(sound))))
    if counts.get('dropped'):
        lines.append('  dropped, no sound in the kit: %s' % ', '.join(
            '%s %d' % (drummod.key_name(key), count)
            for key, count in sorted(counts['dropped'].items())))
    if counts.get('same_frame'):
        lines.append('  lost to a stronger hit on the same frame: %d' % counts['same_frame'])
    lines.append('  the drums hold channel 0 (the bass\'s) on %d of the %d frames (%.0f%%)' % (
        covered, built['frames'], 100.0 * covered / built['frames']))
    return lines


def voice_stats(song, spec):
    """Count up what happened to the notes when they were shared out to the two voices.

    Gives back a dict:
      'mel', 'bass'  how many notes each voice plays
      'given'        how many notes there were to pick from
      'chords'       how many times 2 or more of those start together
      'dealt'        deal()'s counts, added up over every bar range
    """
    out = {'mel': 0, 'bass': 0, 'given': 0, 'chords': 0,
           'dealt': {'mel': 0, 'bass': 0, 'mel_out': 0, 'bass_out': 0}}
    for start, end, upper, lower, lines, dealt in pick_lines(song, spec):
        given = set(upper) | set(lower)
        out['given'] += len(given)
        out['mel'] += len(lines['mel'])
        out['bass'] += len(lines['bass'])
        starts = {}
        for note in given:
            starts[note[0]] = starts.get(note[0], 0) + 1
        out['chords'] += sum(1 for count in starts.values() if count > 1)
        for what, count in dealt.items():
            out['dealt'][what] += count
    return out


def tuning(data, song, spec, header, i=0):
    """The tuning report's lines for song number i in the data.

    `header` is the lines to start with (midi2tia.py writes those), `song` is the Song read
    from the MIDI file, and `spec` is the settings it was arranged with.
    """
    built = data['songs'][i]
    # What the fit picked: 't' the semitones moved, 'd' the detune, 'oct' each voice's
    # octave, 'map' where each note landed, 'fold' the bass notes dropped an octave
    fitted = built['fit']
    lines = list(header)
    lines.append('length %s (%d frames)' % (clock(built['frames'] / 60.0), built['frames']))
    lines.append('key: transposed %+d semitones, detuned %+d cents; melody octave %+d, bass octave %+d'
                 % (fitted['t'], fitted['d'], fitted['oct']['mel'], fitted['oct']['bass']))

    # If it only fit in the wider ranges, list the notes that play outside the usual ones
    if fitted.get('wide'):
        outside = []
        for voice in ('mel', 'bass'):
            low, high = fitmod.VOICE_HZ[voice]
            heard, _ = fitmod.usage(built['voices'][voice])
            strays = [note for note in heard if not low <= fitmod.hz_of(
                note + fitted['t'] + fitted['oct'][voice]) * 2 ** (fitted['d'] / 1200) <= high]
            if strays:
                outside.append('%s %s' % (VOICE_NAME[voice], ' '.join(
                    smf.name(note + fitted['t'] + fitted['oct'][voice])
                    for note in sorted(strays))))
        lines.append('  range: no key keeps both voices in their usual range (melody %d-%d Hz, bass %d-%d Hz),'
                     % (fitmod.VOICE_HZ['mel'] + fitmod.VOICE_HZ['bass']))
        lines.append('  so these play outside it: %s' % '; '.join(outside))

    # The notes the fit dropped an octave, and the ones moved down to stay under the melody
    fold = fitted.get('fold', {})
    for voice in ('mel', 'bass'):
        if fold.get(voice):
            lines.append('%s notes dropped an octave to land nearer a TIA pitch: %s' % (
                VOICE_NAME[voice], ' '.join(
                    '%s (to %s)' % (
                        smf.name(note + fitted['t'] + fitted['oct'][voice]),
                        smf.name(note + fitted['t'] + fitted['oct'][voice] + fold[voice][note]))
                    for note in sorted(fold[voice]))))
    if built.get('apart'):
        lines.append('bass notes moved an octave down to stay under the melody: %d (at %s)' % (
            len(built['apart']), ', '.join('%s %s' % (clock(frame / 60.0), smf.name(was_heard))
                                           for frame, _, _, was_heard in built['apart'])))

    # With velocity on, count the volume changes it took, and how many notes play at each
    # level. A voice's first ('att', level) only sets where it starts, so it isn't counted
    # as a change.
    if spec.get('velocity'):
        per_voice = []
        for voice in ('mel', 'bass'):
            events = built['voices'][voice]
            changes = [event[1] for event in events if event[0] == 'att']
            levels = {}
            level = 0
            for event in events:
                if event[0] == 'att':
                    level = event[1]
                elif event[0] == 'note':
                    levels[level] = levels.get(level, 0) + 1
            per_voice.append('%s %d (%d bytes), notes by levels down: %s' % (
                VOICE_NAME[voice], len(changes) - 1, 2 * (len(changes) - 1),
                ' '.join('%d:%d' % (level, levels[level]) for level in sorted(levels))))
        lines.append('volume changes for velocity: ' + '; '.join(per_voice))

    # Where the notes went: how many each voice got, and how many were left out
    counts = voice_stats(song, spec)
    left_out = counts['given'] - counts['mel'] - counts['bass']
    lines.append('notes: %d given, melody %d, bass %d, %d left out (inner notes of the %d chords, and '
                 'notes under a held one)%s' % (
                     counts['given'], counts['mel'], counts['bass'], max(0, left_out),
                     counts['chords'],
                     '' if spec.get('split') != 'deal' else
                     '\n  dealt: of the notes sounding alone, %d to the melody and %d to the bass; '
                     'left out as the other hand\'s, %d on top and %d at the bottom' % (
                         counts['dealt']['mel'], counts['dealt']['bass'],
                         counts['dealt']['mel_out'], counts['dealt']['bass_out'])))

    # How well each voice is tuned: the average error (long notes count more), the AUDCs
    # it used, and its 3 worst notes
    for voice in ('mel', 'bass'):
        heard, _ = fitmod.usage(built['voices'][voice])
        landed = fitted['map'][voice]       # {note: (AUDC pick, AUDF, Hz, cents off)}
        average_error = math.sqrt(sum(landed[note][3] ** 2 * heard[note] for note in heard)
                                  / sum(heard.values()))
        worst = sorted(((abs(landed[note][3]), note) for note in heard), reverse=True)[:3]
        audcs_used = sorted({fitmod.VOICE_GRID[voice][landed[note][0]] for note in heard})
        lines.append('%-6s %d pitches, AUDC %s, error %.1f cents on average (100 = a semitone), worst %s' % (
            VOICE_NAME[voice], len(heard), ' '.join(map(str, audcs_used)), average_error,
            ' '.join('%s %+.0f' % (smf.name(note + fitted['t'] + fitted['oct'][voice]
                                            + fold.get(voice, {}).get(note, 0)), landed[note][3])
                     for _, note in worst)))
    if built.get('drum_hits') is not None:
        lines += drum_lines(data, built)
    lines.append('data: %d bytes in the player\'s format (bass %d, melody %d%s)%s' % (
        player.size(built), len(built['bytes'][0]), len(built['bytes'][1]),
        ', drums %d' % len(built['drum_bytes']) if built.get('drum_bytes') else '',
        '; the kit\'s table %d bytes more' % (3 * sum(len(rows) for rows in data['kit_rows']))
        if built.get('drum_bytes') else ''))

    # Then the details: the kit, and every pitch of each voice. midi2tia.py only prints the
    # lines up to this first blank one; the rest go in the report file.
    lines.append('')
    lines.append('Each pitch: as written, as played (after the key and octave), the TIA\'s registers,')
    lines.append('the pitch it makes, how far off that is in cents (100 = a semitone), and how long it sounds.')
    if built.get('drum_bytes'):
        lines.append('')
        lines.append('the kit (each sound\'s rows over channel 0, one a frame: AUDC, AUDV, AUDF)')
        for sound, rows in zip(data['kit_names'], data['kit_rows']):
            lines.append('  %-9s %2d frames  %s' % (
                sound, len(rows), ' '.join('%d,%d,%d' % row for row in rows)))
    for voice in ('mel', 'bass'):
        heard, _ = fitmod.usage(built['voices'][voice])
        landed = fitted['map'][voice]
        lines.append('')
        lines.append('%s' % VOICE_NAME[voice])
        lines.append('  written  played  AUDC  AUDF       Hz   cents  frames')
        for note in sorted(heard, reverse=True):
            pick, audf, hz, error = landed[note]
            moved = fold.get(voice, {}).get(note, 0)
            lines.append('  %-7s  %-6s  %4d  %4d  %7.1f  %+6.1f  %6d%s%s' % (
                smf.name(note), smf.name(note + fitted['t'] + fitted['oct'][voice] + moved),
                fitmod.VOICE_GRID[voice][pick], audf, hz, error, heard[note],
                '   <- off by a quarter tone or more' if abs(error) >= 25 else '',
                '   <- dropped an octave' if moved else ''))
    return lines
