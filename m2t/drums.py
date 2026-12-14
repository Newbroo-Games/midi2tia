# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""Drums: playing a MIDI file's drum part on the TIA.

The TIA only has two channels, and the melody and bass already have one each. So the drums
borrow the bass's channel (channel 0) for a moment at a time.

Each drum sound is a few frames of (AUDC, AUDV, AUDF) rows, one row a frame. When a drum
hits, its rows play on channel 0 in place of the bass. The bass note keeps going underneath
where you can't hear it (its envelope keeps moving along as if you could), and you hear it
again once the drum sound is over. A new hit cuts off the sound before it. If two hits land
on the same frame, the one that comes first in PRIORITY plays and the other one is lost.

General MIDI gives each drum its own key on channel 10, and GM_SOUND maps those keys onto
our sounds. A key that isn't in the map, or one the kit has no sound for, is dropped (the
report counts them up by key so you can see what went missing).

The sounds come from the kits in earlier 2600 games, and they were tuned by ear: a kick on
AUDC 6 that falls in pitch, a snare and hats made of noise (AUDC 8), and toms on AUDC 6.
"""
import math

KICK = [(6, 14, 8), (6, 12, 12), (6, 10, 16), (6, 7, 22)]             # AUDC 6 falling, 4 frames
SNARE = [(8, 12, 3), (8, 9, 5), (8, 6, 7), (8, 3, 9)]                 # bright noise, 4 frames
HAT = [(8, 4, 0), (8, 2, 0)]                                           # 2 frames of fine noise
OPEN_HAT = [(8, 5, 0), (8, 3, 0), (8, 2, 0), (8, 1, 0)]                # fine noise, fading
CRASH = [(8, 11, 0), (8, 10, 1), (8, 9, 1), (8, 8, 2), (8, 7, 2), (8, 6, 3),
         (8, 5, 3), (8, 4, 3), (8, 3, 4), (8, 2, 4), (8, 1, 4)]         # 11 frames, fading
TOM_HI = [(6, 13, 9), (6, 10, 11), (6, 7, 13)]
TOM_LO = [(6, 13, 13), (6, 10, 15), (6, 7, 17)]
SHORT_KICK = [(6, 14, 8), (6, 11, 14), (6, 8, 20)]                     # 3 frames
SHORT_SNARE = [(8, 13, 3), (8, 9, 5), (8, 5, 7)]                       # 3 frames
SHORT_HAT = [(8, 4, 0)]                                                # 1 frame
SHORT_OPEN_HAT = [(8, 5, 0), (8, 2, 0)]                                # 2 frames
SHORT_CRASH = [(8, 11, 0), (8, 9, 1), (8, 7, 2), (8, 5, 3), (8, 3, 4), (8, 1, 4)]

# General MIDI's drum keys (channel 10) -> the kit's sounds
GM_SOUND = {35: 'kick', 36: 'kick',
            37: 'snare', 38: 'snare', 39: 'snare', 40: 'snare',
            42: 'hat', 44: 'hat', 51: 'hat', 53: 'hat', 59: 'hat', 54: 'hat', 69: 'hat', 70: 'hat',
            46: 'open hat',
            49: 'crash', 52: 'crash', 55: 'crash', 57: 'crash',
            41: 'low tom', 43: 'low tom', 45: 'low tom',
            47: 'high tom', 48: 'high tom', 50: 'high tom'}
# When two hits land on the same frame, the one earlier in this list wins (and the report
# lists the sounds in this order too)
PRIORITY = ['kick', 'snare', 'crash', 'low tom', 'high tom', 'open hat', 'hat']
# What General MIDI calls each drum key, for the report
GM_NAMES = {35: 'kick 2', 36: 'kick', 37: 'side stick', 38: 'snare', 39: 'clap', 40: 'electric snare',
            41: 'low floor tom', 42: 'closed hat', 43: 'high floor tom', 44: 'pedal hat',
            45: 'low tom', 46: 'open hat', 47: 'low mid tom', 48: 'high mid tom', 49: 'crash',
            50: 'high tom', 51: 'ride', 52: 'china', 53: 'ride bell', 54: 'tambourine',
            55: 'splash', 56: 'cowbell', 57: 'crash 2', 58: 'vibraslap', 59: 'ride 2',
            60: 'high bongo', 61: 'low bongo', 62: 'mute conga', 63: 'open conga', 64: 'low conga',
            65: 'high timbale', 66: 'low timbale', 67: 'high agogo', 68: 'low agogo', 69: 'cabasa',
            70: 'maracas', 71: 'short whistle', 72: 'long whistle', 73: 'short guiro',
            74: 'long guiro', 75: 'claves', 76: 'high wood block', 77: 'low wood block',
            78: 'mute cuica', 79: 'open cuica', 80: 'mute triangle', 81: 'open triangle'}


def key_name(key):
    """What General MIDI calls a drum key, like 'snare' for 38."""
    return GM_NAMES.get(key, 'key %d (not General MIDI)' % key)


# The kits you can pick with --kit: each one maps a sound's name to its rows
KITS = {
    'full': {'kick': KICK, 'snare': SNARE, 'hat': HAT, 'open hat': OPEN_HAT, 'crash': CRASH,
             'low tom': TOM_LO, 'high tom': TOM_HI},
    'nohats': {'kick': KICK, 'snare': SNARE, 'crash': CRASH, 'low tom': TOM_LO, 'high tom': TOM_HI},
    'short': {'kick': SHORT_KICK, 'snare': SHORT_SNARE, 'hat': SHORT_HAT, 'open hat': SHORT_OPEN_HAT,
              'crash': SHORT_CRASH, 'low tom': TOM_LO, 'high tom': TOM_HI},
}
DEFAULT_KIT = 'short'                                  # the long sounds came out like static by ear
KIT_NOTES = {'full': 'every drum: kick, snare, closed and open hats, crash, toms',
             'nohats': 'kick, snare, crash and toms; the hats and rides left out, so the bass breathes',
             'short': 'every drum, each cut short (kick and snare 3 frames, hat 1), so the bass '
                      'is covered less'}


def hits(song, pools, spec, kit):
    """Work out when each drum hits, in frames, on the same timeline as arrange()'s voices.

    song    the smf.Song
    pools   the drum parts' notes, one list for each part
    spec    the arrangement's settings: we use 'fpq' (frames a quarter note) and 'bars'
            (the bar ranges to play; with none, the whole song)
    kit     one of the KITS

    Gives back two things. First the hits, as a sorted list of (frame, sound). Then a dict
    of counts for the report:
      'given'       how many drum notes there were
      'played'      how many hits made it in
      'dropped'     {key: how many} for the keys with no sound in the kit
      'same_frame'  how many lost out to another hit on the same frame
      'by_sound'    {sound: how many times it plays}
    """
    bar = song.bar_ticks()
    fpq = spec['fpq']
    bars = spec.get('bars') or [(1, max(1, -(-song.end_tick() // bar)))]

    # Gather every hit into its frame. The bar ranges play one after another, so `offset`
    # is how many ticks of the earlier ranges come before this one.
    found, dropped, given, offset = {}, {}, 0, 0
    for first_bar, last_bar in bars:
        start, end = (first_bar - 1) * bar, last_bar * bar
        for pool in pools:
            for note in pool:
                if not start <= note[0] < end:
                    continue
                given += 1
                sound = GM_SOUND.get(note[2])
                if sound not in kit:
                    dropped[note[2]] = dropped.get(note[2], 0) + 1
                    continue
                frame = int(math.floor((note[0] - start + offset) * fpq / song.tpq + 0.5))
                found.setdefault(frame, []).append(sound)
        offset += end - start

    # Where more than one sound lands on a frame, only the one first in PRIORITY plays
    out, same, by_sound = [], 0, {}
    for frame in sorted(found):
        sounds = sorted(found[frame], key=PRIORITY.index)
        same += len(set(sounds)) - 1                        # the same sound twice isn't a loss
        out.append((frame, sounds[0]))
        by_sound[sounds[0]] = by_sound.get(sounds[0], 0) + 1
    return out, {'given': given, 'played': len(out), 'dropped': dropped, 'same_frame': same,
                 'by_sound': by_sound}
