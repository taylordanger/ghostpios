//GhostPiOS: the Super Game Boy, taken out. Game Boo plays those cartridges.
struct ICD : Thread {
  auto pathID() const -> uint { return 0; }
  auto load() -> bool { return false; }
  auto save() -> void {}
  auto unload() -> void {}
  auto power(bool reset = false) -> void {}
  auto readIO(uint addr, uint8 data) -> uint8 { return data; }
  auto writeIO(uint addr, uint8 data) -> void {}
  auto serialize(serializer&) -> void {}

  Emulator::Cheat cheats;
  uint Revision = 0;
  uint Frequency = 0;
};

extern ICD icd;
