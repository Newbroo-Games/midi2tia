# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""midi2tia's library: you put a MIDI file in, and get out what the Atari 2600's TIA needs
to play it.

Here's what each piece does:

    smf        reads the MIDI file: its tracks, channels, instruments and notes
    arrange    picks a melody and a bass out of the parts, and times them in TV frames
    drums      the drum kits (made of TIA sounds), and the drum hits taken from the MIDI file
    fit        finds the key, detune and octaves that land the notes nearest the TIA's pitches
    envelopes  the volume shapes a note can have
    player     the data format, and a Python player for it that works frame by frame, the
               same way the 6502 player in the ROM does
    asm        writes the songs out as DASM source for a game
    tia        the TIA's two sound channels, the way Stella 7.0 plays them (rows in, WAV out)
    report     the listing of a MIDI file's parts, and the tuning report

It only uses Python's standard library.
"""

VERSION = '0.1'
