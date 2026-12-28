"""Hero names: internal id ("nevermore") -> display name ("Shadow Fiend").

Pure text tables, nothing is read from the game. (Versions up to the first 1.2.18 draft also read portraits
from the game's files; that was removed: the app touches nothing in Dota's folder except its own GSI cfg file.)
"""
from __future__ import annotations

import re

HERO_IDS = frozenset((
    "abaddon abyssal_underlord alchemist ancient_apparition antimage arc_warden axe bane batrider beastmaster bex "
    "bloodseeker bounty_hunter brewmaster bristleback broodmother centaur chaos_knight chen clinkz crystal_maiden "
    "dark_seer dark_willow dawnbreaker dazzle death_prophet disruptor doom_bringer dragon_knight drow_ranger "
    "earth_spirit earthshaker elder_titan ember_spirit enchantress enigma faceless_void furion grimstroke "
    "gyrocopter hoodwink huskar invoker jakiro juggernaut keeper_of_the_light kez kunkka largo legion_commander "
    "leshrac lich life_stealer lina lion lone_druid luna lycan magnataur marci mars medusa meepo mirana "
    "monkey_king morphling muerta naga_siren necrolyte nevermore night_stalker nyx_assassin obsidian_destroyer "
    "ogre_magi omniknight oracle pangolier phantom_assassin phantom_lancer phoenix primal_beast puck pudge pugna "
    "queenofpain rattletrap razor riki ringmaster rubick sand_king shadow_demon shadow_shaman shredder silencer "
    "skeleton_king skywrath_mage slardar slark snapfire sniper spectre spirit_breaker storm_spirit sven techies "
    "templar_assassin terrorblade tidehunter tinker tiny treant troll_warlord tusk undying ursa vengefulspirit "
    "venomancer viper visage void_spirit warlock weaver windrunner winter_wyvern wisp witch_doctor zuus"
).split())

# internal names that are not the hero's name with capitals
_DISPLAY = {
    "bex": "Bex & Bogg",
    "abyssal_underlord": "Underlord", "antimage": "Anti-Mage", "centaur": "Centaur Warrunner",
    "doom_bringer": "Doom", "furion": "Nature's Prophet", "life_stealer": "Lifestealer", "magnataur": "Magnus",
    "necrolyte": "Necrophos", "nevermore": "Shadow Fiend", "obsidian_destroyer": "Outworld Destroyer",
    "queenofpain": "Queen of Pain", "rattletrap": "Clockwerk", "shredder": "Timbersaw",
    "skeleton_king": "Wraith King", "treant": "Treant Protector", "vengefulspirit": "Vengeful Spirit",
    "windrunner": "Windranger", "wisp": "Io", "zuus": "Zeus",
}
_LONGEST_FIRST = sorted(HERO_IDS, key=len, reverse=True)


def base_hero(hero_id: str) -> str:
    """The hero a portrait name belongs to: persona and event variants ("pudge_persona1") count as the hero."""
    name = str(hero_id or "").strip().lower().removeprefix("npc_dota_hero_")
    if name in HERO_IDS:
        return name
    for known in _LONGEST_FIRST:
        if name.startswith(known + "_"):
            return known
    return re.sub(r"_persona\d*$", "", name)


def hero_display(hero_id: str) -> str:
    """'nevermore' -> 'Shadow Fiend'. A hero newer than this list gets its internal name with capitals."""
    hero = base_hero(hero_id)
    if not hero:
        return ""
    if hero in _DISPLAY:
        return _DISPLAY[hero]
    words = hero.split("_")
    return " ".join(w if i and w in ("of", "the") else w.capitalize() for i, w in enumerate(words))
