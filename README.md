# HOMELAB 3AM

**English** | [简体中文](README.zh-CN.md)

> *"Codename 3AM, shift 01:00 → 06:00. It is 1:00 AM. You just want to sleep. Your server rack strongly disagrees."*

A zero-dependency Python terminal survival game built with only the standard library (`curses` + rock-solid ASCII box drawing). Keep 6 increasingly chaotic homelab services alive from **01:00** to **06:00** sunrise without losing your sanity or passing out on your keyboard.

## Quick Start

Requires Python 3.10+ (Linux / macOS terminal, no `pip install` needed):

```bash
python3 homelab_3am.py
```

Just want a quick outage excuse for tonight?

```bash
python3 homelab_3am.py --excuse
```

## Gameplay & Controls

Every incident displays a recommended strategy hint (**`[宜F]`** Debug / **`[宜R]`** Reboot / **`[宜D]`** Blame DNS). Wrong choices can still fix alive nodes, at the cost of extra time, tech debt, or splash damage. **Nodes at `0% HP` (`DEAD`) can ONLY be revived with `R`.**

| Key | Action | Effect & Tradeoff |
| :--- | :--- | :--- |
| `1`-`6` / `↑↓` / `j`/`k` | Select Rack Node | Switch between `DNS`, `DOCKER`, `PROXY`, `NAS`, `SSL`, and `UPS` |
| `F` | **Debug Logs (~2s)** | Clean root-cause fix (`-10` Tech Debt), but locks you in for 2–3s while other fires keep draining HP (press `X` to abort) |
| `R` | **Reboot / Revive** | **Only way to revive `DEAD` nodes**; fastest clean fix for reboot-friendly outages; leaves `+6` Tech Debt on config bugs; `24%` chance to splash `-16% HP` onto a neighbor |
| `G` | **Quick Hack (`chmod 777`)** | Instant fire suppression & huge heal, but adds `+24` Tech Debt — hitting `100%` triggers a **Tech Debt Boomerang** that ignites 3 nodes at once |
| `D` | **Blame DNS** | Instant crit fix when `[1] DNS` is alive and broken; otherwise `20%` miracle fix / `80%` DNS retaliates (`-18% HP`) |
| `C` | **Iced Americano** | Drops sleepiness, but chaining cups stacks heart rate (`BPM > 165` causes **real shaky slip-keys**) and triggers a **caffeine crash** (`2.4%/s` sleep rebound) |
| `S` | **StackOverflow 2014 Gacha** | Paste an ancient one-liner: full-rack heal, Matrix code rain, dancing cyber-cat, deprecated error, or a mystery `totally-not-miner` process |
| `P` | **Pet Cat** | Shoo the stray cyber-cat off your keyboard; ignoring it causes forced node switches, aborted debugs, or brand-new incidents |
| `X` | **Abort Debug** | Drop your current stack trace immediately to handle an urgent fire |
| `Y` / `N` | **2 AM Temptation** | Live prompt (no pause): *"Migrate everything to NixOS right now?"* — accept for `2x` score for 16s at the cost of 2 instant fires |
| `Q` | Early Clock-Out | Opens the SRE Postmortem report before exiting |

## Highlights

- **Escalating Late-Night Pacing**: Occasional double alerts after `04:00`, plus a **`05:00` Dawn Surge** climax before sunrise.
- **42 Hand-Crafted Incidents**: 7 unique alerts per node with per-run deduplication so the same joke doesn't repeat back-to-back.
- **Dynamic SRE Postmortem**: Computes real **Rack Health** & **Green Rate**, assigns an **Ops Persona** based on your actual keypresses, and generates tailored Root Cause & Action Items.
- **Web Edition**: Also playable as a Swiss-minimalist Easter egg at [space.paff.dev/3am/](https://space.paff.dev/3am/) (EN / 中文 / 日本語).

## License

MIT
