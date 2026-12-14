# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""The drums: how their stream is written, how they play over the bass, and how the hits
come out of a MIDI drum part.

    python tests/test_drums.py

What it checks:
  - The stream: hits on any frames (the first at 0 or later, gaps past 31 frames), read back
    by the Player's own rule, land on exactly those frames, and a $00 ends it.
  - Over the bass: on a hit's frames, channel 0 plays the kit sound's rows, one a frame,
    and a new hit cuts off the sound before it. Every other frame of channel 0, and every
    frame of channel 1, is what the song plays without drums (the bass carries on
    underneath, its envelope still aging).
  - The hits from MIDI: when two sounds land on one frame, the first in PRIORITY wins and
    one is counted as lost. A doubled sound (two kicks) isn't a loss. A key with no sound
    is dropped and counted. The nohats kit drops the hats.
  - Skydive (songs/Skydive.mid, if it's there): 965 hits given, 398 played with the full
    kit. The melody's rows are the same as without drums, the bass's differ only where a
    sound plays, and every register is valid.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from m2t import smf, arrange, drums, envelopes, fit, player    # noqa: E402

fails = []


def check(what, ok, detail=''):
    """Print how one check went, and remember it if it failed."""
    print('  %-4s %s%s' % ('ok' if ok else 'FAIL', what, (': %s' % (detail,)) if not ok else ''))
    if not ok:
        fails.append(what)


def read_back(stream):
    """Read a drum stream the way the Player does, and find the frame each sound starts on.

    Each byte holds a sound's number in its top 3 bits (0 for none), and how many frames to
    wait before the next byte in its low 5. A $00 ends the stream. Gives back the
    [(frame, sound number)] it found, and whether the stream ended on a $00 right at its
    last byte.
    """
    found, pos, wait, frame = [], 0, 0, 0
    while pos < len(stream):
        if wait == 0:
            byte = stream[pos]
            pos += 1
            if byte == 0:
                break
            if byte >> 5:
                found.append((frame, byte >> 5))
            wait = byte & 31
        wait -= 1
        frame += 1
    return found, pos == len(stream) and stream[-1] == 0


print('The stream')
sound_ids = {'kick': 1, 'snare': 2, 'hat': 3}
for hits in ([], [(0, 'kick')], [(5, 'snare'), (6, 'hat')],
             [(0, 'kick'), (40, 'snare'), (200, 'hat')],
             [(31, 'kick'), (62, 'hat'), (63, 'kick'), (1000, 'snare')]):
    stream = player.encode_drums(hits, sound_ids)
    back, ended = read_back(stream)
    check('%d hits at %s: %d bytes, read back the same'
          % (len(hits), [hit[0] for hit in hits], len(stream)),
          back == [(frame, sound_ids[sound]) for frame, sound in hits] and ended, (back, stream))

print('Over the bass')
# A one-note melody and a two-note bass, built with and without four hits on top
mel = [('env', 'piano_m'), ('att', 0), ('note', 72, 120, False)]
bass = [('env', 'arp_b'), ('att', 0), ('note', 48, 60, False), ('note', 50, 60, False)]
voices = {'mel': mel, 'bass': bass}
kit = drums.KITS['full']
plain = player.build([{'name': 'x', 'voices': voices}], envelopes.ENVELOPES)
hits = [(10, 'kick'), (12, 'hat'), (50, 'crash'), (70, 'snare')]
with_drums = player.build([{'name': 'x', 'voices': voices, 'drums': hits}], envelopes.ENVELOPES,
                          kit)
plain0, plain1 = player.song_rows(plain, 0)
drums0, drums1 = player.song_rows(with_drums, 0)
check('channel 1 is the same on all %d frames' % len(drums1), drums1 == plain1)

# What channel 0 should be: the bass, with each sound's rows pasted over it until the next
# hit cuts it off
want = list(plain0)
for i, (frame, sound) in enumerate(hits):
    end = hits[i + 1][0] if i + 1 < len(hits) else len(want)
    for j, row in enumerate(kit[sound][:end - frame]):
        want[frame + j] = row
check('channel 0: the sounds\' rows on their frames (the kick cut by the hat at 12), the bass\'s '
      'everywhere else', drums0 == want,
      [(i, got, wanted) for i, (got, wanted) in enumerate(zip(drums0, want)) if got != wanted][:4])
check('after the hat (frames 12-13) frame 14 is the bass\'s own row, its envelope aged',
      drums0[13] == kit['hat'][1] and drums0[14] == plain0[14] and plain0[14][1] != plain0[0][1])
check('song length unchanged', len(drums0) == len(plain0) == 120)

print('Hits from a MIDI part')


class FakeSong:
    """Just enough of a song for drums.hits: 96 ticks a beat, 4/4, and one bar long."""
    tpq, timesigs = 96, [(0, 4, 4)]

    def bar_ticks(self):
        return 384

    def end_tick(self):
        return 384


song = FakeSong()
# Each note is (start tick, length, key, velocity, channel). Key 28, the last one, is a key
# no sound uses.
notes = [(0, 10, 36, 100, 9), (0, 10, 35, 100, 9), (0, 10, 42, 100, 9),  # two kicks and a hat at 0
         (96, 10, 38, 100, 9), (192, 10, 42, 100, 9), (288, 10, 28, 100, 9)]
found, stats = drums.hits(song, [notes], {'fpq': 24}, drums.KITS['full'])
check('the kick wins frame 0, the snare at 24, the hat at 48',
      found == [(0, 'kick'), (24, 'snare'), (48, 'hat')], found)
check('one lost on a shared frame (the hat), the doubled kick no loss', stats['same_frame'] == 1,
      stats)
check('key 28 dropped and counted', stats['dropped'] == {28: 1} and stats['given'] == 6, stats)
found, stats = drums.hits(song, [notes], {'fpq': 24}, drums.KITS['nohats'])
check('nohats: the hats dropped',
      found == [(0, 'kick'), (24, 'snare')] and stats['dropped'] == {28: 1, 42: 2}, (found, stats))

SKYDIVE = os.path.join(ROOT, 'songs', 'Skydive.mid')
if os.path.exists(SKYDIVE):
    print('Skydive')
    skydive = smf.read(SKYDIVE)
    spec = {'melody_from': [skydive.part(1)['notes'], skydive.part(4)['notes']],
            'bass_from': [skydive.part(2)['notes']],
            'lines': 'sounding', 'fpq': 32, 'env': {'mel': 'piano_m', 'bass': 'arp_b'}, 'tail': 60,
            'final_env': {'mel': 'fade_m', 'bass': 'fade_b'}}
    sky_voices = arrange.arrange(skydive, spec)
    found, stats = drums.hits(skydive, [skydive.part(3)['notes']], spec, kit)
    check('965 hits given, 398 played', (stats['given'], len(found)) == (965, 398), stats)
    plain = player.build([{'name': 'sky', 'voices': sky_voices}], envelopes.ENVELOPES)
    with_drums = player.build([{'name': 'sky', 'voices': sky_voices, 'drums': found}],
                              envelopes.ENVELOPES, kit)
    plain0, plain1 = player.song_rows(plain, 0)
    drums0, drums1 = player.song_rows(with_drums, 0)
    check('the melody\'s rows the same as without drums (%d frames)' % len(drums1),
          plain1 == drums1)

    # Every frame where some sound is playing (until the next hit cuts it off)
    sounding = set()
    for i, (frame, sound) in enumerate(found):
        end = found[i + 1][0] if i + 1 < len(found) else len(drums0)
        sounding |= set(range(frame, min(frame + len(kit[sound]), end)))
    changed = {i for i in range(len(drums0)) if plain0[i] != drums0[i]}
    check('the bass\'s rows differ only where a sound plays (%d of %d frames)'
          % (len(changed), len(sounding)),
          changed <= sounding, sorted(changed - sounding)[:5])

    # Channel 0 can use the bass's AUDCs or any the kit's sounds use; channel 1 the melody's
    audcs = set(fit.VOICE_SEL[0]) | {row[0] for rows in kit.values() for row in rows} | {0}
    check('every register valid',
          all(audc in audcs and 0 <= audv <= 15 and 0 <= audf <= 31 for audc, audv, audf in drums0)
          and all(audc in set(fit.VOICE_SEL[1]) | {0} and 0 <= audv <= 15 and 0 <= audf <= 31
                  for audc, audv, audf in drums1))

print()
if fails:
    print('FAILED: %d' % len(fails))
    sys.exit(1)
print('PASSED: the drums read, play over the bass and come from MIDI as they should')
