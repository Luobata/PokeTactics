# vendor/pokewalk — PokeWalk 的 fork

PokeTactics 原先从兄弟目录 `../ESP32-PokemonGo`（PokeWalk，<https://github.com/Luobata/ESP32-PokemonGo>）读取下列文件。
现在它们按原相对路径 fork 在这里，仓库可以独立克隆、运行、测试和重新提取数据。

| 文件 | 用途 |
|---|---|
| `assets/gen1_front.bin`、`palettes.bin`、`font16.bin` | 经典 / 设备渲染器的第一世代正面精灵、调色板、16px 字库（`tools/mockups/decoders.py`） |
| `assets/pokemon_art_sources.json` | 精灵来源记录（`tools/mockups/art_manifest.py`） |
| `assets/moves.bin`、`firmware/main/combat_gen2_stats.h`、`data/pokemon_moves/*.json`、`data/pokemon_names/gs_legacy.json` | `tools/extract_from_pokewalk.py` 重新生成 `data/`（重新生成结果与仓库里的 `data/` 逐字节相同） |
| `firmware/main/music_assets.h`、`sim/audio.py` | `tools/audio/bgm_prototype.py` 的音序与音效合成 |

- 来源提交与每个文件的 sha256：`SOURCE.json`。
- **不要在这里直接改文件**：上游改好后运行 `python3 tools/sync_pokewalk.py --from <ESP32-PokemonGo 检出>` 重新同步；
  `python3 tools/sync_pokewalk.py --check` 校验 fork 与 `SOURCE.json` 一致（`tests/test_vendor_pokewalk.py` 也会检查）。
- 精灵、字库等素材的归属与原仓库相同（见 `assets/pokemon_art_sources.json` 与 docs/16）；本目录只是原样复制，不改变授权状态。
