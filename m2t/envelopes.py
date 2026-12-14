# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""The volume shapes a note can have.

An envelope is a pair, (volumes, release):

  volumes   the volume (0-15) for each frame, counting from when the note starts. Once the
            list runs out, the last volume just holds for as long as the note lasts.
  release   how many frames at the very end of the note are silent. That little gap is what
            makes two notes of the same pitch in a row sound like two notes instead of one
            long one (unless the first is slurred into the second).

The set below is the first version's, and it was checked by ear on 2026-11-11.
"""


def decay(peak, floor, half, frames, attack=()):
    """Build an envelope's volumes for a sound that dies away.

    It starts with the `attack` volumes (if there are any), then falls from `peak` toward
    `floor` for `frames` frames, getting halfway there every `half` frames. Any repeats at
    the end get trimmed off, since the last volume holds anyway.
    """
    volumes = list(attack) + [int(floor + (peak - floor) * 0.5 ** (frame / half) + 0.5)
                              for frame in range(frames)]
    while len(volumes) > 1 and volumes[-1] == volumes[-2]:
        volumes.pop()
    return volumes


# Every envelope by name: (its volumes, how many frames of release). The _m and _b on the
# end say which voice it was made for (melody or bass), but either voice can use any of them.
ENVELOPES = {
    'piano_m': (decay(12, 6, 16, 60), 1),         # a struck piano string (made for Schumann's melody)
    'arp_b':   (decay(9, 4, 8, 30), 1),           # a softer one, for a bass that plays arpeggios
    'sing_m':  (decay(11, 8, 30, 50, attack=(7, 9, 10)), 1),   # a singing line that swells in
    'soft_b':  (decay(8, 5, 20, 40), 1),          # a quiet bass that holds on
    'stacc_m': (decay(12, 1, 5, 24), 1),          # short and choppy (staccato)
    'pizz_b':  (decay(12, 0, 5, 30), 1),          # plucked
    'harp_m':  (decay(12, 4, 12, 40), 1),         # like a harpsichord
    'drum_b':  (decay(13, 2, 7, 30), 1),          # a struck drone
    'march_m': (decay(12, 7, 20, 50), 1),         # firm, and it holds
    'march_b': (decay(11, 3, 9, 30), 1),
    'fade_m':  (decay(12, 0, 30, 150), 0),        # for the last notes, dying away
    'fade_b':  (decay(10, 0, 30, 150), 0),
}
