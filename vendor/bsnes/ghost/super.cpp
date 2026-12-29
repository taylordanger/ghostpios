/*
 * ghostsuper: a Super Nintendo at the other end of a pipe. The console is
 * bsnes; what's here is GhostPiOS's end of it.
 *
 *     ghostsuper cartridge.sfc cartridge.srm folder width height up down
 *
 * `width` and `height` are the page in dots of ink, at `up` of those to `down`
 * of the game's. Time only passes in here when it's told to. A command is a
 * letter and its bytes. Keys take two bytes, low one first.
 *
 *   T n keys            n pictures' worth of time, with these keys held
 *   G n keys after ahead   the same, but draw the page as it'll be `ahead` pictures from now, if `after` are the
 *                       keys that stay held. Nothing's any different for having looked
 *   U n keys most       the same as T, then let go and carry on until the page settles, up to `most` tens of pictures
 *   O what value        0 the camera, 1 the shades
 *   S slot              write everything down (folder/slot0.state and so on)
 *   L slot              and go back to it
 *   R n                 go back n half seconds, as far as they're remembered
 *   X                   switch it off and on again
 *   B                   put the cartridge's own save on the card now
 *   P                   the picture as it is: 256 by 224 shades, a byte each
 *   M lo mid hi         a byte of its memory, in `spare`. For the tests
 *   Q                   stop
 *
 * Every answer starts with a Reply. Then, for everything but P, comes the page:
 * rows of bits, 1 for black, padded to whole bytes.
 */
#include <sfc/sfc.hpp>
#undef platform
#include <heuristics/heuristics.hpp>
#include <heuristics/heuristics.cpp>
#include <heuristics/super-famicom.cpp>
#include <heuristics/resources.hpp>

extern "C" {
#include "art.h"
}

#include <time.h>
#include <vector>
#include <unistd.h>

using namespace SuperFamicom;

enum { REWIND = 120 };                       /* half seconds */
enum { FLICKER = 5 };                        /* pictures somebody can be missing for and still count as there */

struct __attribute__((packed)) Reply {
  char magic[2];
  uint8_t flags;                             /* 1 wide, 2 dark, 4 stuck, 8 colour, 16 can save, 32 a chip nobody has the inside of, 64 fifty pictures a second */
  uint8_t quiet;                             /* pictures since anything changed, up to 255 */
  uint32_t pictures, prints, turns, scenes, holds, ran;
  uint8_t ok, behind, saves, spare;          /* did that work, half seconds you can go back, times the card's been written to */
  char title[17];
  uint8_t world;                             /* which layer it's taken for the ground, and what it makes of the four of them */
  char kinds[14];
};

static double now() {
  timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec + t.tv_nsec / 1e9;
}

/* ------------------------------------------------------------------ files */

static bool write_file(const char* path, const uint8_t* a, size_t n, const uint8_t* b = nullptr, size_t m = 0) {      /* all of it or none of it */
  char tmp[4096];
  FILE* f;
  if(snprintf(tmp, sizeof tmp, "%s.part", path) >= (int)sizeof tmp || !(f = fopen(tmp, "wb"))) return false;
  bool good = fwrite(a, 1, n, f) == n && (!m || fwrite(b, 1, m, f) == m) && !fflush(f) && !fsync(fileno(f));
  good = !fclose(f) && good;
  if(good && !rename(tmp, path)) return true;
  unlink(tmp);
  return false;
}

static bool read_file(const char* path, std::vector<uint8_t>& out, long top = 1 << 26) {
  FILE* f = fopen(path, "rb");
  if(!f) return false;
  fseek(f, 0, SEEK_END);
  long n = ftell(f);
  bool good = n >= 0 && n <= top;
  if(good) {
    out.resize(n);
    fseek(f, 0, SEEK_SET);
    good = fread(out.data(), 1, n, f) == (size_t)n;
  }
  fclose(f);
  return good;
}

/* What the console writes to its battery goes here first, and to the card when it's stopped changing. */
struct Jotter : vfs::file {
  std::vector<uint8_t>& to;
  uintmax at = 0;
  Jotter(std::vector<uint8_t>& to) : to(to) { to.clear(); }
  auto size() const -> uintmax override { return to.size(); }
  auto offset() const -> uintmax override { return at; }
  auto seek(intmax offset, index i = index::absolute) -> void override { at = i == index::absolute ? offset : at + offset; }
  auto read() -> uint8_t override { return 0; }
  auto write(uint8_t data) -> void override {
    if(at >= to.size()) to.resize(at + 1);
    to[at++] = data;
  }
};

/* ------------------------------------------------------------------ the console and its cartridge */

struct Shelf : Emulator::Platform {
  vector<uint8_t> rom;
  string manifest, title, region;
  uint program = 0, data = 0, expansion = 0, chip = 0;       /* how much of the file each part takes */
  std::vector<uint8_t> battery, clock, jotted, jotted_clock;
  uint16_t pad = 0;
  bool missing = false;

  auto open(uint id, string name, vfs::file::mode mode, bool required) -> shared_pointer<vfs::file> override {
    if(mode == vfs::file::mode::write) {
      if(name == "save.ram") return new Jotter(jotted);
      if(name == "time.rtc") return new Jotter(jotted_clock);
      return {};
    }
    if(name == "ipl.rom") return vfs::memory::file::open(iplrom, sizeof(iplrom));
    if(name == "boards.bml") return vfs::memory::file::open(Boards, sizeof(Boards));
    if(name == "manifest.bml") return vfs::memory::file::open(manifest.data<uint8_t>(), manifest.size());
    if(name == "program.rom") return vfs::memory::file::open(rom.data(), program);
    if(name == "data.rom") return vfs::memory::file::open(rom.data() + program, data);
    if(name == "expansion.rom") return vfs::memory::file::open(rom.data() + program + data, expansion);
    if(name == "save.ram" && battery.size()) return vfs::memory::file::open(battery.data(), battery.size());
    if(name == "time.rtc" && clock.size()) return vfs::memory::file::open(clock.data(), clock.size());
    if(chip && name.endsWith(".program.rom")) return vfs::memory::file::open(rom.data() + program + data + expansion, chip);
    /* The inside of a chip nobody's given us. It always asks, but it's only stuck if it insists: it can stand in for most of them itself. */
    if(required && (name.endsWith(".program.rom") || name.endsWith(".data.rom") || name == "DSP3" || name == "ST011")) missing = true;
    return {};
  }

  auto load(uint id, string name, string type, vector<string> options) -> Emulator::Platform::Load override {
    if(id == ID::SuperFamicom) return {id, region};
    return {id, options.size() ? options[0] : string{}};
  }

  auto inputPoll(uint port, uint device, uint input) -> int16 override {
    return port == ID::Port::Controller1 && input < 12 ? pad >> input & 1 : 0;
  }
};

static Shelf shelf;
static Interface* console;
static Art* art;

static bool plug_in(const char* path) {
  shelf.rom = file::read(path);
  if((shelf.rom.size() & 0x7fff) == 512) {   /* what a floppy disk copier used to put at the front */
    memory::move(&shelf.rom[0], &shelf.rom[512], shelf.rom.size() - 512);
    shelf.rom.resize(shelf.rom.size() - 512);
  }
  if(shelf.rom.size() < 0x8000) return false;
  Heuristics::SuperFamicom h(shelf.rom, path);
  shelf.title = h.title(), shelf.region = h.videoRegion(), shelf.manifest = h.manifest();
  shelf.program = h.programRomSize(), shelf.data = h.dataRomSize(), shelf.expansion = h.expansionRomSize(), shelf.chip = h.firmwareRomSize();
  if(!shelf.program || shelf.program + shelf.data + shelf.expansion + shelf.chip > shelf.rom.size()) return false;

  console->configure("Audio/Frequency", 48000);
  console->configure("Video/BlurEmulation", false);
  console->configure("Hacks/PPU/Fast", true);
  console->configure("Hacks/PPU/NoSpriteLimit", true);       /* a real one can't draw more than so many people in a row, so they blink */
  console->configure("Hacks/PPU/Mode7/Scale", 1);
  console->configure("Hacks/DSP/Fast", true);
  console->configure("Hacks/Coprocessor/DelayedSync", true);
  console->configure("Hacks/Coprocessor/PreferHLE", true);
  if(!console->load()) return false;

  /* bsnes's own list of games that its quick ways don't suit */
  string t = shelf.title;
  if(t == "KOUSHIEN_2" || t == "RENDERING RANGER R2" || (t == "BUBSY II" && shelf.region == "PAL")) console->configure("Hacks/DSP/Fast", false);
  if(t == "FIREPOWER 2000" || t == "SUPER SWIV" || t == "NHL '94" || t == "NHL PROHOCKEY'94"
     || (t == "ADVENTURES OF FRANKEN" && shelf.region == "PAL")) console->configure("Hacks/PPU/RenderCycle", 32);
  if(t == "Sugoro Quest++") console->configure("Hacks/PPU/RenderCycle", 128);
  if(t == "The Hurricanes") console->configure("Hacks/Entropy", "None");

  console->connect(ID::Port::Controller1, ID::Device::Gamepad);
  console->power();
  console->setRunAhead(true);                /* there's nobody listening, so it needn't make a sound */
  return true;
}

/* ------------------------------------------------------------------ looking at the picture chip */

static ArtDot under[ART_H][ART_W], over[ART_H][ART_W];

static uint16_t blend(uint16_t a, uint16_t b) { return (a & 0x7bde) / 2 + (b & 0x7bde) / 2; }

/* bsnes calls this as each line gets drawn: once with just the scenery on it, and again with everybody in front. */
static void watch(PPUfast::Line& l, bool finished) {
  int y = (int)l.y - 1;
  if(y < 0 || y >= ART_H) return;
  bool fine = l.io.pseudoHires || l.io.bgMode == 5 || l.io.bgMode == 6;      /* twice as many dots across, half as wide */
  ArtDot* to = finished ? over[y] : under[y];
  for(uint x = 0; x < 256; x++) {
    uint16_t c = l.pixel(x, l.above[x], l.below[x]);
    if(fine) c = blend(c, l.pixel(x, l.below[x], l.above[x]));
    uint s = l.above[x].source;
    to[x].colour = c;
    to[x].whose = s < 4 ? s : s == PPUfast::Source::COL ? ART_NOBODY : ART_SPRITE;
    to[x].depth = l.above[x].priority;
  }
}

struct Body { int x, y, w, h; uint16_t what; uint8_t palette, age; bool hflip, vflip; uint16_t tile; };

static std::vector<Body> about;              /* who's been seen lately */

static void size_of(const PPUfast::Object& o, int& w, int& h) {
  static const uint8_t W[2][8] = {{8, 8, 8, 16, 16, 32, 16, 16}, {16, 32, 64, 32, 64, 64, 32, 32}};
  static const uint8_t H[2][8] = {{8, 8, 8, 16, 16, 32, 32, 32}, {16, 32, 64, 32, 64, 64, 64, 32}};
  w = W[o.size][ppufast.io.obj.baseSize & 7], h = H[o.size][ppufast.io.obj.baseSize & 7];
}

static void track() {                        /* after every picture: where everything is, whether or not anybody looks at it */
  static ArtFrame f;
  auto& io = ppufast.io;
  memset(&f, 0, sizeof f);
  static const uint8_t LAYERS[8] = {15, 7, 3, 3, 3, 3, 1, 0};
  for(int y = 0; y < ART_H; y++) {
    auto& l = ppufast.lines[y + 1].io;
    auto& t = f.line[y];
    t.on = !l.displayDisable, t.bright = l.displayBrightness;
    const PPUfast::IO::Background* bg[4] = {&l.bg1, &l.bg2, &l.bg3, &l.bg4};
    for(int i = 0; i < 4; i++) {
      if(LAYERS[l.bgMode & 7] >> i & 1 && (bg[i]->aboveEnable || bg[i]->belowEnable)) {
        t.layers |= 1 << i;
        t.blur |= bg[i]->mosaicEnable && l.mosaic.size > 1;
      }
      t.h[i] = bg[i]->hoffset, t.v[i] = bg[i]->voffset;
    }
  }
  const PPUfast::IO::Background* bg[4] = {&io.bg1, &io.bg2, &io.bg3, &io.bg4};
  for(int i = 0; i < 4; i++) {
    int tile = bg[i]->tileSize || io.bgMode == 5 || io.bgMode == 6 ? 512 : 256;
    f.wide[i] = tile << (bg[i]->screenSize & 1), f.tall[i] = (bg[i]->tileSize ? 512 : 256) << (bg[i]->screenSize >> 1 & 1);
  }
  f.notes = io.bgMode == 1 ? 4 : 0;
  f.steer = (shelf.pad & 15) != 0;           /* up, down, left and right are the bottom four */
  std::vector<Body> here;
  for(int i = 0; i < 128; i++) {
    auto& o = ppufast.objects[i];
    int w, h, x = o.x & 511, y = o.y - 1;    /* (bsnes has it a line down, because that's when it's drawn, and its lines start at 1) */
    size_of(o, w, h);
    if(x >= 256) x -= 512;
    if(y >= 240 && y + h > 256) y -= 256;
    bool seen = x > -w && y > -h && y < ART_H && x < ART_W;
    int big = max(w, h);
    f.thing[i] = {(int16_t)x, (int16_t)(seen ? y : 999), (uint16_t)(o.character | o.nameselect << 8 | o.palette << 9 | (big >= 64 ? 3 : big >= 32 ? 2 : big >= 16) << 14)};
    if(seen) here.push_back({x, y, w, h, f.thing[i].what, o.palette, 0, o.hflip, o.vflip, (uint16_t)(o.character | o.nameselect << 8)});
  }
  for(auto& b : about) {                     /* anybody gone, and not just moved? They may only be blinking */
    if(++b.age > FLICKER) continue;
    bool back = false;
    for(auto& n : here) if(!n.age && abs(n.x - b.x) < 12 && abs(n.y - b.y) < 12) { back = true; break; }
    if(!back && here.size() < 256) here.push_back(b);
  }
  about.swap(here);
  art_track(art, &f);
}

/* Whoever's blinking and happens to be off, as the chip would have drawn them. */
static void put_back() {
  for(auto& b : about) {
    if(!b.age) continue;
    uint base = ppufast.io.obj.tiledataAddress + (b.tile >> 8 ? (1 + ppufast.io.obj.nameselect) << 12 : 0);
    for(int r = 0; r < b.h; r++) {
      int y = b.y + r;
      if(y < 0 || y >= ART_H || ppufast.lines[y + 1].io.displayDisable || !ppufast.lines[y + 1].io.obj.aboveEnable) continue;
      int fr = b.vflip ? (b.w == b.h ? b.h - 1 - r : (r < b.w ? b.w - 1 - r : b.w + (b.w - 1) - (r - b.w))) : r;
      for(int c = 0; c < b.w; c++) {
        int x = b.x + c;
        if(x < 0 || x >= ART_W || over[y][x].whose == ART_SPRITE) continue;
        int fc = b.hflip ? b.w - 1 - c : c;
        uint tile = ((b.tile & 0xf0) + (fr >> 3 << 4) & 0xf0) | ((b.tile + (fc >> 3)) & 15);
        uint at = base + (tile << 4) + (fr & 7);
        uint16_t p = ppufast.vram[at & 0x7fff], q = ppufast.vram[(at + 8) & 0x7fff];
        int bit = 7 - (fc & 7), v = (p >> bit & 1) | (p >> (bit + 8) & 1) << 1 | (q >> bit & 1) << 2 | (q >> (bit + 8) & 1) << 3;
        if(!v) continue;
        over[y][x].colour = ppufast.lines[y + 1].cgram[128 + b.palette * 16 + v];
        over[y][x].whose = ART_SPRITE;
      }
    }
  }
}

/* ------------------------------------------------------------------ time */

static uint32_t at, looked, seen_at, ran, saves;             /* pictures since switching on, and how far along the artist has been shown */
static struct { std::vector<uint8_t> state; } past[REWIND];
static int past_at, past_n, since;
static const char *save_path, *folder;
static std::vector<uint8_t> kept;                            /* how things are, while the page is drawn of how they're going to be */
static uint32_t kept_at;
static bool ahead, ok = true;
static double steady_at;
static uint32_t jot_at;

static void hush(bool blind) { PPUfast::Line::blind = blind; }

static std::vector<uint8_t> freeze() {       /* quick and exact, but no good to anybody after we've gone */
  auto s = console->serialize(0);
  return {s.data(), s.data() + s.size()};
}

static bool thaw(const std::vector<uint8_t>& v) {
  serializer s{v.data(), (uint)v.size()};
  return v.size() && console->unserialize(s);
}

/* A picture's worth of time. The artist wants to know about each once, and may have been told about this one already,
 * before it happened. `show` if it's going to be drawn. */
static void one(uint16_t keys, bool show) {
  shelf.pad = keys;
  bool fresh = ++at > looked;
  if(fresh && show)
    for(int y = 0; y < ART_H; y++)
      for(int x = 0; x < ART_W; x++) under[y][x] = over[y][x] = {0, ART_NOBODY, 0};
  hush(!(fresh && show));
  console->run();
  hush(true);
  if(!fresh) return;
  looked = at;
  track();
  if(!show) return;
  put_back();
  art_look(art, under, over);
}

static void remember() {
  since = 0;
  past[past_at].state = freeze();
  past_at = (past_at + 1) % REWIND;
  past_n = min(past_n + 1, (int)REWIND);
}

/* The battery. bsnes is asked for it now and then, and if it's not what's on the card, and has stopped changing, it goes there. */
static void jot(bool now_please) {
  if(!now_please && at - jot_at < 60) return;
  jot_at = at;
  auto before = shelf.jotted;
  console->save();
  if(shelf.jotted.empty() || (shelf.jotted != before && !now_please)) return;
  if(shelf.jotted != shelf.battery) {
    if(write_file(save_path, shelf.jotted.data(), shelf.jotted.size())) shelf.battery = shelf.jotted, saves++;
    else ok = false;
  }
  if(shelf.jotted_clock.size() && shelf.jotted_clock != shelf.clock && (now_please || saves)) {
    char path[4096];
    snprintf(path, sizeof path, "%s/cart.rtc", folder);
    if(write_file(path, shelf.jotted_clock.data(), shelf.jotted_clock.size())) shelf.clock = shelf.jotted_clock;
  }
}

static void run(int n, uint16_t keys, bool show) {
  while(n-- > 0) {
    one(keys, show && !n);
    ran++;
    if(++since >= 30) remember();
  }
  jot(false);
}

/* Ink takes a moment to get where it's going, so a picture of now is a picture of a moment ago by the time it's there. Better
 * to draw the one that'll be right by then: carry on a little with the same keys held, look, and come back (`answer` does that
 * part, when the page is drawn). If you let go in the meantime it was a guess, and only just wrong. */
static void look_ahead(int n, uint16_t keys) {
  kept = freeze(), kept_at = at, ahead = true;
  while(n-- > 0) one(keys, !n);
}

static void again() {                        /* the picture's jumped: start the page afresh */
  art_start(art);
  about.clear();
  looked = at;
}

struct __attribute__((packed)) Heading { char magic[4]; uint32_t whose; int64_t when; };     /* what a state starts with */

static Heading heading() {
  static uint32_t sum = Hash::CRC32(shelf.rom).value();      /* one cartridge's place is no use to another */
  return {{'G', 'S', 'u', '1'}, sum, (int64_t)time(nullptr)};
}

static bool put_state(int slot) {
  char path[4096];
  Heading h = heading();
  auto s = console->serialize(1);
  snprintf(path, sizeof path, "%s/slot%d.state", folder, slot);
  return s.size() && write_file(path, (const uint8_t*)&h, sizeof h, s.data(), s.size());
}

static bool get_state(int slot) {
  char path[4096];
  std::vector<uint8_t> v;
  Heading h = heading();
  snprintf(path, sizeof path, "%s/slot%d.state", folder, slot);
  if(!read_file(path, v) || v.size() < sizeof h + 8 || memcmp(v.data(), &h, 8)) return false;
  uint32_t size;                             /* it says how long it ought to be, four bytes in. bsnes trusts it, so somebody had better look */
  memcpy(&size, v.data() + sizeof h + 4, 4);
  if(size != v.size() - sizeof h) return false;
  serializer s{v.data() + sizeof h, size};
  return console->unserialize(s);
}

/* ------------------------------------------------------------------ the pipe */

static uint8_t* dots;
static int width, height, stride, peeked;

static void answer(bool raw) {
  static uint8_t shades[ART_H][ART_W];
  Reply r;
  ArtNews n;

  if(!raw) art_ink(art, dots, stride);
  if(ahead) thaw(kept), at = kept_at, ahead = false;         /* that hasn't happened yet */
  art_news(art, &n);
  memset(&r, 0, sizeof r);
  memcpy(r.magic, "Su", 2);
  r.flags = n.wide | (ppufast.io.displayDisable ? 2 : 0) | (cpu.r.stp ? 4 : 0) | 8 | (shelf.region == "PAL" ? 64 : 0) | (shelf.jotted.size() || shelf.battery.size() ? 16 : 0) | (shelf.missing ? 32 : 0) | (n.watching ? 128 : 0);
  r.quiet = min(n.quiet, 255);
  r.pictures = at, r.turns = n.turns, r.scenes = n.scenes, r.holds = n.holds, r.ran = ran;
  r.ok = ok, r.behind = past_n, r.saves = saves, r.spare = peeked;
  strncpy(r.title, shelf.title, 16);
  r.world = n.world;
  for(int l = 0; l < 3; l++) memcpy(r.kinds + l * 4, n.kinds[l], 4);
  fwrite(&r, sizeof r, 1, stdout);
  if(raw) {
    art_shades(art, shades);
    fwrite(shades, 1, sizeof shades, stdout);
  } else
    fwrite(dots, 1, (size_t)stride * height, stdout);
  fflush(stdout);
}

static int two() { int a = getchar(); return a | getchar() << 8; }

int main(int argc, char** argv) {
  int c, n, keys, most;

  if(argc != 8) {
    fprintf(stderr, "ghostsuper cartridge.sfc cartridge.srm folder width height up down\n");
    return 2;
  }
  save_path = argv[2], folder = argv[3], width = atoi(argv[4]), height = atoi(argv[5]);
  if(!(art = art_new(width, height, atoi(argv[6]), atoi(argv[7])))) {
    fprintf(stderr, "that isn't a page\n");
    return 2;
  }
  stride = (width + 7) / 8;
  dots = (uint8_t*)calloc(stride, height);
  read_file(save_path, shelf.battery, 1 << 20);
  {
    char path[4096];
    snprintf(path, sizeof path, "%s/cart.rtc", folder);
    read_file(path, shelf.clock, 1 << 12);
  }
  Emulator::platform = &shelf;
  console = new Interface;
  PPUfast::Line::watch = watch;
  hush(true);
  if(!plug_in(argv[1])) {
    fprintf(stderr, "that isn't a cartridge\n");
    return 1;
  }
  jot(true);
  answer(false);
  while((c = getchar()) != EOF) {
    ok = true, ran = 0;
    switch(c) {
    case 'T':
      n = getchar(), keys = two();
      run(n, keys, true);
      break;
    case 'G':
      n = getchar(), keys = two(), most = two(), c = getchar();
      run(n, keys, !c);
      if(c) look_ahead(c, most);
      break;
    case 'U': {
      ArtNews w;
      n = getchar(), keys = two(), most = getchar() * 10;
      run(n, keys, true);
      for(most -= n, art_news(art, &w); most > 0 && w.quiet < 12; most -= 2) run(2, 0, true), art_news(art, &w);
      break;
    }
    case 'O': {
      static int camera = ART_PAGES, shades = ART_DOTS;
      n = getchar(), keys = getchar();
      if(n == 0 && keys <= ART_PAGES) camera = keys;
      else if(n == 1 && keys <= ART_WOODCUT) shades = keys;
      else ok = false;
      art_set(art, camera, shades);
      break;
    }
    case 'S': ok = put_state(getchar()); break;
    case 'L':
      if((ok = get_state(getchar()))) again(), run(2, 0, true);
      break;
    case 'R':
      n = min(getchar(), past_n);
      if((ok = n > 0)) {
        past_at = (past_at - n + REWIND) % REWIND, past_n -= n, since = 0;
        ok = thaw(past[past_at].state);
        looked = at;
        run(1, 0, true);
      }
      break;
    case 'X':
      jot(true);
      console->unload();
      ok = plug_in(argv[1]);
      again();
      break;
    case 'B': jot(true); break;
    case 'M':
      n = two(), n |= getchar() << 16;
      peeked = n < 0x20000 ? cpu.wram[n] : 0;
      break;
    case 'P': answer(true); continue;
    case 'Q': jot(true); return 0;
    default: ok = false;
    }
    answer(false);
  }
  jot(true);                                 /* whoever was at the other end has gone, but the game isn't lost */
  return 0;
}
