; Lights Out: a Game Boy game for GhostPiOS, and a workout for its emulator.
;
; It scrolls, lays a panel over the scenery, fades, keeps its best time with a
; battery, draws Ghostie only every other picture (on the old screens that made
; him see-through), and prints you a certificate. Original, art and all.
; build.py makes the cartridge out of this, art.txt and asm.py.

; ---- high memory
vbl = $8a
pad = $8b
new = $8c
hx = $8d
hy = $8e
cx = $8f
cy = $90
left = $91
tick = $92
sec0 = $93
sec1 = $94
w1x = $95
w1d = $96
w2x = $97
w2d = $98
upd = $9a
hud = $9b
sumlo = $9c
sumhi = $9d
count = $9e
reply = $9f
; ---- ordinary memory
things = $c000
map = $c100
cert = $c200
; ---- how it's laid out
panel = $9c00
row1 = 96                      ; the watchmen's paths
row2 = 192
startx = 104
starty = 40

org $40
  push af
  ld a,1
  ldh (vbl),a
  pop af
  reti

org $100
  nop
  jp start

org $150
start:
  di
  ld sp,$dfff
  xor a
  ldh ($26),a                  ; quiet, until there's something to hear
  call dark
  ld hl,$c000
  ld bc,$0400
  call wipe
  ld hl,$ff8a
  ld bc,$0030
  call wipe
  ld hl,$fe00
  ld bc,$00a0
  call wipe
  ld hl,dma
  ld de,$ff80
  ld bc,10
  call copy
  ld hl,tiles
  ld de,$8000
  ld bc,tiles_end - tiles
  call copy
  ld a,1
  ldh ($ff),a

; ---------------------------------------------------------------- the front page
title:
  call dark
  call clear_panel
  ld hl,txt_title
  call texts
  call load_best
  jr nc,no_best
  ld hl,txt_best
  call texts
  ld a,(best1)
  ld b,a
  ld a,(best0)
  ld c,a
  ld hl,panel + 13*32 + 14
  call number
no_best:
  xor a
  ldh ($4a),a
  ldh ($42),a
  ldh ($43),a
  ld a,7
  ldh ($4b),a
  ld a,72                      ; Ghostie, in the middle
  ld b,72
  ld hl,things
  call ghost
  call light
  call fade_in
title_wait:
  call picture
  call read_pad
  ldh a,(new)
  and $90                      ; start, or A
  jr z,title_wait
  call fade_out

; ---------------------------------------------------------------- a new night
  call dark
  ld hl,world
  ld de,map
  ld bc,256
  call copy
  ld hl,map
  ld b,0                       ; how many lights
  ld c,0
count_lights:
  ld a,(hl+)
  cp 3
  jr nz,not_light
  inc b
not_light:
  dec c
  jr nz,count_lights
  ld a,b
  ldh (left),a
  xor a
draw_world:
  push af
  call block
  pop af
  inc a
  jr nz,draw_world
  call clear_panel
  ld hl,txt_hud
  call texts
  xor a
  ldh (tick),a
  ldh (sec0),a
  ldh (sec1),a
  ld a,1
  ldh (hud),a
  ldh (w1d),a
  ld a,$ff
  ldh (w2d),a
  ldh (upd),a
  ld a,24
  ldh (w1x),a
  ld a,200
  ldh (w2x),a
  call go_home
  ld a,128
  ldh ($4a),a
  ld a,7
  ldh ($4b),a
  call camera
  call scroll
  call who
  call light
  call show_hud
  call fade_in

play:
  call picture
  ldh a,(upd)                  ; a light's gone out: draw it out
  cp $ff
  jr z,no_upd
  call block
  ld a,$ff
  ldh (upd),a
no_upd:
  ldh a,(hud)
  and a
  call nz,show_hud
  call scroll
  call read_pad
  call move
  ldh a,(pad)
  bit 5,a                      ; B: like the wind
  call nz,move
  call snuff
  call watchmen
  call clock
  call camera
  call who
  ldh a,(left)
  and a
  jp z,won
  call caught
  jr nc,play

; ---------------------------------------------------------------- seen! back to where you came in, and ten seconds gone
  ld a,$1f
  call thump
  call fade_out
  ldh a,(sec0)
  add a,$10
  daa
  ldh (sec0),a
  jr nc,no_hundred
  ldh a,(sec1)
  inc a
  ldh (sec1),a
no_hundred:
  ld a,1
  ldh (hud),a
  call go_home
  call camera
  call who
  call picture
  call scroll
  call fade_in
  jr play

; ---------------------------------------------------------------- every light
won:
  call fade_out
  call dark
  call clear_panel
  call save_best
  ld hl,txt_won
  call texts
  ldh a,(sec1)
  ld b,a
  ldh a,(sec0)
  ld c,a
  ld hl,panel + 6*32 + 12
  call number
  ld a,(best1)
  ld b,a
  ld a,(best0)
  ld c,a
  ld hl,panel + 7*32 + 12
  call number
  xor a
  ldh ($4a),a
  ld hl,things
  ld bc,$00a0
  call wipe
  ld a,72
  ld b,80
  ld hl,things
  call ghost
  call light
  call fade_in
won_wait:
  call picture
  call read_pad
  ldh a,(new)
  bit 6,a
  jr nz,certificate
  and $90
  jr z,won_wait
  call fade_out
  jp title

certificate:
  ld hl,txt_printing
  call picture
  call texts
  call print
  ld hl,txt_printed
  call picture
  call texts
  jr won_wait

; ---------------------------------------------------------------- moving about
; The map's 16 by 16 blocks of 16 dots, so x and y in dots make an address with hardly any work.
at:                            ; hl = the block at x = d, y = e
  ld a,d
  swap a
  and $0f
  ld l,a
  ld a,e
  and $f0
  or l
  ld l,a
  ld h,hi(map)
  ret

solid:                         ; carry if there's something in the way at d + b, e + c
  push de
  ld a,d
  add a,b
  ld d,a
  ld a,e
  add a,c
  ld e,a
  call at
  pop de
  ld a,(hl)
  cp 5
  ccf
  ret

reach:                          ; go to d, e if there's room for a ghost there
  ld b,3
  ld c,7
  call solid
  ret c
  ld b,12
  call solid
  ret c
  ld c,14
  call solid
  ret c
  ld b,3
  call solid
  ret c
  ld a,d
  ldh (hx),a
  ld a,e
  ldh (hy),a
  ret

move:
  ldh a,(pad)
  ld h,a
  push hl
  bit 0,h
  jr z,not_right
  call here
  inc d
  call reach
not_right:
  pop hl
  push hl
  bit 1,h
  jr z,not_left
  call here
  dec d
  call reach
not_left:
  pop hl
  push hl
  bit 2,h
  jr z,not_up
  call here
  dec e
  call reach
not_up:
  pop hl
  bit 3,h
  ret z
  call here
  inc e
  jp reach

here:
  ldh a,(hx)
  ld d,a
  ldh a,(hy)
  ld e,a
  ret

go_home:
  ld a,startx
  ldh (hx),a
  ld a,starty
  ldh (hy),a
  ret

snuff:                         ; a light where you're floating? not any more
  call here
  ld a,d
  add a,8
  ld d,a
  ld a,e
  add a,10
  ld e,a
  call at
  ld a,(hl)
  cp 3
  ret nz
  inc a
  ld (hl),a
  ld a,l
  ldh (upd),a
  ldh a,(left)
  dec a
  ldh (left),a
  ld a,1
  ldh (hud),a
  ld a,$47
  jp thump

watchmen:                      ; to and fro, half as fast as you
  ldh a,(tick)
  rra
  ret c
  ldh a,(w1d)
  ld b,a
  ldh a,(w1x)
  add a,b
  ldh (w1x),a
  cp 20
  jr z,turn1
  cp 220
  jr nz,second
turn1:
  xor a
  sub b
  ldh (w1d),a
second:
  ldh a,(w2d)
  ld b,a
  ldh a,(w2x)
  add a,b
  ldh (w2x),a
  cp 100
  jr z,turn2
  cp 220
  ret nz
turn2:
  xor a
  sub b
  ldh (w2d),a
  ret

caught:                        ; carry if a lantern's on you
  ldh a,(w1x)
  ld d,a
  ld e,row1
  call near
  ret c
  ldh a,(w2x)
  ld d,a
  ld e,row2
near:
  ldh a,(hx)
  sub d
  jr nc,right_of
  cpl
  inc a
right_of:
  cp 11
  ret nc
  ldh a,(hy)
  sub e
  jr nc,below
  cpl
  inc a
below:
  cp 12
  ret

clock:
  ldh a,(tick)
  inc a
  cp 60
  jr nz,not_yet
  ldh a,(sec0)
  add a,1
  daa
  ldh (sec0),a
  jr nc,same_hundred
  ldh a,(sec1)
  inc a
  ldh (sec1),a
same_hundred:
  ld a,1
  ldh (hud),a
  xor a
not_yet:
  ldh (tick),a
  ret

camera:                        ; keep Ghostie in the middle, but don't look over the wall
  ldh a,(hx)
  sub 72
  jr nc,cx_low
  xor a
cx_low:
  cp 96
  jr c,cx_ok
  ld a,96
cx_ok:
  ldh (cx),a
  ldh a,(hy)
  sub 56
  jr nc,cy_low
  xor a
cy_low:
  cp 128
  jr c,cy_ok
  ld a,128
cy_ok:
  ldh (cy),a
  ret

scroll:
  ldh a,(cx)
  ldh ($43),a
  ldh a,(cy)
  ldh ($42),a
  ret

who:                           ; everybody, into the list that goes to the screen
  ld hl,things
  ldh a,(tick)
  rra
  jr c,unseen                  ; every other picture he isn't there. That's what makes him a ghost
  ldh a,(cy)
  ld b,a
  ldh a,(hy)
  sub b
  ld b,a
  ldh a,(cx)
  ld c,a
  ldh a,(hx)
  sub c
  call ghost
  jr men
unseen:
  xor a
  ld (hl+),a
  ld (hl+),a
  ld (hl+),a
  ld (hl+),a
  ld (hl+),a
  ld (hl+),a
  ld (hl+),a
  ld (hl+),a
men:
  ldh a,(w1x)
  ld d,a
  ldh a,(w1d)
  ld e,a
  ld a,row1
  call man
  ldh a,(w2x)
  ld d,a
  ldh a,(w2d)
  ld e,a
  ld a,row2
man:                           ; at d, a, facing e
  ld b,a
  ldh a,(cy)
  ld c,a
  ld a,b
  sub c
  ld b,a
  add a,16
  cp 132                       ; not over the score
  jr c,seen
  ld b,200
seen:
  ldh a,(cx)
  ld c,a
  ld a,d
  sub c
  ld c,man_tile
  bit 7,e
  jr nz,mirrored
pair:                          ; two tall things side by side: x = a, y = b, tiles from c
  ld d,a
  ld a,b
  add a,16
  ld (hl+),a
  ld a,d
  add a,8
  ld (hl+),a
  ld a,c
  ld (hl+),a
  xor a
  ld (hl+),a
  ld a,b
  add a,16
  ld (hl+),a
  ld a,d
  add a,16
  ld (hl+),a
  ld a,c
  add a,2
  ld (hl+),a
  xor a
  ld (hl+),a
  ret
mirrored:
  ld d,a
  ld a,b
  add a,16
  ld (hl+),a
  ld a,d
  add a,8
  ld (hl+),a
  ld a,c
  add a,2
  ld (hl+),a
  ld a,$20
  ld (hl+),a
  ld a,b
  add a,16
  ld (hl+),a
  ld a,d
  add a,16
  ld (hl+),a
  ld a,c
  ld (hl+),a
  ld a,$20
  ld (hl+),a
  ret
ghost:
  ld c,ghost_tile
  jr pair

; ---------------------------------------------------------------- the screen
picture:                       ; wait for the next one, and put everybody in it
  halt
  nop
  ldh a,(vbl)
  and a
  jr z,picture
  xor a
  ldh (vbl),a
  jp $ff80

dma:                           ; runs from up there, because nothing else can while it's going on
  ld a,hi(things)
  ldh ($46),a
  ld a,40
dma_wait:
  dec a
  jr nz,dma_wait
  ret

dark:
  ldh a,($40)
  rla
  ret nc
dark_wait:
  ldh a,($44)
  cp 144
  jr c,dark_wait
  di
  xor a
  ldh ($40),a
  ret

light:
  xor a
  ldh ($47),a
  ldh ($48),a
  ldh ($0f),a
  ldh (vbl),a
  ld a,%11110111
  ldh ($40),a
  ei
  ret

fade_in:
  ld hl,fades_in
  jr fade
fade_out:
  ld hl,fades_out
fade:
  ld b,4
fade_step:
  ld c,7
fade_wait:
  push hl
  push bc
  call picture
  pop bc
  pop hl
  dec c
  jr nz,fade_wait
  ld a,(hl+)
  ldh ($47),a
  ld a,(hl+)
  ldh ($48),a
  dec b
  jr nz,fade_step
  ret
fades_in:
  db $40,$40, $90,$80, $e4,$e0, $e4,$e0
fades_out:
  db $90,$80, $40,$40, $00,$00, $00,$00

block:                         ; draw the a'th block of the map
  ld c,a
  and $0f
  add a,a
  ld e,a
  ld a,c
  and $30
  add a,a
  add a,a
  or e
  ld l,a
  ld a,c
  swap a
  and $0f
  srl a
  srl a
  add a,$98
  ld h,a
  ld b,hi(map)
  ld a,(bc)
  add a,a
  add a,a
  add a,block_tile
  ld (hl+),a
  inc a
  ld (hl),a
  inc a
  ld de,31
  add hl,de
  ld (hl+),a
  inc a
  ld (hl),a
  ret

show_hud:
  xor a
  ldh (hud),a
  ldh a,(left)
  inc a
  ld (panel + 32 + 8),a
  ldh a,(sec1)
  ld b,a
  ldh a,(sec0)
  ld c,a
  ld hl,panel + 32 + 16
number:                        ; three figures: b has the first, c the other two
  ld a,b
  and $0f
  inc a
  ld (hl+),a
  ld a,c
  swap a
  and $0f
  inc a
  ld (hl+),a
  ld a,c
  and $0f
  inc a
  ld (hl),a
  ret

clear_panel:
  ld hl,panel
  ld bc,$0400
  jp wipe

texts:                         ; where, letters, 0, and so on until somewhere is nowhere
  ld a,(hl+)
  ld e,a
  ld a,(hl+)
  ld d,a
  or e
  ret z
texts_next:
  ld a,(hl+)
  cp $ff
  jr z,texts
  ld (de),a
  inc de
  jr texts_next

; ---------------------------------------------------------------- odds and ends
wipe:                          ; bc bytes from hl
  xor a
  ld (hl+),a
  dec bc
  ld a,b
  or c
  jr nz,wipe
  ret

copy:                          ; bc bytes from hl to de
  ld a,(hl+)
  ld (de),a
  inc de
  dec bc
  ld a,b
  or c
  jr nz,copy
  ret

read_pad:                      ; right left up down A B select start, lowest first
  ld a,$20
  ldh ($00),a
  ldh a,($00)
  ldh a,($00)
  cpl
  and $0f
  ld b,a
  ld a,$10
  ldh ($00),a
  ldh a,($00)
  ldh a,($00)
  ldh a,($00)
  ldh a,($00)
  cpl
  and $0f
  swap a
  or b
  ld b,a
  ld a,$30
  ldh ($00),a
  ldh a,(pad)
  cpl
  and b
  ldh (new),a
  ld a,b
  ldh (pad),a
  ret

thump:                         ; a puff of noise, for anyone with a speaker
  ld b,a
  ld a,$80
  ldh ($26),a
  ld a,$77
  ldh ($24),a
  ld a,$ff
  ldh ($25),a
  ld a,$a1
  ldh ($21),a
  ld a,b
  ldh ($22),a
  ld a,$80
  ldh ($23),a
  ret

; ---- the best time, which a battery looks after
best0 = $c300
best1 = $c301
load_best:                     ; carry if there is one
  ld a,$0a
  ld ($0000),a
  ld a,($a000)
  cp $b0
  jr nz,no_battery
  ld a,($a001)
  cp $00
  jr nz,no_battery
  ld a,($a002)
  ld (best0),a
  ld a,($a003)
  ld (best1),a
  xor a
  ld ($0000),a
  scf
  ret
no_battery:
  xor a
  ld ($0000),a
  ld a,$99
  ld (best0),a
  ld a,$09
  ld (best1),a
  and a
  ret

save_best:
  call load_best
  ld a,(best1)
  ld b,a
  ldh a,(sec1)
  cp b
  jr c,better
  ret nz
  ld a,(best0)
  ld b,a
  ldh a,(sec0)
  cp b
  ret nc
better:
  ld a,$0a
  ld ($0000),a
  ldh a,(sec0)
  ld (best0),a
  ld ($a002),a
  ldh a,(sec1)
  ld (best1),a
  ld ($a003),a
  ld a,$b0
  ld ($a000),a
  xor a
  ld ($a001),a
  ld ($0000),a
  ret

; ---------------------------------------------------------------- a certificate, on the little printer
print:
  ld hl,cert
  ld bc,160
  call wipe
  ld hl,txt_cert
  call texts
  ldh a,(sec1)
  ld b,a
  ldh a,(sec0)
  ld c,a
  ld hl,cert + 5*20 + 8
  call number
  ld a,1                       ; wake up
  ld bc,0
  call packet
  call packet_end
  ld hl,cert
  ld a,4                       ; four lots of two rows
strips:
  push af
  ld a,4
  ld bc,640
  call packet
  ld a,40
strip:
  push af
  ld a,(hl+)
  push hl
  ld l,a                       ; which of the letters and pictures it is, times sixteen
  ld h,0
  add hl,hl
  add hl,hl
  add hl,hl
  add hl,hl
  ld de,tiles
  add hl,de
  ld b,16
strip_byte:
  ld a,(hl+)
  call send
  dec b
  jr nz,strip_byte
  pop hl
  pop af
  dec a
  jr nz,strip
  call packet_end
  pop af
  dec a
  jr nz,strips
  ld a,4                       ; that's all of it
  ld bc,0
  call packet
  call packet_end
  ld a,2                       ; go
  ld bc,4
  call packet
  ld a,1
  call send
  ld a,$13
  call send
  ld a,$e4
  call send
  ld a,$40
  call send
  jp packet_end

packet:                        ; the start of one: what to do is a, how much is bc
  push af
  ld a,$88
  call send
  ld a,$33
  call send
  xor a
  ldh (sumlo),a
  ldh (sumhi),a
  pop af
  call send
  xor a
  call send
  ld a,c
  call send
  ld a,b
  jr send

packet_end:                    ; the sum, and how it went
  ldh a,(sumhi)
  ld d,a
  ldh a,(sumlo)
  call send
  ld a,d
  call send
  xor a
  call send
  xor a
  call send
  ldh a,($01)
  ldh (reply),a
  ret

send:                          ; a byte down the cable
  push bc
  ld c,a
  ldh a,(sumlo)
  add a,c
  ldh (sumlo),a
  jr nc,no_carry
  ldh a,(sumhi)
  inc a
  ldh (sumhi),a
no_carry:
  ld a,c
  ldh ($01),a
  ld a,$81
  ldh ($02),a
sending:
  ldh a,($02)
  rla
  jr c,sending
  pop bc
  ret

; ---------------------------------------------------------------- words
txt_title:
  dw panel + 2*32 + 5
  text "LIGHTS OUT"
  db $ff
  dw panel + 4*32
  text "A GHOST HATES A LAMP"
  db $ff
  dw panel + 6*32 + 1
  text "PUT OUT EVERY ONE."
  db $ff
  dw panel + 7*32 + 1
  text "MIND THE WATCHMEN."
  db $ff
  dw panel + 15*32 + 4
  text "PRESS  START"
  db $ff
  dw 0
txt_best:
  dw panel + 13*32 + 3
  text "BEST TIME"
  db $ff
  dw 0
txt_hud:
  dw panel
  db 41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41
  db $ff
  dw panel + 32 + 1
  text "LIGHTS"
  db $ff
  dw panel + 32 + 11
  text "TIME"
  db $ff
  dw 0
txt_won:
  dw panel + 2*32 + 7
  text "BOO."
  db $ff
  dw panel + 4*32 + 2
  text "DARK AT LONG LAST"
  db $ff
  dw panel + 6*32 + 5
  text "TIME"
  db $ff
  dw panel + 7*32 + 5
  text "BEST"
  db $ff
  dw panel + 14*32 + 3
  text "START   AGAIN"
  db $ff
  dw panel + 15*32 + 3
  text "SELECT  PRINT"
  db $ff
  dw 0
txt_printing:
  dw panel + 15*32 + 3
  text "PRINTING....."
  db $ff
  dw 0
txt_printed:
  dw panel + 15*32 + 3
  text "PRINTED.     "
  db $ff
  dw 0
txt_cert:
  dw cert
  db 41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41
  db $ff
  dw cert + 2*20 + 2
  text "THIS GHOST IS"
  db $ff
  dw cert + 3*20 + 2
  text "HEREBY FEARED"
  db $ff
  dw cert + 5*20 + 2
  text "TIME"
  db $ff
  dw cert + 3*20 + 17
  db ghost_tile, ghost_tile + 2, $ff
  dw cert + 4*20 + 17
  db ghost_tile + 1, ghost_tile + 3, $ff
  dw cert + 7*20
  db 41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41
  db $ff
  dw 0
