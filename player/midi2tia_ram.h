; midi2tia_ram.h: the midi2tia player's RAM, for DASM.
; Copyright (c) 2026 Newbroo Games LLC. MIT license: LICENSE, in this folder.
; SPDX-License-Identifier: MIT
;
; Include this inside your game's RAM segment, after the songs' NAME.h (that's what sets
; M2T_DRUMS). It has to be in zero page, because the player reads through pointers kept here.
; It takes 25 bytes, or 30 when any of the songs has drums.
;
; M2T_Playing is there for the game to read: it's 0 before the first M2T_Init, and goes back
; to 0 when a song that doesn't loop has ended. M2T_Chan, M2T_Tmp, M2T_Vol and M2T_Ptr are
; scratch space the player only uses inside M2T_Init and M2T_Play, so your game is welcome to
; share those 5 bytes with its own temporaries.

M2T_Song    ds 1                ; the song playing (the A you gave M2T_Init)
M2T_Playing ds 1                ; not 0 while a song plays
M2T_Chan    ds 1                ; (scratch) the channel being played
M2T_Tmp     ds 1                ; (scratch) a byte kept for a moment
M2T_Vol     ds 1                ; (scratch) the volume being worked out
M2T_Ptr     ds 2                ; (scratch) points at an envelope or a drum sound's rows
M2T_V0      ds 9                ; voice 0, the bass, on channel 0 (midi2tia.asm has the layout)
M2T_V1      ds 9                ; voice 1, the melody, on channel 1
    IF M2T_DRUMS
M2T_DPtr    ds 2                ; where the drum stream's next byte is (high byte 0: no drums)
M2T_DWait   ds 1                ; frames to go before the next drum byte is read
M2T_DSound  ds 1                ; the kit sound playing (1-7, or 0 for none)
M2T_DRow    ds 1                ; which of its rows plays next
    ENDIF
