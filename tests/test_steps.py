# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""Envelopes written as volume steps have to sound exactly the same.

player.as_steps can write an envelope out as plain volume steps instead. This makes sure you'd
never hear the difference, frame for frame.

    python tests/test_steps.py

What it checks:
  - Random voices, with notes long and short (some past 255 frames), slurred or not, rests,
    and envelope and attenuation changes anywhere, using every envelope in m2t/envelopes.py.
    Each one has to play the same registers on every frame with any of its envelopes
    written as steps as it does with none.
  - The example songs Skydive, Say What and the Scotsman (in songs/): each one has to sound
    the same with its fades written as steps, and its data has to come out smaller.
"""
import os
import random
import shlex
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import midi2tia                                     # noqa: E402
from m2t import envelopes, player                   # noqa: E402

fails = []


def check(what, ok, detail=''):
    """Print how one check went, and remember it if it failed."""
    print('  %-4s %s%s' % ('ok' if ok else 'FAIL', what, (': %s' % (detail,)) if not ok else ''))
    if not ok:
        fails.append(what)


def random_voice(rng, keys, env_names, frames):
    """Make up a voice's events at random, `frames` long. It always starts by setting an
    envelope."""
    events, now = [('env', rng.choice(env_names))], 0
    while now < frames:
        roll = rng.random()
        if roll < 0.1:
            events.append(('env', rng.choice(env_names)))
        elif roll < 0.2:
            events.append(('att', rng.randrange(0, 9)))
        elif roll < 0.3:
            length = min(frames - now, rng.randrange(1, 40))
            events.append(('rest', length))
            now += length
        else:
            # A note: a coin toss between a short one (under 30 frames) and anything up to
            # 399, and slurred about a quarter of the time
            length = min(frames - now, rng.choice((rng.randrange(1, 30), rng.randrange(1, 400))))
            events.append(('note', rng.choice(keys), length, rng.random() < 0.25))
            now += length
    return events


songs_dir = os.path.join(ROOT, 'songs')
SCOTSMAN = ('"%s" --melody 1 --bass 3 --bars 2-9'
            % os.path.join(songs_dir, 'Unidentified Flying Scotsman.mid'))
if not os.path.exists(os.path.join(songs_dir, 'Unidentified Flying Scotsman.mid')):
    sys.exit('songs/Unidentified Flying Scotsman.mid is needed')

# The Scotsman gives us a song to start from. Its fit has a pitch for every key each voice
# uses, so the random voices pick their notes from those keys.
parser = midi2tia.parser()
scotsman, _ = midi2tia.prepare(parser.parse_args(shlex.split(SCOTSMAN)))
all_envs = dict(envelopes.ENVELOPES)
data = player.build([scotsman], all_envs)
song = data['songs'][0]

print('Random voices')
rng = random.Random(2026)
env_names = list(all_envs)
trials, differ = 300, []
for trial in range(trials):
    frames = rng.randrange(50, 1500)
    song['voices'] = {voice: random_voice(rng, sorted(song['fit']['map'][voice]), env_names, frames)
                      for voice in ('mel', 'bass')}
    # Play it once with no envelopes written as steps, then again with a random handful of them
    data.update(player.encoded(data, all_envs, set())[0])
    want = player.song_rows(data, 0)
    chosen = set(rng.sample(env_names, rng.randrange(1, len(env_names) + 1)))
    data.update(player.encoded(data, all_envs, chosen)[0])
    if player.song_rows(data, 0) != want:
        differ.append((trial, sorted(chosen)))
check('%d random songs sound the same with envelopes written as steps' % trials, not differ,
      differ[:3])

print('The test songs')
for line in ('"Skydive.mid" --melody 1,4 --bass 2 --drums 3',
             '"Say What.mid" --melody 1 --bass 4 --drums 6 --bars 1-8',
             '"Unidentified Flying Scotsman.mid" --melody 1 --bass 3 --bars 2-9'):
    args = parser.parse_args(shlex.split(line))
    args.midi = os.path.join(songs_dir, args.midi)
    entry, _ = midi2tia.prepare(args)
    used = {event[1] for events in entry['voices'].values() for event in events
            if event[0] == 'env'}
    kit = midi2tia.drums.KITS[entry['kit']] if entry['kit'] else None
    envs_used = {name: all_envs[name] for name in all_envs if name in used}
    plain = player.build([entry], envs_used, kit)
    stepped = player.build([entry], envs_used, kit, steps=True)
    # How big the data is: the song's own bytes, plus each envelope's length and 4 more bytes
    plain_size, stepped_size = player.size(plain['songs'][0]), player.size(stepped['songs'][0])
    plain_total = plain_size + sum(length + 4 for length in plain['env_len'])
    stepped_total = stepped_size + sum(length + 4 for length in stepped['env_len'])
    check('%s: the same, %d bytes -> %d (%s as steps)' % (
        entry['name'], plain_total, stepped_total, ', '.join(stepped['steps'])),
        player.song_rows(plain, 0) == player.song_rows(stepped, 0) and stepped_total < plain_total
        and stepped['steps'])

print()
print('PASSED: envelopes written as steps sound the same' if not fails else 'FAILED: %s' % fails)
sys.exit(1 if fails else 0)
