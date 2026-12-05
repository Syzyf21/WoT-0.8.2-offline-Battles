# World of Tanks 0.8.2 — Offline Battles

Play full 15v15 battles against tactical AI bots with the complete 0.8.2 garage, offline on your own PC, with no internet connection or server needed.

Based on [fr3asikx/WoT-0.8.2-offline-Battles](https://github.com/fr3asikx/WoT-0.8.2-offline-Battles) (Offline Battles 2.0 / 2.1 beta). This update fixes the garage economy, crews, medals and service record so they work like the real 0.8.2 servers.

**Download:** get the latest `res_mods` zip from the [Releases](../../releases) page. The repository itself is source code.

## Installation

1. Get a clean **World of Tanks 0.8.2** client ([wot-offline.com](https://dl.wot-offline.com/World-of-tanks-pre1.0/0.8.02)).
2. Download the release zip and extract it into your game's `res_mods` folder.
3. Run `WorldOfTanks.exe`, enter any nickname and click **Login**.
4. Use the buttons next to **Battle!** to pick a map, mode and team size.

Your profiles and saves are kept in `<game folder>/offhangar_user/`, outside `res_mods`, so updating the mod never touches them.

## Features

- **Offline garage and progression:** buy, sell and research vehicles from all 6 nations, fit modules, equipment, consumables and camouflage, and keep everything in persistent local profiles.
- **Map and team selection:** all 33 classic maps, Standard / Assault / Encounter, team sizes from 15×15 to 1×1.
- **Tactical bot AI:** bots spread out by class, are aware of reloads, peek from cover, angle their hulls and defend the base.
- **Native bot physics:** every bot runs on the same physics as the player's vehicle.
- **Prebaked navigation** for all 33 maps.
- **Battle replays:** every battle saves a standard `.wotreplay`.
- **RU / EN** language, picked automatically from the game client.

## What's new in this fork

**Economy**
- Premium Account works. It shows in the garage and gives +50% XP and credits; it used to be granted to everyone for free.
- Ammo resupply is charged at real shop prices.
- Auto-resupply and auto-equip follow the per-vehicle toggles. Fired shells and used consumables are taken out of the tank and refilled only when the toggle is on.
- The Maintenance window and the consumable slots charge for what you buy, using shells and consumables from the depot first.

**XP and crews**
- The XP formula has been reworked: XP now comes mostly from damage and kills instead of large flat bonuses.
- The daily first-victory ×2 bonus works for every vehicle, including the ×2 marker in the garage carousel.
- Crews earn battle XP. Accelerated crew training works for elite vehicles.
- New skills need 100% main role and must be trained with battle XP. Retraining costs the real 0.8.2 prices: 50% of skill XP kept for free, 75% for 20,000 credits, 100% for 200 gold.

**Battles**
- If you leave a battle early, your tank stays in it, locked as "in battle", until the battle ends. The rest of the battle is estimated from what each team has left, and results and rewards arrive only then, as on the real servers. A tank left alive counts as destroyed.
- Aiming: a small mouse movement no longer resets your aim completely. Turret speed is measured over 0.1 s, as in the stock client.
- Medals use the real 0.8.2 medal list and award conditions. Before, players received unrelated medals such as Carius for things they never did.

**Service Record**
- The Service Record works: totals, per-vehicle statistics, mark of mastery, medals and Battle Hero awards.

## Configuration

Settings are in `res_mods/0.8.2/scripts/client/gui/mods/offhangar/config_defaults.json`. To keep your own settings across updates, put the options you change in `<game folder>/offhangar_user/config.json`, which overrides the defaults. Restart the game after changing anything.

| Option | Default | Effect |
|---|---|---|
| `xp_multiplier` | `1.0` | Scales battle XP, and with it free XP and crew XP. |
| `credits_multiplier` | `1.0` | Scales battle credits. Repair and ammo costs are not affected. |
| `daily_xp_factor` | `2` | First-victory-of-the-day XP multiplier. |
| `daily_xp_reset_hour` | `4` | Local hour at which the daily bonus resets. |
| `deferred_battle_end` | `true` | `true`: leaving a battle locks the tank until the battle ends. `false`: leaving ends the battle at once. |
| `win_gold_reward` | `50` | Gold awarded for each victory. |

## Repository layout

| Repository | Installed to (`res_mods/0.8.2/scripts/client/…`) |
|---|---|
| `offhangar/` | `gui/mods/offhangar/` |
| `client_bootstrap/CameraNode.py`, `OfflineEntity.py` | `CameraNode.py`, `OfflineEntity.py` |
| `client_bootstrap/gui/mods/mod_offhangar.py` | `gui/mods/mod_offhangar.py` |
| `src_c/` | C source of the native modules (`offh_mt.pyd`) |

The game loads the mod through `CameraNode.py`, which imports every `gui/mods/mod_*.py` at startup.

## Credits

**`kistoprav`**: creator and developer of Offline Battles 2.0.
**[`fr3asikx`](https://github.com/fr3asikx/WoT-0.8.2-offline-Battles)**: creator of the WoT-0.8.2-offline-Battles repository and lead developer of the 0.8.2 offline mod.
**`Syzyf21`**: economy, crew, medal and service record fixes in this update.
**[`pengw0048`](https://github.com/pengw0048/wot-offline-battles)**: research on bot physics and navigation.
**`Sudo` & `Arrofur`** (OFFHANGAR 2.0) and **`FireToG`** (0.9.3 Offline Mod): help, code and testing.
**CBT testers:** `KorbenDallas`, `AnatoliKarpov`, `Brigadier`. Thanks also to the **[WoT Offline Center](https://wot-offline.global/)** community.
**[SigmaTel71](https://github.com/SigmaTel71/mod_offhangar_legacy)**, **`DrWeb7_1`**, **`goofy67`**: the original `mod_offhangar_legacy` foundation.

## License and disclaimer

Licensed under **GPLv3** (see [LICENSE](LICENSE)). Includes code from [mod_offhangar_legacy](https://github.com/SigmaTel71/mod_offhangar_legacy) by SigmaTel71.

This is a non-commercial modification of the classic World of Tanks 0.8.2 client, made for educational and research purposes. The repository contains only mod scripts and no game executables or protected game assets. "World of Tanks" and all game assets belong to Wargaming.net and/or Lesta Games.