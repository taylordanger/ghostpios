; Lights On: a Super Nintendo game for GhostPiOS, and a workout for its emulator.
;
; Somebody's put out every lamp in the village. It's got a street that's four
; screens long, so the scenery's fetched as you go; hills that go by at half the
; speed; words laid over the top; bats; fades; and a battery for your best time.
; Original, art and all. build.py makes the cartridge out of this and art.py.

.p816
.smart -
.include "numbers.inc"

; ---- the first page of memory. (tests/test_super.py reads these)
ready  = $10                   ; the page is made up, and the chip can have it
bright = $12
pad    = $14
fresh  = $16                   ; pressed since last time
count  = $18
camx   = $1a                   ; where the screen is in the village
camy   = $1c
col    = $1e                   ; the column of squares at its left edge
newcol = $20                   ; one to put on the chip's sheet, or -1
queued = $22
hx     = $24                   ; Ghostie, in sixteenths of a dot
hy     = $26
vx     = $28
vy     = $2a
stood  = $2c                   ; pictures for which he still counts as standing on something
puff   = $2e                   ; and for which he can keep going up
facing = $30
ouch   = $32
lit    = $34
minute = $36
second = $38
part   = $3a                   ; of a second, in sixtieths
spark  = $3c
sparkx = $3e
sparky = $40
where  = $42                   ; 0 the title, 1 playing, 2 done
panned = $44
bestm  = $46
bests  = $48
t0 = $50
t1 = $52
t2 = $54
t3 = $56
t4 = $58
t5 = $5a
t6 = $5c
t7 = $5e
midx = $60                     ; the middle of him, in dots
midy = $62
; ---- ordinary memory
oam    = $0200
column = $0500
on     = $0540                 ; which lamps are
batx   = $0560
batv   = $0568
queue  = $0600                 ; what to tell the chip: where, what, where, what
town   = $7e2000               ; the village as it is now, 128 squares by 32
; ---- where things go in the chip's own
MAP1 = $0000
MAP2 = $0800
MAP3 = $1000
CHR3 = $1400
CHR1 = $2000
CHR2 = $4000
CHRS = $6000
LETTER = $2080 - 32            ; add a letter to it, for bare writing in front of everything
BOXED  = $20c0 - 32            ; or on a dark ground
EDGES  = $2100
LOGO   = $2108
; ---- the pad
B_ = $8000
START_ = $1000
DOWN_ = $0400
LEFT_ = $0200
RIGHT_ = $0100
A_ = $0080

.macro a8
  sep #$20
  .a8
.endmacro
.macro a16
  rep #$20
  .a16
.endmacro
.macro lsr4
  lsr
  lsr
  lsr
  lsr
.endmacro
.macro asl4
  asl
  asl
  asl
  asl
.endmacro
.macro to_vram dest, src, size
  ldx #dest
  stx $2116
  ldx #$1801
  stx $4300
  ldx #.loword(src)
  stx $4302
  lda #.bankbyte(src)
  sta $4304
  ldx #size
  stx $4305
  lda #1
  sta $420b
.endmacro
.macro to_cgram at, src, size
  lda #at
  sta $2121
  ldx #$2200
  stx $4300
  ldx #.loword(src)
  stx $4302
  lda #.bankbyte(src)
  sta $4304
  ldx #size
  stx $4305
  lda #1
  sta $420b
.endmacro

.segment "CODE"
; ============================================================================
start:
  sei
  clc
  xce
  rep #$38
  .a16
  .i16
  ldx #$1fff
  txs
  lda #$0000
  tcd
  a8
  lda #$8f
  sta $2100                    ; lights off
  stz $4200
  stz $420b
  stz $420c
  ldx #$2101
: stz $0000,x                  ; most of them want zero, and some want it twice
  stz $0000,x
  inx
  cpx #$2134
  bne :-
  lda #$80
  sta $2115
  lda #$30
  sta $2130
  lda #$e0
  sta $2132

  ldx #$0000                   ; nothing anywhere
  a16
: stz $0010,x
  inx
  inx
  cpx #$1e00
  bne :-
  a8
  ldx #$0000                   ; nor in the chip: the same nought, 65536 times
  stx $2116
  ldx #$1809
  stx $4300
  ldx #.loword(nothing)
  stx $4302
  stz $4304
  ldx #$0000
  stx $4305
  lda #1
  sta $420b

  to_cgram 0, text_pal, 8
  to_cgram 16, town_pal, 32
  to_cgram 32, far_pal, 32
  to_cgram 128, ghost_pal, 32
  to_vram CHR3, text_chr, TEXTS
  to_vram CHR1, town_chr, TOWNS
  to_vram CHR2, far_chr, FARS
  to_vram CHRS, sprite_chr, SPRITES
  to_vram MAP2, far_map, 4096

  lda #$09                     ; three sheets, and the writing's in front
  sta $2105
  lda #MAP1 >> 8 | 1
  sta $2107
  lda #MAP2 >> 8 | 1
  sta $2108
  lda #MAP3 >> 8
  sta $2109
  lda #CHR2 >> 8 | CHR1 >> 12
  sta $210b
  lda #MAP3 >> 12
  sta $210c
  lda #$60 | CHRS >> 13
  sta $2101
  lda #$17
  sta $212c

  a16
  ldx #0                       ; everybody off the bottom
  lda #$f000
: sta oam,x
  inx
  inx
  inx
  inx
  cpx #512
  bne :-
  a8
  lda #$02                     ; he's a big one. The rest aren't
  sta oam+512
  lda #$81
  sta $4200
  a16
  lda #$ffff
  sta newcol
  lda #$0080
  sta bright
  jsr read_best

; ============================================================================
title:
  jsr village                  ; every lamp out
  stz where
  stz panned
  stz camx
  lda #24
  sta camy
  jsr whole_sheet
  jsr wipe
  lda #LOGO                    ; the name
  sta t0
  ldy #MAP3 + 5 * 32 + 2
  ldx #4
@name:
  lda #28
  sta t1
: lda t0
  jsr tell
  inc t0
  iny
  dec t1
  bne :-
  tya
  clc
  adc #32 - 28
  tay
  dex
  bne @name
  jsr tick
  ldx #.loword(says_start)
  ldy #MAP3 + 20 * 32 + 10
  jsr print
  lda bestm
  ora bests
  beq :+
  ldx #.loword(says_best)
  ldy #MAP3 + 22 * 32 + 11
  jsr print
  ldy #MAP3 + 22 * 32 + 16
  lda bestm
  ldx bests
  jsr clock
: jsr float
  jsr tick
  jsr fade_in
@wait:
  inc panned
  lda panned                   ; up the street and back, with him in the middle of it
  lsr
  and #$07ff
  cmp #768
  bcc :+
  eor #$ffff
  sec
  adc #1536
  bpl :+
  stz panned
  lda #0
: sta camx
  jsr look_there
  jsr float
  jsr tick
  lda fresh
  and #START_ | B_ | A_
  beq @wait
  jsr fade_out

; ============================================================================
play:
  jsr village
  lda #1
  sta where
  stz lit
  stz minute
  stz second
  stz part
  stz vx
  stz vy
  stz ouch
  stz spark
  stz facing
  lda #24 * 16
  sta hx
  lda #192 * 16
  sta hy
  lda #6
  sta stood
  ldx #4
: lda f:bat_from,x
  sta batx,x
  lda #1
  sta batv,x
  dex
  dex
  bpl :-
  jsr camera
  jsr whole_sheet
  jsr wipe
  ldx #.loword(says_lamps)
  ldy #MAP3 + 2 * 32 + 2
  jsr print
  ldx #.loword(says_time)
  ldy #MAP3 + 2 * 32 + 21
  jsr print
  jsr score
  jsr everybody
  jsr tick
  jsr fade_in
  ldx #.loword(says_hello)
  jsr box
@go:
  jsr move
  jsr lamps
  jsr bats
  jsr camera
  jsr time
  jsr score
  jsr everybody
  jsr tick
  lda lit
  cmp #LAMPS
  bne @go

; ============================================================================
done:
  lda #2
  sta where
  ldx #50                      ; a moment to look at it
: phx
  jsr everybody
  jsr tick
  plx
  dex
  bne :-
  jsr keep_best
  ldx #.loword(says_done)
  jsr box
  jsr fade_out
  jmp title

; ============================================================================
; One picture: hand over what's been made up, wait for it to go, and read the pad
tick:
  a8
  lda #1
  sta ready
: wai
  lda ready
  bne :-
: lda $4212
  and #1
  bne :-
  a16
  lda pad
  eor #$ffff
  and $4218
  sta fresh
  lda $4218
  sta pad
  inc count
  rts

fade_in:
  stz bright
: jsr tick
  jsr tick
  inc bright
  lda bright
  cmp #15
  bne :-
  jmp tick

fade_out:
: jsr tick
  jsr tick
  dec bright
  bne :-
  lda #$80
  sta bright
  jmp tick

; ---------------------------------------------------------------------------
nmi:
  rep #$30
  .a16
  .i16
  pha
  phx
  phy
  a8
  lda $4210
  lda ready
  bne :+
  jmp @no
: ldx #$0000                   ; who's where
  stx $2102
  ldx #$0400
  stx $4300
  ldx #oam
  stx $4302
  stz $4304
  ldx #544
  stx $4305
  lda #1
  sta $420b
  ldx newcol                   ; a bit more of the village
  bmi :+
  jsr send_column
: a16
  ldx #0                       ; and anything else
@more:
  cpx queued
  beq @enough
  lda queue,x
  sta $2116
  lda queue+2,x
  sta $2118
  inx
  inx
  inx
  inx
  bra @more
@enough:
  stz queued
  a8
  lda camx
  sta $210d
  lda camx+1
  sta $210d
  a16
  lda camy
  dec                          ; the first line's never seen
  a8
  sta $210e
  xba
  sta $210e
  a16
  lda camx
  lsr
  a8
  sta $210f
  xba
  sta $210f
  a16
  lda camy
  lsr
  dec
  a8
  sta $2110
  xba
  sta $2110
  lda #$ff
  sta $2112
  sta $2112
  lda bright
  sta $2100
  stz ready
@no:
  rep #$30
  .a16
  ply
  plx
  pla
nothing_to_do:
  rti

; The column of squares in `column` goes where newcol belongs on the sheet, which is 64 of them round and round
send_column:
  .a8
  lda #$81
  sta $2115
  a16
  lda newcol
  and #63
  cmp #32
  bcc :+
  adc #$0400 - 33              ; (there's a carry)
: sta $2116
  lda #$1801
  sta $4300
  lda #column
  sta $4302
  lda #64
  sta $4305
  a8
  stz $4304
  lda #1
  sta $420b
  lda #$80
  sta $2115
  ldx #$ffff
  stx newcol
  rts
  .a16

gather:                        ; column A of the village, into newcol and `column`
  sta newcol
  asl
  tax
  ldy #0
: lda f:town,x
  sta column,y
  txa
  clc
  adc #256
  tax
  iny
  iny
  cpy #64
  bne :-
  rts

; ---------------------------------------------------------------------------
village:                       ; a fresh one, with the lights out
  ldx #0
: lda f:town_map,x
  sta f:town,x
  inx
  inx
  cpx #8192
  bne :-
  ldx #LAMPS * 2 - 2
: stz on,x
  dex
  dex
  bpl :-
  stz spark
  rts

whole_sheet:                   ; all of it that's near the screen. The lights are off
  lda camx
  lsr
  lsr
  lsr
  sta col
  sec
  sbc #16
  bpl :+
  lda #0
: sta t0
  clc
  adc #64
  sta t1
@next:
  lda t0
  cmp #128
  bcs @end
  jsr gather
  a8
  jsr send_column
  a16
  inc t0
  lda t0
  cmp t1
  bne @next
@end:
  rts

camera:                        ; on him, but not off the end of the street
  lda hx
  lsr4
  sec
  sbc #112
  bpl :+
  lda #0
: cmp #768
  bcc :+
  lda #768
: sta camx
  lda hy
  lsr4
  sec
  sbc #96
  bpl :+
  lda #0
: cmp #32
  bcc :+
  lda #32
: sta camy
look_there:                    ; does that need any more of it?
  lda camx
  lsr
  lsr
  lsr
  cmp col
  beq @no
  bcs @right
  sta col
  sec
  sbc #16
  bmi @no
  jmp gather
@right:
  sta col
  clc
  adc #47
  cmp #128
  bcs @no
  jmp gather
@no:
  rts

; ---------------------------------------------------------------------------
; Words
tell:                          ; A goes at Y in the chip's memory
  phx
  ldx queued
  sta queue+2,x
  tya
  sta queue,x
  inx
  inx
  inx
  inx
  stx queued
  plx
  rts

print:                         ; from X, to Y, up to a nought. Bare
  lda #LETTER
  sta t5
print_as:
  sty t6
@next:
  lda a:$0000,x
  and #$00ff
  beq @end
  inx
  cmp #10
  beq @line
  clc
  adc t5
  jsr tell
  iny
  bra @next
@line:
  lda t6
  clc
  adc #64                      ; every other row
  sta t6
  tay
  bra @next
@end:
  rts

wipe:                          ; no words at all
  ldy #MAP3
@row:
  ldx #128
: lda #0
  jsr tell
  iny
  dex
  bne :-
  jsr tick
  cpy #MAP3 + 28 * 32
  bne @row
  rts

clock:                         ; A minutes and X seconds, at Y
  phx
  ldx #LETTER
  stx t5
  plx
clock_as:
  phx
  clc
  adc t5
  adc #'0'
  jsr tell
  iny
  lda t5
  clc
  adc #':'
  jsr tell
  iny
  lda 1,s
  ldx #'0'
: cmp #10
  bcc :+
  sbc #10
  inx
  bra :-
: sta t4
  txa
  clc
  adc t5
  jsr tell
  iny
  lda t4
  clc
  adc t5
  adc #'0'
  jsr tell
  plx
  rts

score:
  lda lit
  clc
  adc #LETTER + '0'
  ldy #MAP3 + 2 * 32 + 8
  jsr tell
  ldy #MAP3 + 2 * 32 + 26
  lda minute
  ldx second
  jmp clock

; A box with the words at X in it, a row at a time, until a button's pressed
BOXTOP = 6
BOXTALL = 13
BOXLEFT = 3
BOXWIDE = 26
box:
  phx
  ldy #MAP3 + BOXTOP * 32 + BOXLEFT
  ldx #0
@row:
  phx
  lda #6                       ; the middle of it
  cpx #0
  bne :+
  lda #0
: cpx #BOXTALL - 1
  bne :+
  lda #12
: tax
  lda f:box_rows,x
  jsr tell
  iny
  lda #BOXWIDE - 2
  sta t1
: lda f:box_rows+2,x
  jsr tell
  iny
  dec t1
  bne :-
  lda f:box_rows+4,x
  jsr tell
  tya
  clc
  adc #33 - BOXWIDE
  tay
  phy
  jsr everybody
  jsr tick
  ply
  plx
  inx
  cpx #BOXTALL
  bne @row
  plx                          ; now the words
  lda #BOXED
  sta t5
  ldy #MAP3 + (BOXTOP + 2) * 32 + BOXLEFT + 2
  jsr print_as
  lda where
  cmp #2
  bne @wait
  ldy #MAP3 + (BOXTOP + 8) * 32 + BOXLEFT + 7            ; and how he did, on the last one
  lda minute
  ldx second
  jsr clock_as
  ldy #MAP3 + (BOXTOP + 8) * 32 + BOXLEFT + 17
  lda bestm
  ldx bests
  jsr clock_as
@wait:
  jsr everybody
  jsr tick
  lda fresh
  and #START_ | B_ | A_
  beq @wait
  ldx #BOXTALL                 ; and away again
  ldy #MAP3 + BOXTOP * 32 + BOXLEFT
@away:
  phx
  ldx #BOXWIDE
: lda #0
  jsr tell
  iny
  dex
  bne :-
  tya
  clc
  adc #32 - BOXWIDE
  tay
  phy
  jsr everybody
  jsr tick
  ply
  plx
  dex
  bne @away
  rts

; ---------------------------------------------------------------------------
; Ghostie
move:
  lda ouch
  beq :+
  dec ouch
: ldx #0
  lda ouch
  cmp #28
  bcs @towards                 ; still spinning
  lda pad
  and #RIGHT_
  beq :+
  ldx #32
  stz facing
: lda pad
  and #LEFT_
  beq @towards
  ldx #.loword(-32)
  lda #$4000
  sta facing
@towards:
  stx t0                       ; as fast as he's trying to go. He gets there, three at a time
  lda t0
  sec
  sbc vx
  beq @across
  bmi :++
  cmp #3
  bcc :+
  lda #3
: clc
  adc vx
  sta vx
  bra @across
: cmp #.loword(-3)
  bcs :+
  lda #.loword(-3)
: clc
  adc vx
  sta vx
@across:
  lda hx
  clc
  adc vx
  bpl :+
  lda #0
: cmp #(1024 - 32) * 16
  bcc :+
  lda #(1024 - 32) * 16
: sta hx

  lda fresh                    ; up
  and #B_ | A_
  beq :+
  lda stood
  beq :+
  lda #50
  sta puff
  stz stood
: lda pad
  and #B_ | A_
  bne :+
  stz puff                     ; let go and that's your lot
: lda puff
  beq @down
  dec puff
  lda #.loword(-44)
  sta vy
  bra @fall
@down:
  lda vy
  clc
  adc #4
  sta vy
  bmi @fall
  ldx #72
  lda pad
  and #B_ | A_
  beq :+
  ldx #14                      ; hang on, and he comes down like a hanky
: stx t0
  cpx vy
  bcs @fall
  stx vy
@fall:
  jsr feet
  sta t1
  lda hy
  clc
  adc vy
  bpl :+
  stz vy
  lda #0
: sta hy
  lda stood
  beq :+
  dec stood
: lda vy
  bmi @end
  jsr feet
  sta t2
  cmp t1
  beq @end
  cmp #28                      ; he's come to a new row. The ground's the ground
  bcs @land
  lda pad
  and #DOWN_
  bne @end                     ; but he can sink through anything else
  lda hx
  lsr4
  clc
  adc #8
  jsr anything
  bne @land
  lda hx
  lsr4
  clc
  adc #23
  jsr anything
  beq @end
@land:
  lda t2
  cmp #28
  bcc :+
  lda #28
: asl
  asl
  asl
  sec
  sbc #32
  asl4
  sta hy
  stz vy
  lda #6
  sta stood
@end:
  lda hx
  lsr4
  clc
  adc #16
  sta midx
  lda hy
  lsr4
  clc
  adc #16
  sta midy
  rts

feet:                          ; the row of squares they're in
  lda hy
  lsr4
  clc
  adc #31
  lsr
  lsr
  lsr
  rts

anything:                      ; to stand on, in row t2 at dot A? Not nought if so
  lsr
  lsr
  lsr
  pha
  lsr
  lsr
  lsr
  sta t3
  lda t2
  asl4
  clc
  adc t3
  tax
  lda f:tops,x
  and #$00ff
  sta t3
  pla
  and #7
  tay
  lda t3
: dey
  bmi :+
  lsr
  bra :-
: and #1
  rts

size_of:                       ; how far from nought A is
  bpl :+
  eor #$ffff
  inc
: rts

; ---------------------------------------------------------------------------
lamps:
  lda spark
  beq :+
  dec spark
: stz t7
  ldx #0
@next:
  ldy t7
  lda on,y
  bne @no
  lda f:lamp_list,x
  asl
  asl
  asl
  clc
  adc #8
  sec
  sbc midx
  jsr size_of
  cmp #18
  bcs @no
  lda f:lamp_list+2,x
  asl
  asl
  asl
  clc
  adc #8
  sec
  sbc midy
  jsr size_of
  cmp #20
  bcs @no
  lda #1                       ; there we are
  sta on,y
  inc lit
  lda #40
  sta spark
  lda f:lamp_list,x
  asl
  asl
  asl
  sta sparkx
  lda f:lamp_list+2,x
  asl
  asl
  asl
  sec
  sbc #18
  sta sparky
  jsr swap                     ; the lamp, and a window somewhere
  phx
  txa
  clc
  adc #12
  tax
  jsr swap
  plx
@no:
  txa
  clc
  adc #24
  tax
  inc t7
  inc t7
  lda t7
  cmp #LAMPS * 2
  bne @next
  rts

swap:                          ; X is at a column, a row and four squares to put there
  lda f:lamp_list,x
  sta t0
  lda f:lamp_list+2,x
  sta t1
  lda f:lamp_list+4,x
  jsr square
  inc t0
  lda f:lamp_list+6,x
  jsr square
  dec t0
  inc t1
  lda f:lamp_list+8,x
  jsr square
  inc t0
  lda f:lamp_list+10,x
square:                        ; A goes in column t0 of row t1, here and in the chip
  phx
  phy
  pha
  lda t1
  xba
  clc
  adc t0
  adc t0
  tax
  lda 1,s
  sta f:town,x
  lda t0
  and #32
  beq :+
  lda #$0400
: sta t4
  lda t0
  and #31
  ora t4
  sta t4
  lda t1
  asl4
  asl
  ora t4
  tay
  pla
  jsr tell
  ply
  plx
  rts

; ---------------------------------------------------------------------------
bats:
  ldx #4
@next:
  lda batv,x
  bmi @left
  inc batx,x
  lda batx,x
  cmp f:bat_to,x
  bcc @there
  lda #.loword(-1)
  sta batv,x
  bra @there
@left:
  dec batx,x
  lda f:bat_from,x
  cmp batx,x
  bcc @there
  lda #1
  sta batv,x
@there:
  lda ouch
  bne @no
  lda batx,x
  clc
  adc #8
  sec
  sbc midx
  jsr size_of
  cmp #16
  bcs @no
  jsr bat_height
  clc
  adc #8
  sec
  sbc midy
  jsr size_of
  cmp #16
  bcs @no
  lda #60                      ; that'll cost him
  sta ouch
  stz puff
  lda #40
  sta vy
  lda second
  clc
  adc #5
  sta second
  cmp #60
  bcc @no
  sbc #60
  sta second
  inc minute
@no:
  dex
  dex
  bpl @next
  rts

bat_height:                    ; of the one at X. They bob
  txa
  asl
  clc
  adc count
  lsr
  lsr
  and #15
  asl
  phx
  tax
  lda f:bob,x
  plx
  asl
  clc
  adc f:bat_high,x
  rts

time:
  inc part
  lda part
  cmp #60
  bcc @no
  stz part
  inc second
  lda second
  cmp #60
  bcc @no
  sbc #60
  sta second
  lda minute
  cmp #9
  bcs @no
  inc minute
@no:
  rts

; ---------------------------------------------------------------------------
; Who's where. Ghostie's first, then three bats and a spark
float:                         ; on the title page he's just there
  stz ouch
  lda #112
  sta t0
  lda count
  lsr
  lsr
  lsr
  and #15
  asl
  tax
  lda f:bob,x
  clc
  adc #112
  sta t1
  stz facing
  lda count
  lsr4
  and #1
  asl
  asl
  ora #$2000
  jsr him
  lda #$f0f0
  sta oam+5
  sta oam+9
  sta oam+13
  sta oam+17
  rts

everybody:
  lda hx
  lsr4
  sec
  sbc camx
  sta t0
  lda hy
  lsr4
  sec
  sbc camy
  sta t1
  ldx #$2040                   ; caught
  lda ouch
  bne @got
  ldx #$2008                   ; going up
  lda vy
  bmi @got
  ldx #$200c                   ; coming down
  lda stood
  beq @got
  lda count
  lsr4
  and #1
  asl
  asl
  ora #$2000
  tax
@got:
  txa
  jsr him

  lda oam+512
  and #$ff03
  sta oam+512
  ldx #4
@bat:
  txa
  asl
  tay
  lda batx,x
  sec
  sbc camx
  cmp #.loword(-15)
  bcs :+
  cmp #256
  bcc :+
  lda #$f0f0                   ; not in the picture
  sta oam+5,y
  bra @next
: a8
  sta oam+4,y
  a16
  and #$0100
  beq :+
  lda f:bat_side,x             ; half off the left
  ora oam+512
  sta oam+512
: jsr bat_height
  sec
  sbc camy
  dec
  a8
  sta oam+5,y
  a16
  lda count
  lsr
  lsr
  lsr
  and #1
  asl
  ora #$2044
  sta t2
  lda batv,x
  bpl :+
  lda t2
  ora #$4000
  sta t2
: lda t2
  sta oam+6,y
@next:
  dex
  dex
  bpl @bat

  lda #$f0f0
  sta oam+17
  lda spark
  beq @end
  lda sparkx
  sec
  sbc camx
  cmp #256
  bcs @end
  a8
  sta oam+16
  a16
  lda sparky
  sec
  sbc camy
  bmi @end
  a8
  sta oam+17
  a16
  lda spark
  lsr
  lsr
  lsr
  and #1
  asl
  ora #$2048
  sta oam+18
@end:
  rts

him:                           ; at t0, t1, looking like A
  ora facing
  sta oam+2
  lda ouch                     ; he blinks when he's been caught, like everybody used to
  beq :+
  lda count
  and #2
  beq :+
  lda #$e1                     ; (any lower and the bottom of him comes out at the top)
  sta t1
: a8
  lda t0
  sta oam
  lda t1
  dec
  sta oam+1
  a16
  rts

; ---------------------------------------------------------------------------
; The battery
SAVE = $700000
read_best:
  stz bestm
  stz bests
  lda f:SAVE
  cmp #$4f47                   ; "GO"
  bne @no
  lda f:SAVE+2
  eor #$a55a
  cmp f:SAVE+4
  bne @no
  lda f:SAVE+2
  and #$00ff
  sta bestm
  lda f:SAVE+3
  and #$00ff
  sta bests
@no:
  rts

keep_best:
  lda bestm
  ora bests
  beq @better
  lda bestm
  xba
  ora bests
  sta t0
  lda minute
  xba
  ora second
  cmp t0
  bcs @no
@better:
  lda minute
  sta bestm
  lda second
  sta bests
  xba
  ora bestm
  sta f:SAVE+2
  eor #$a55a
  sta f:SAVE+4
  lda #$4f47
  sta f:SAVE
@no:
  rts

; ============================================================================
says_start: .byte "PRESS START", 0
says_best:  .byte "BEST", 0
says_lamps: .byte "LAMPS  /", '0' + LAMPS, 0
says_time:  .byte "TIME", 0
says_hello: .byte "SOMEBODY'S PUT OUT", 10, "EVERY LAMP IN THE", 10, "VILLAGE. HOW RUDE.", 10, 10, "HOLD B TO FLOAT.", 0
says_done:  .byte "ALL NINE LIT!", 10, "NOBODY SAID THANK YOU.", 10, "NOBODY SCREAMED THOUGH", 10, "TIME      BEST", 0

box_rows:  .word EDGES, EDGES + 1, EDGES + 2, EDGES + 3, BOXED + ' ', EDGES + 4, EDGES + 5, EDGES + 6, EDGES + 7
bob:       .word 0, 2, 4, 5, 6, 5, 4, 2, 0, .loword(-2), .loword(-4), .loword(-5), .loword(-6), .loword(-5), .loword(-4), .loword(-2)
bat_from:  .word 150, 420, 700
bat_to:    .word 400, 660, 1000
bat_high:  .word 90, 44, 66
bat_side:  .word $0004, $0010, $0040
nothing:   .word 0

tops:      .incbin "tops.bin"
lamp_list: .incbin "lamps.bin"
text_pal:  .incbin "text.pal"
town_pal:  .incbin "town.pal"
far_pal:   .incbin "far.pal"
ghost_pal: .incbin "ghost.pal"

.segment "BANK1"
town_map:  .incbin "town.map"
far_map:   .incbin "far.map"
text_chr:  .incbin "text.chr"
sprite_chr: .incbin "sprites.chr"

.segment "BANK2"
town_chr:  .incbin "town.chr"
far_chr:   .incbin "far.chr"

.segment "HEADER"
  .byte "BOLO"                 ; whose it is, and what it's called for short. Neither's anybody's
  .res 12, 0
  .byte "LIGHTS ON            "
  .byte $20, $02, $07, $01     ; plain wiring, a battery, 128K, 2K to save in
  .byte $01, $00, $00
  .word $ffff, $0000
  .word 0, 0
  .word nothing_to_do, nothing_to_do, nothing_to_do, nmi, start, nothing_to_do
  .word 0, 0
  .word nothing_to_do, nothing_to_do, nothing_to_do, nothing_to_do, start, nothing_to_do
