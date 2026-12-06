"""PokeTactics snapshot codec. Storage/backup policy lives in esp32_runtime.

Schema 1 records owned accounting explicitly: the same species can be bought,
merged or stone-evolved with different sources and investment. Loading never
calls begin_round, decide, roll or combat: income/rewards cannot be replayed.
"""
import base64
import binascii
import copy
import hashlib
import json
import math
import re
import zlib
from collections import Counter
from pathlib import Path
from esp32_runtime import UnsupportedVersionError

ROOT = Path(__file__).resolve().parents[2]
COMMON = ("gold", "hp", "level", "xp", "streak", "alive", "rank", "last_damage",
          "combines", "stone_used", "item_drops")
BOT_STATS = ("gold_curve", "pop_curve", "synergy_curve", "synergy_formed_round",
             "synergy_formed_type", "refreshes", "item_crafts", "item_equips",
             "stone_triggers", "craft_stats")
LEGACY_BASE_FINGERPRINT = '2f9426505cad1addbab7b5db1e9f5a673a72ec0937a1ed4cf916926c04d015ad'
LEGACY_TACTICS_FINGERPRINT = 'f05ad20bf84e27917c269487469914f042cc03bde53176a2c4b845b092bb343c'
LEGACY_ABILITIES_FINGERPRINT = 'b39cb3c1756b71d4a26a1f79b613683ee6852bdad66709fc1cd1138d66cde23f'
LEGACY_COUNTER_PACING_FINGERPRINT = '2a469a66cce17970c78393f495305f55cb52c6a92e2264a164e6861095ac5fbb'
PRE_ARENA_FINGERPRINT = '6e763935b92f008c231a81a7b5742c0db2062d7ef42bc43f34cbf8f479d994da'
TWO_ROW_ARENA_FINGERPRINT = '3ec245248bf2a189a298cc195136acf8916fc98c73bbc932e9c486dd683fb68c'
PRE_NATIVE_SKILLS_FINGERPRINT = '42b5fca83d6fc77617522abe1eae8b85f4e0b88d7d9f45d925db0c8c7ad273a0'
# Exact first native build, before the lethal Shadow Siphon transfer fix.
# The schema and inventory/loot records are identical to the current build.
NATIVE_SKILLS_INITIAL_FINGERPRINT = '5e47e4575d043cc72be0560b77992171b44c8f53aed2ad496f6e1f01879c0c30'
# Last native-skill build before arena combination equipment and augments.
# Existing choices, rewards and resources remain committed on upgrade.
PRE_COMBINATIONS_FINGERPRINT = '2215e899fa6f75dbd3a3b7254fb648bc4de3913052bbdf23d6d370c7bb3e6243'
# Verified eighteen-species predecessor, including native combinations.
PRE_EXPANSION_FINGERPRINT = 'f55e36be0c93114a15df5975fa6dcd74cc1a401cbfab76c2bddb29cc1c818c03'
# Verified thirty-species predecessor, before supplemental Gen2 data/skills.
PRE_GEN2_FINGERPRINT = '49f76d703092c70ff309f04d33da3017ec9121cf19468684434b73a757321522'
# Verified 48-species build before per-unit combat statistics/history.
PRE_STATISTICS_FINGERPRINT = 'a17c3d6c9e66901a6e6f421873b1150e3b859dc9295f1b1609b4673216a83af7'
# Verified 48-species build with statistics, before native skill identities.
# It has the complete pool/TM ledger and must not use roster-expansion fallback.
PRE_SKILL_IDENTITIES_FINGERPRINT = '14536e0d3642dda0ac35f764c565d580e117cd8c5931732c198c8e68056b7214'
# Verified identity build before shield/cleanse/displacement combo branches.
# Full 48-species inventory, learning ledger and history must remain strict.
PRE_COMBO_BRANCHES_FINGERPRINT = 'ad411eac1e8f64580bdd147f928a69205d6ca7d99327cb46ad0e6d3291aac9a4'
# Verified shield/cleanse/displacement build before attack branch equipment.
# Preserve its complete ledgers and both historical summary shapes verbatim.
PRE_ATTACK_BRANCHES_FINGERPRINT = 'dda7aa66a9a16de3f6901fd484199cbac5f4dedee0a54be638b1e4d382fc134d'
# Verified attack build before arena bonds and milestone component choices.
# New supplies start after loading; committed loot/history must not be replayed.
PRE_ARENA_BONDS_FINGERPRINT = '24e6144376ae728d20e4bb3adecc4e25b25aac6ff0d49b2462243fe30411d8cf'
# Verified bond/supply build before fixed species passives and new equipment.
# Its complete component, pool, teaching and historical ledgers stay strict.
PRE_TRAITS_GEAR_FINGERPRINT = '6fc72304a52e7df57665c33931933063ebd6ca66cc54d983ec97d67112d8122c'
# Verified fixed-trait build before selectable alternatives and arena weather.
# Only live piece snapshots gain an implicit None choice; history stays verbatim.
PRE_ARENA_SYNERGY_FINGERPRINT = '52058d2c7f7a83950ecca4a734e4263481ba62cf0027ec4245abf22a1b4ff2f2'
# Verified selectable-trait build before post-battle attribution (kills/MVP/
# defeat tracking). Its ledgers stay verbatim; old reports simply lack the
# optional kills/mvp annotations and carry no defeat ledger.
PRE_ATTRIBUTION_FINGERPRINT = 'eac762c6145f16df3fa0a591b117ee7f0bd8612e24c14a0c1f6335d691e2400f'
# Verified attribution build before the free augment reroll. Its record layout
# is identical to the current build; only pending augment rows predate the
# rerolled flag and decode as still refreshable.
PRE_AUGMENT_REROLL_FINGERPRINT = 'f3db51a1209f530c3bcd5e94411e985a7a7dd8db372f32bc9a773745907b089c'
# Verified reroll build before growth augments. Its record layout is identical
# to the current build; growth strength derives from the pick milestone index
# and current round, so no growth field ever reaches the save.
PRE_GROWTH_AUGMENTS_FINGERPRINT = '0b4dc46957a61f488afabbff90c66c660777c918bace07f9921f22ca15bb2521'
# Verified growth-augment build before arena challenge/growth unlocks. Its
# record layout is identical to the current build; the additive arena meta
# (unlock snapshot, per-run challenge counters) simply decodes as defaulted.
PRE_ARENA_META_FINGERPRINT = 'e3a685545497d74bd49ab270a89fa6ce71d1e5247b52c358b6de7dd0e44148a0'
# Exact predecessor frozen before the firing-line pathing fix (_step_toward
# reach / _advance retarget). Pure combat-logic change: identical record layout.
PRE_PATHING_FIX_FINGERPRINT = '12f51b9869ed22f26a6a17b3363d80b7cd2b453426c514f049d42691295c9946'
PRE_TECHNIQUE_GROWTH_FINGERPRINT = 'e1abb29b6b80dc488f1dd8c2bbe05c4451e27586745a50a1168d6089a9fb7b7c'
# 技能机成长（次数=星级 + 隐形岩/挑衅/催眠粉）前的 12 机目录：恢复时补零对齐现役目录。
PRE_TECHNIQUE_GROWTH_TECHNIQUES = frozenset({
    'cut', 'surf', 'rest', 'rain_dance', 'sunny_day', 'thunder', 'thunderbolt',
    'ice_beam', 'toxic', 'earthquake', 'roar', 'rapid_spin'})
PRE_SUPPORT_TECHNIQUES_FINGERPRINT = '594c1a8ad9308ee1038ecb167b50019b61265b6f70b5464091c3b558cfebba5e'
# 守住/帮助/治愈铃声三机与触发管线注册表重构前的 15 机目录：恢复时补零对齐现役目录。
PRE_SUPPORT_TECHNIQUES = frozenset({
    'cut', 'surf', 'rest', 'rain_dance', 'sunny_day', 'thunder', 'thunderbolt',
    'ice_beam', 'toxic', 'earthquake', 'roar', 'rapid_spin', 'stealth_rock',
    'taunt', 'sleep_powder'})
# Verified 48-species build before the legendary tier (4/5 费三神鸟与超梦、梦幻)
# and the pool tightening to 20/16/10 (+4费10/5费8). Its record layout is
# identical to the current build; missing legendary stock refills at the new
# cap, and every pre-existing species keeps its old-cap conservation proof
# before remaining stock is recomputed as clamp(new_cap - held, 0, new_cap).
PRE_LEGENDARY_POOL_FINGERPRINT = 'd7c81287aff94d80e653b882b9e938a5acbef613caf51dbd9c26ca91c22f41cf'
PRE_LEGENDARY_POOL_BY_COST = {1: 22, 2: 18, 3: 12}
# Verified 53-species build before the docs/49 rebalance additions (91/93/124/
# 148/198/200/215/227 + 149 入传说档). Caps and record layout are identical to
# the current build: the nine new species refill at the current cap when nobody
# holds them, and every committed species keeps its current-cap conservation.
PRE_FAMILY_FINGERPRINT = '82905d3a65a8abc5ee827a16eb99c28f0f7ac6f416c7afb1b131349cb3aa0211'
PRE_HOENN_FINGERPRINT = '3105c8e3f3386efe16c7b74e519a7b4acb2b770155a607a7e6af7d0d789b4015'
PRE_REBALANCE_FINGERPRINT = '475e78b0bb4edc69f9a9c65dadf18c55dee202edf075ea7fd02bb7f9c110e822'
# Verified families-v2 build immediately before in-match tactical research.
PRE_TACTICAL_RESEARCH_FINGERPRINT = 'fd6a3572ba682a361a6edfb008f5fd4c0e1ae7a13cea85fac94f7fd5285e51ce'
# Verified build immediately before the arena_v2 depth edition and effect bus.
# arena_v1 rules, records and reports are byte-identical (tests/fixtures/arena_golden.json).
PRE_DEPTH_EDITION_FINGERPRINT = 'af779aed8840e44251667f1b1a2329841612be1f2648f04c1b437cfb828e8a8b'
# Verified build with the full research ledger, before deeper member bonds.
PRE_BOND_DEPTH_FINGERPRINT = '771abf263e2c1603af3178e3ac321b43a963123d79b29159257f2ac97bf05638'
# Depth-edition builds from tactical orders (26de0ec) on share this codec; later
# builds only add optional seat counters (awakened, climate_swap) that default to 0.
# Their snapshots load as current: committed reports stay verbatim and the new
# item synergies only act in later battles.
SAME_LAYOUT_DEPTH_FINGERPRINTS = frozenset({
    '30b2775cb67c3dd12cf0dca5d728de4ff114253559af7e1e0d0301ecbb2247f0',  # 26de0ec orders/quests
    '9c5a96343a48b24e9c14ac983070c2acb6323bced95d9a684afe9b6b8a578ee3',  # 429fa96 bot orders
    'c1aace3e1f5d0c35ae37810d8a74aa15aa527cd9a18295d63e30fb4c3c2bf09f',  # ca1fa36 third playtest
    '69cea48feb0456f174289257e12eb7df1ee30cc93b3f31f4e2610aeabea26465',  # 036de08 choice moments
    '18ca7f8970f4dd3161d6b969230aa19bbc280e74834a98cdff4db4ce2c3e51a5',  # 0652ee3 feedback layer
    '3cc45a816f570f518877f556c3355c4cff391f158e8547d75b68bd23e845b8d4',  # 8caaebc mechanic items
    '21e05a7b845ee045ba2990d1a1a06fa3e45e5731c04bc07be927a353a3b24bc6',  # b3ff56c save perf
    '69b917b1fc838da3fe2a51a3ac5d0ac2e70bc38a2acedcfb827b6d17cf2b49b3',  # b2dd5a4 item synergy (awakened counter)
    '3068888c45bee15b00b8becd51f5d303102fbf17f4111f4a7ff297758321a515',  # 6996e7b..d658f73 stage weather (climate_swap counter)
    '7406992680e1c01b4cb9f21b3a643ac42b2a9c0f1317a02857d513ef0748b903',  # c720f4b..2697bc4 item tree / design pages
    'aaf89a85fb9dedfad079cf08f8635d4e57fd3cd014214865f730e372b22065f6',  # c75929a keyword layer (not wired)
    '4e6111c7d0b5fa760e0dbd0149bbc5efec29b569e5a85da4454fb3f15a9bf3c6',  # d273b21 arena_v3 first cut
    'b36e14e3529473551037c79569fabfcad1d4ea620326b4de5aff47837917616e',  # ea7ef77 arena_v3 balance pass
    'cc7d9fad03de87b94f89078c7bab3999dfd654c13f0cd388e7eb4c0a8a9049ce',  # 630f8c0..f6fca9b arena_v3 keyword UI
    'd5311c687d5d11514e320a78243aad9eac4faacc6e205b6ffcd4e3f436b72041',  # 065e791 arena_v3 balance pass 2
    'd58ae32183fde8f01eb1cbd298583365a6f423f3ef670d2b43d11f03cea0b689',  # 3d04fd8 arena_v3 signatures
    '700e533ba4017894e362399645dca9cbd966e13d6c3aaa0f89845a5c02100692',  # 428b908 arena_v3 build plans
    '763f8f2b9bff3d20e0ba01a6405a3c375d5ab51af5450bc10e8341ad62ecd8b2',  # 44647fa tactical dex
    '54fde8c0ca4764e51cab4a413e88b131e62f2d3bc09a32a829e11589cbe94808',  # 5734ad9 arena_v4
    'e9bdd6a7f6d38d9cf67483bb65a44c5477a73de05cd8cbdaa18861c4b43e5f7b',  # 2eaaabf panel reference values
    'fd148ec14618076cd9c81128a9e5916dc24642e03e649fc6a35260cf5051552e',  # dcd309c build engines v1
    '133d088b7492ad6a0293c496f51883ceb31ace0a7af5e15d58239984037b63f6',  # 36a3fe7 bots assemble engines
    '4fddad4f01dcbb443eeb667e5c036e931f430761d222eee47dcb387ddf919e7b',  # b01f2aa engine retune
    'c13b8add9842e67143355188a1a59e792c4026d4e4c53f8bdf385a719b3f8a43',  # 638605b 3★ VFX / pre-positioning
    'ce1c828cf3f6bdb2593efd117417b3700b9e1e523e6ec4b3b150df495822af47',  # 0759481 Scheme 1 positioning preview
    'd2f002ea48e57408f415d4dcd4409e2169986bc44c8745bec77ef583bedf3fa9',  # 5a7f189 Scheme 2 bot formations
    'e16d73411387bcfa0ba6026c86b984b834f8581a24e1bf70c294df61a6bb199c',  # 39f954f keyword templates read params
    '05a01039e7f23d7329690af73ae64ef18e9ba4f45e49810b8db41d1640ee086f',  # 5a3e3b6 reconcile 5 discrepancies + §B constants
})
PRE_SYNERGY_TECHNIQUES = frozenset({'cut', 'surf', 'rest', 'thunderbolt', 'ice_beam',
                                     'toxic', 'earthquake', 'roar', 'rapid_spin'})
# Exact arena catalog from the frozen fixed-trait predecessor. Its fingerprint
# cannot authenticate new items/teaching in live snapshots or committed loot.
PRE_SYNERGY_ITEMS = frozenset({
    'bright_powder', 'choice_band', 'clarity_charm', 'contagion_orb', 'dew_charm',
    'drain_fang', 'focus_lens', 'grounding_cloak', 'healing_needle', 'heart_bell',
    'heavy_boots', 'leftovers', 'lucky_egg', 'metronome', 'pulse_band', 'relay_coil',
    'sash', 'scarf_electric', 'scarf_fire', 'scarf_water', 'storm_chime', 'swift_feather',
    'tide_shell', 'torrent_orb', 'trap_lens', 'ward_bracer', 'weather_stone'})
BATTLE_STAT_FIELDS = ('damage_dealt', 'healing_done', 'self_healing', 'damage_taken', 'shield_absorbed')
REPORT_EFFECT_KEYS = ('effect_version', 'combinations', 'enemy_combinations', 'fields', 'enemy_fields')
COMBINATION_COUNTERS = ('triggers', 'energy', 'shield', 'absorbed', 'charges', 'damage',
                        'damage_absorbed', 'vulnerable', 'spreads', 'tempo_stacks', 'offense_buffs',
                        'healing', 'cleanses', 'statuses', 'mitigated', 'accuracy_saves', 'weakens')
FIELD_COUNTERS = ('triggers', 'damage', 'absorbed', 'avoided', 'cleared')


class UnknownRulesError(UnsupportedVersionError, ValueError):
    """A verified incompatible rule version must not trigger old-bank recovery."""


def _compute_rules_fingerprint():
    digest = hashlib.sha256()
    for path in sorted((ROOT / "sim").glob("*.py")) + sorted((ROOT / "data").glob("*.json")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


# Bind saves to the running rules at process startup. Editing sources while a
# preview server is alive must not label its old simulation as the new rules.
_RUNTIME_RULES_FINGERPRINT = _compute_rules_fingerprint()


def rules_fingerprint():
    return _RUNTIME_RULES_FINGERPRINT


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"存档字段 {label} 超出范围")
    return value


def sequence(value, maximum, label):
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError(f"存档字段 {label} 列表无效")
    return value


def owned_record(owned, evolution_choices=False, arena=False, depth=False):
    record = {"species": owned.piece.species_id, "item": owned.item,
            "uid": owned.uid, "technique": owned.technique,
            "sources": list(owned.sources), "invested": owned.invested}
    if depth:
        record['depth'] = {'mods': list(getattr(owned, 'skill_mods', None) or []),
                           'core': bool(getattr(owned, 'is_core', False)),
                           'extra_item': getattr(owned, 'extra_item', None)}
    if evolution_choices:
        record['evolution_locked'] = owned.evolution_locked
    trait_key = getattr(owned, 'arena_trait', None)
    if arena:
        import arena_traits
        trait_key = arena_traits.validate_choice(owned.piece.species_id, trait_key)
        record['star'] = owned.piece.star
        if hasattr(owned.piece, 'family_id'):
            record['family'] = owned.piece.family_id
            record['branch'] = owned.piece.branch_id
        record['arena_trait'] = trait_key
    elif trait_key is not None:
        raise ValueError('非竞技棋子不能包含竞技特性选择')
    return record


def comp_record(comp, arena=False):
    records = []
    for value in comp:
        p, item = value if isinstance(value, tuple) else (value, None)
        row = {"species": p.species_id, "item": item}
        trait_key = getattr(p, 'arena_trait_key', None)
        if arena:
            import arena_traits
            trait_key = arena_traits.validate_choice(p.species_id, trait_key)
            row['star'] = getattr(p, 'star', 1)
            if hasattr(p, 'family_id'):
                row['family'], row['branch'] = p.family_id, p.branch_id
            row['arena_trait'] = trait_key
        elif trait_key is not None:
            raise ValueError('非竞技阵容不能包含竞技特性选择')
        records.append(row)
    return records


class SessionCodec:
    game_id = "poketactics"
    schema_version = 5

    def encode(self, state):
        import tactics
        choices = tactics.evolution_choices_enabled(state.ruleset)
        is_arena = tactics.is_arena(state.ruleset)
        is_depth = tactics.is_depth(state.ruleset)
        state.ensure_unit_ids()
        seats = []
        for seat in state.seats:
            data = {key: getattr(seat, key) for key in COMMON}
            data.update({"seat": seat.seat, "shop": list(seat.shop.slots),
                         "board": [owned_record(o, choices, is_arena, is_depth) for o in seat.board],
                         "bench": [owned_record(o, choices, is_arena, is_depth) for o in seat.bench],
                         "components": dict(seat.inventory.components),
                         "finished": list(seat.inventory.finished),
                         "techniques": dict(seat.inventory.techniques),
                         "last_opponent": getattr(getattr(seat, "_last_opp", None), "seat", None)})
            if seat.seat == 0:
                data.update({"grid": [[r, c, owned_record(seat.grid[(r, c)], choices, is_arena, is_depth)]
                                      for r, c in sorted(seat.grid)],
                             "refresh_j": seat.refresh_j, "shop_locked": seat.shop_locked})
            else:
                data.update({"ability": seat.ability, "personality": seat.pers_key,
                             "target_types": list(seat.target_types),
                             "stats": {key: copy.deepcopy(getattr(seat, key)) for key in BOT_STATS}})
            if is_depth:
                import arena_session
                data['depth'] = arena_session.copy_state(seat)
            seats.append(data)
        meta = state.last_battle
        summary = ({key: copy.deepcopy(meta[key]) for key in
                    ("winner", "survivors", "duration", "round", "pve", "ghost", "opp_name", "statistics", *REPORT_EFFECT_KEYS) if key in meta}
                   if meta else None)
        if summary is not None:
            summary.setdefault('opp_name', (state.opp_view or {}).get('name', '对手'))
            summary.setdefault('statistics', None)
        history = copy.deepcopy(state.battle_history)
        if summary is not None and not history:
            history.append({
                'round': summary.get('round', state.round_no), 'winner': summary['winner'],
                'duration': summary.get('duration', 0), 'pve': summary.get('pve', False),
                'ghost': summary.get('ghost', False), 'opp_name': summary['opp_name'],
                'statistics': copy.deepcopy(summary['statistics']),
                **({key: copy.deepcopy(summary[key]) for key in REPORT_EFFECT_KEYS}
                   if summary.get('effect_version') == 1 else {}),
            })
        summary = self._pack_report(summary) if summary is not None else None
        history = [self._pack_report(row) for row in history]
        payload = {"rules": rules_fingerprint(), "seed": state.seed, "round": state.round_no,
                "ruleset": state.ruleset, "tactical": copy.deepcopy(state.tactical),
                "rewards": copy.deepcopy(state.rewards),
                "next_unit_id": state.next_unit_id,
                "expedition_state": {"run_id": state.run_id, "loadout": state.expedition,
                                     "discoveries": state.discoveries},
                "phase": state.phase, "seats": seats,
                "pool": {str(k): v for k, v in state.pool.remaining.items()},
                "pairs": [[a.seat, b.seat] for a, b in state.pairs] if state.pairs is not None else None,
                "ghost_seat": getattr(state.ghost_seat, "seat", None),
                "ghost_source": getattr(state.ghost_src, "seat", None),
                "opponent_comp": comp_record(state.opponent_comp, is_arena) if state.opponent_comp is not None else None,
                "opponent_learned": state.opponent_learned,
                "opponent_tactics": copy.deepcopy(state.opponent_tactics),
                "log": list(state.log), "last_battle": summary,
                "battle_history": history,
                "player_battles": state.player_battles, "player_frames_total": state.player_frames_total,
                "eliminated_round": state.eliminated_round,
                "final_team": [{"species": o["sid"], "item": o.get("item"),
                                **({'star': o['star']} if is_arena else {}),
                                **({'family': o['family']['id'], 'branch': o['family']['branch']}
                                   if is_arena and o.get('family') else {}),
                                "technique": (o.get('technique') or {}).get('id')}
                               for o in state.final_team] if state.final_team is not None else None}
        if state.is_family:
            payload['arena_pool'] = state.arena_pool
        if is_arena:
            payload['arena'] = {
                'pending': [{"id": row['id'], "round": row['round'],
                             "options": [o['id'] for o in row['options']],
                             "rerolled": bool(row.get('rerolled', False))}
                            for row in state.arena_augments_pending],
                'selected': [[a['id'] if isinstance(a, dict) else a
                              for a in seat.arena_augments_selected] for seat in state.seats],
                'loot': copy.deepcopy(state.arena_loot),
                'loot_start': state.arena_loot_start,
                'component_choices': copy.deepcopy(state.arena_component_choices),
                'component_choice_start': state.arena_component_choice_start,
                'research': copy.deepcopy(state.arena_research),
                'meta': {'unlocks': {'augments': list(state.arena_unlocks['augments']),
                                     'traits': list(state.arena_unlocks['traits'])},
                         'run': copy.deepcopy(state.arena_run),
                         'new_challenges': list(state.arena_new_challenges)},
            }
            if is_depth:
                payload['arena']['draft'] = copy.deepcopy(state.arena_draft)
                if getattr(state, 'opponent_formation', None) is not None:
                    payload['arena']['opponent_formation'] = state.opponent_formation
        if is_arena and state.scouting_history is not None:
            scout = copy.deepcopy(state.scouting_history)
            scout['seats'] = [[self._pack_report(row, compact_statistics=True) for row in rows]
                              for rows in scout['seats']]
            payload['scouting_history'] = scout
        if is_arena:
            payload['damage_taken_by'] = copy.deepcopy(state.damage_taken_by)
            payload['last_defeat'] = copy.deepcopy(state.last_defeat)
        # Normalize tuple-based metric curves and integer-keyed survivor maps;
        # the shared runtime deliberately accepts strict, portable JSON only.
        return json.loads(json.dumps(payload, ensure_ascii=False, allow_nan=False))

    def decode(self, payload, schema_version):
        if type(schema_version) is not int or schema_version not in (1, 2, 3, 4, 5):
            raise ValueError("不支持的 PokeTactics 存档版本")
        if schema_version >= 2 and "expedition_state" not in payload:
            raise ValueError("远征存档缺少永久对局编号")
        try:
            return self._decode(payload, schema_version)
        except (KeyError, TypeError, AttributeError, IndexError) as exc:
            raise ValueError("存档结构不完整或字段类型错误") from exc

    def _decode(self, data, schema_version):
        import demo
        import techniques
        import tactics
        from bots import PERSONALITIES
        try:
            ruleset = tactics.validate_ruleset(data['ruleset']) if schema_version >= 4 else tactics.BASE_RULESET
        except ValueError as exc:
            raise UnknownRulesError('无法识别此存档的规则版本；需要对应版本继续，原存档未修改') from exc
        if schema_version < 4 and data.get('ruleset', tactics.BASE_RULESET) != tactics.BASE_RULESET:
            raise UnknownRulesError('旧存档版本不能包含新战术规则')
        fingerprint = data.get('rules')
        current_fingerprint = rules_fingerprint()
        loaded_fingerprint = fingerprint
        if fingerprint == PRE_DEPTH_EDITION_FINGERPRINT:
            # Identical arena_v1 layout and results; the depth edition did not exist yet.
            if tactics.is_depth(ruleset):
                raise ValueError('旧版存档不能包含深度竞技规则')
            fingerprint = loaded_fingerprint = current_fingerprint
        if fingerprint in SAME_LAYOUT_DEPTH_FINGERPRINTS:
            fingerprint = loaded_fingerprint = current_fingerprint
        allow_depth_bonds = loaded_fingerprint == current_fingerprint
        if fingerprint == PRE_BOND_DEPTH_FINGERPRINT:
            # Same pool, inventory and research schema; only future combats
            # use the new bonds. Keep every already committed battle unchanged.
            fingerprint = current_fingerprint
        # Exact predecessor retains its species shop and all committed ledgers.
        if fingerprint == PRE_FAMILY_FINGERPRINT:
            if data.get('arena_pool', 'species_v1') != 'species_v1':
                raise ValueError('旧存档不能伪造家族卡池')
            fingerprint = current_fingerprint
        if fingerprint == PRE_HOENN_FINGERPRINT:
            if data.get('arena_pool', 'species_v1') not in ('species_v1', 'families_v1'):
                raise ValueError('旧存档不能声明尚未开放的家族卡池')
            fingerprint = current_fingerprint
        supported = {current_fingerprint, TWO_ROW_ARENA_FINGERPRINT,
                     PRE_NATIVE_SKILLS_FINGERPRINT, NATIVE_SKILLS_INITIAL_FINGERPRINT,
                     PRE_COMBINATIONS_FINGERPRINT, PRE_EXPANSION_FINGERPRINT,
                     PRE_GEN2_FINGERPRINT, PRE_STATISTICS_FINGERPRINT,
                     PRE_SKILL_IDENTITIES_FINGERPRINT, PRE_COMBO_BRANCHES_FINGERPRINT,
                     PRE_ATTACK_BRANCHES_FINGERPRINT, PRE_ARENA_BONDS_FINGERPRINT,
                     PRE_TRAITS_GEAR_FINGERPRINT, PRE_ARENA_SYNERGY_FINGERPRINT,
                     PRE_ATTRIBUTION_FINGERPRINT, PRE_AUGMENT_REROLL_FINGERPRINT,
                     PRE_GROWTH_AUGMENTS_FINGERPRINT, PRE_ARENA_META_FINGERPRINT,
                     PRE_PATHING_FIX_FINGERPRINT, PRE_TECHNIQUE_GROWTH_FINGERPRINT,
                     PRE_SUPPORT_TECHNIQUES_FINGERPRINT, PRE_LEGENDARY_POOL_FINGERPRINT,
                     PRE_REBALANCE_FINGERPRINT,
                     PRE_TACTICAL_RESEARCH_FINGERPRINT}
        if ruleset == tactics.BASE_RULESET:
            supported.add(LEGACY_BASE_FINGERPRINT)
        if ruleset in (tactics.BASE_RULESET, tactics.TACTICS_RULESET):
            supported.add(LEGACY_TACTICS_FINGERPRINT)
        if ruleset in (tactics.BASE_RULESET, tactics.TACTICS_RULESET, tactics.ABILITIES_RULESET):
            supported.add(LEGACY_ABILITIES_FINGERPRINT)
        choices = tactics.evolution_choices_enabled(ruleset)
        is_arena = tactics.is_arena(ruleset)
        is_depth = tactics.is_depth(ruleset)
        pre_synergy_arena = is_arena and fingerprint == PRE_ARENA_SYNERGY_FINGERPRINT
        # The reroll and growth predecessors share the exact current record
        # layout; every current-format gate below accepts them. Only pending
        # augment rows of the reroll predecessor differ (no rerolled flag),
        # handled in _decode_arena. Growth strength is derived, never stored.
        current_layout = fingerprint in (current_fingerprint, PRE_AUGMENT_REROLL_FINGERPRINT,
                                         PRE_GROWTH_AUGMENTS_FINGERPRINT,
                                         PRE_ARENA_META_FINGERPRINT, PRE_PATHING_FIX_FINGERPRINT,
                                         PRE_TECHNIQUE_GROWTH_FINGERPRINT,
                                         PRE_SUPPORT_TECHNIQUES_FINGERPRINT,
                                         PRE_LEGENDARY_POOL_FINGERPRINT,
                                         PRE_REBALANCE_FINGERPRINT,
                                         PRE_TACTICAL_RESEARCH_FINGERPRINT)
        migrating_arena = is_arena and fingerprint == TWO_ROW_ARENA_FINGERPRINT
        migrating_expansion = (is_arena and fingerprint in supported
                               and fingerprint not in (current_fingerprint, PRE_STATISTICS_FINGERPRINT,
                                                       PRE_SKILL_IDENTITIES_FINGERPRINT, PRE_COMBO_BRANCHES_FINGERPRINT,
                                                       PRE_ATTACK_BRANCHES_FINGERPRINT, PRE_ARENA_BONDS_FINGERPRINT,
                                                       PRE_TRAITS_GEAR_FINGERPRINT, PRE_ARENA_SYNERGY_FINGERPRINT,
                                                       PRE_ATTRIBUTION_FINGERPRINT, PRE_AUGMENT_REROLL_FINGERPRINT,
                                                       PRE_GROWTH_AUGMENTS_FINGERPRINT, PRE_ARENA_META_FINGERPRINT,
                                                       PRE_PATHING_FIX_FINGERPRINT,
                                                       PRE_TECHNIQUE_GROWTH_FINGERPRINT,
                                                       PRE_SUPPORT_TECHNIQUES_FINGERPRINT,
                                                       PRE_LEGENDARY_POOL_FINGERPRINT,
                                                       PRE_REBALANCE_FINGERPRINT,
                                                       PRE_TACTICAL_RESEARCH_FINGERPRINT))
        if not is_arena:
            supported.add(PRE_ARENA_FINGERPRINT)
        if not choices and not is_arena:
            supported.add(LEGACY_COUNTER_PACING_FINGERPRINT)
        if fingerprint not in supported:
            raise UnknownRulesError('无法识别此存档的规则指纹；需要对应版本继续，原存档未修改')
        state = demo.Session(integer(data["seed"], -(2 ** 63), 2 ** 63 - 1, "seed"), ruleset=ruleset,
                             arena_pool=data.get("arena_pool", "species_v1"))
        state.round_no = integer(data["round"], 1, demo.MAX_ROUNDS, "round")
        if data["phase"] not in ("prep", "battle", "over"):
            raise ValueError("无效的对局阶段")
        state.phase = data["phase"]
        held = Counter()
        unit_ids = set()

        def trait_choice(record, sid, live=True):
            if not is_arena or not live:
                if 'arena_trait' in record:
                    raise ValueError('非竞技或历史展示记录不能包含竞技特性选择')
                return None
            if not current_layout:
                if 'arena_trait' in record:
                    raise ValueError('旧版存档不能伪造竞技特性选择')
                return None
            if 'arena_trait' not in record:
                raise ValueError('当前竞技棋子缺少特性选择记录')
            key = record['arena_trait']
            if key is not None and not isinstance(key, str):
                raise ValueError('竞技特性选择类型无效')
            import arena_traits
            return arena_traits.validate_choice(sid, key)

        def learning(sid, key):
            if pre_synergy_arena and key is not None:
                if key not in PRE_SYNERGY_TECHNIQUES:
                    raise ValueError('旧版竞技教学包含新增技能机')
                # This exact predecessor used the type policy, before the
                # mixed attacker's explicit original-move coverage was added.
                if sid == 34 and key in ('thunderbolt', 'ice_beam'):
                    raise ValueError('旧版尼多王不能包含新增相容教学')
            return techniques.validate_learning(sid, key, ruleset=ruleset)

        def piece(record, owned=True, live_choice=True):
            sid = integer(record["species"], 1, 65535, "species")
            if sid not in state.templates:
                raise ValueError("存档包含当前版本不支持的棋子")
            item = record["item"]
            if item is not None and (item not in demo.items_mod.catalog(ruleset)
                                         or pre_synergy_arena and item not in PRE_SYNERGY_ITEMS):
                raise ValueError("未知装备")
            template = state.templates[sid]
            selected_trait = trait_choice(record, sid, live_choice)
            if is_arena:
                star = integer(record.get('star'), 1, 3, 'star')
                if state.is_family:
                    import arena_families as families
                    fid = record.get('family')
                    if fid is None and not owned and sid in demo.arena_mod.ROSTER:
                        template = demo.arena_mod.build_templates()[sid]
                    else:
                        if type(fid) is not int or fid != families.SPECIES_FAMILY[sid]:
                            raise ValueError('棋子家族身份无效')
                        branch = record.get('branch')
                        if branch is not None and type(branch) is not int:
                            raise ValueError('进化分支无效')
                        if star > 1 and branch is None:
                            raise ValueError('进化形态缺少分支')
                        template = families.make_piece(fid, star, branch)
                        if template.species_id != sid:
                            raise ValueError('培养档与进化形态不一致')
                elif 'family' in record or 'branch' in record:
                    raise ValueError('旧卡池不能包含家族记录')
                template = copy.copy(template)
                template.star = star
                template.shiny = star == 3
                template.arena_trait_key = selected_trait
            elif 'star' in record:
                raise ValueError('旧规则不能包含竞技升星记录')
            if not owned:
                return (template, item) if item else template
            sources = sequence(record["sources"], 128, "sources")
            source_id = getattr(template, 'family_id', sid)
            if not sources or source_id not in sources:
                raise ValueError("棋子来源账本缺失")
            for source in sources:
                if type(source) is not int or source not in state.templates:
                    raise ValueError("棋子来源账本无效")
            if is_arena and (len(sources) != 3 ** (star - 1) or any(source != source_id for source in sources)):
                raise ValueError('竞技星级与卡池来源不一致')
            investment = integer(record["invested"], 1, sum(state.templates[s].tier for s in sources), "invested")
            if state.is_family and investment != template.tier * len(sources):
                raise ValueError('家族购卡投入不一致')
            result = demo.shop_mod.OwnedPiece(template, investment)
            result.sources, result.item = list(sources), item
            result.arena_trait = selected_trait
            uid = record.get('uid')
            if uid is not None or schema_version >= 3:
                if not isinstance(uid, str) or not re.fullmatch(r'u[0-9]{8}', uid) or uid == 'u00000000' or uid in unit_ids:
                    raise ValueError('棋子编号无效或重复')
                unit_ids.add(uid)
                result.uid = uid
            if schema_version >= 3 and 'technique' not in record:
                raise ValueError('棋子缺少教学记录')
            result.technique = learning(sid, record.get('technique'))
            if is_depth:
                extras = record.get('depth')
                if not isinstance(extras, dict) or set(extras) != {'mods', 'core', 'extra_item'}:
                    raise ValueError('深度竞技棋子缺少强化记录')
                import arena_session
                mods = sequence(extras['mods'], 2, 'skill mods')
                result.skill_mods = []
                for position, mod in enumerate(mods):
                    if not arena_session.valid_mod(result, mod, ruleset, position):
                        raise ValueError('技能强化与星级或定位不符')
                    result.skill_mods.append(mod)
                if type(extras['core']) is not bool:
                    raise ValueError('核心标记无效')
                result.is_core = extras['core']
                extra = extras['extra_item']
                if extra is not None and (extra not in demo.items_mod.catalog(ruleset)
                                          or extra in ('evo_stone', 'lucky_egg') or item is None):
                    raise ValueError('第二装备位无效')
                result.extra_item = extra
            elif 'depth' in record:
                raise ValueError('旧规则不能包含深度竞技记录')
            if choices:
                locked = record.get('evolution_locked')
                if type(locked) is not bool:
                    raise ValueError('棋子缺少有效的暂缓进化记录')
                if locked and (demo.pokedex().next_evolution(sid) is None or sid in demo.shop_mod.TRADE_EVOLUTIONS):
                    raise ValueError('该形态不能暂缓普通进化')
                result.evolution_locked = locked
            elif 'evolution_locked' in record:
                raise ValueError('旧规则不能包含暂缓进化记录')
            held.update(sources)
            return result

        records = sequence(data["seats"], 8, "seats")
        if len(records) != 8 or [s["seat"] for s in records] != list(range(8)):
            raise ValueError("存档必须包含完整且唯一的八个席位")
        ranks = []
        for record, seat in zip(records, state.seats):
            for key in COMMON:
                value = record[key]
                if key in ("alive", "stone_used"):
                    if type(value) is not bool:
                        raise ValueError(f"{key} 必须为布尔值")
                elif key == "rank":
                    if value is not None:
                        integer(value, 1, 8, key)
                        ranks.append(value)
                else:
                    low, high = {"hp": (-1000, 100), "level": (1, 7), "streak": (-31, 31)}.get(key, (0, 1000000))
                    integer(value, low, high, key)
                setattr(seat, key, value)
            if seat.alive != (seat.hp > 0):
                raise ValueError("生命值与淘汰状态矛盾")
            if not seat.alive and seat.rank is None:
                raise ValueError("被淘汰的席位缺少名次")
            xp_limit = demo.economy.xp_to_next(seat.level)
            if xp_limit and seat.xp >= xp_limit:
                raise ValueError("等级与经验不一致")
            seat.bench = [piece(o) for o in sequence(record["bench"], 8 if is_arena else demo.BENCH_CAP, "bench")]
            if seat.seat == 0:
                seat.grid = {}
                for row, col, owned in sequence(record["grid"], seat.pop(), "grid"):
                    row = integer(row, 0, 1 if migrating_arena else state.grid_rows - 1, 'row')
                    if migrating_arena and row == 1:
                        row = 2
                    pos = (row, integer(col, 0, 5, "col"))
                    if pos in seat.grid:
                        raise ValueError("重复的棋盘格位")
                    seat.grid[pos] = piece(owned)
                normalized_board = []
                for saved in record['board']:
                    selected_trait = trait_choice(saved, saved['species'])
                    normalized = {**saved, 'uid': saved.get('uid'), 'technique': saved.get('technique')}
                    if is_arena:
                        normalized['arena_trait'] = selected_trait
                    normalized_board.append(normalized)
                if [owned_record(o, choices, is_arena, is_depth) for o in seat.board] != normalized_board:
                    raise ValueError("棋盘格位与棋子顺序不一致")
                seat.refresh_j = integer(record["refresh_j"], 0, 1000000, "refresh_j")
                if type(record["shop_locked"]) is not bool:
                    raise ValueError("无效锁店状态")
                seat.shop_locked = record["shop_locked"]
            else:
                seat.board = [piece(o) for o in sequence(record["board"], seat.pop(), "board")]
                seat.ability = integer(record["ability"], 0, 3, "ability")
                if record["personality"] not in PERSONALITIES:
                    raise ValueError("无效机器人策略")
                seat.pers_key = record["personality"]
                seat.pers = PERSONALITIES[seat.pers_key]
                seat.name = f"{seat.seat}·{seat.pers['label'][:3]}L{seat.ability}"
                target_types = sequence(record["target_types"], 2, "target_types")
                if any(t not in demo.TYPE_ZH for t in target_types):
                    raise ValueError("未知目标属性")
                seat.target_types = tuple(target_types)
                stats = record["stats"]
                for key, upper in (("gold_curve", 1000000), ("pop_curve", 9)):
                    for value in sequence(stats[key], demo.MAX_ROUNDS, key):
                        integer(value, 0, upper, key)
                for name, count in sequence(stats["synergy_curve"], demo.MAX_ROUNDS, "synergy_curve"):
                    if name not in demo.TYPE_ZH and name != "-":
                        raise ValueError("统计包含未知属性")
                    integer(count, 0, 9, "synergy_count")
                for key in ("refreshes", "item_crafts", "item_equips", "stone_triggers"):
                    integer(stats[key], 0, 1000000, key)
                if stats["synergy_formed_round"] is not None:
                    integer(stats["synergy_formed_round"], 1, state.round_no, "synergy_formed_round")
                if stats["synergy_formed_type"] is not None and stats["synergy_formed_type"] not in demo.TYPE_ZH:
                    raise ValueError("统计包含未知成型属性")
                craft = stats["craft_stats"]
                if set(craft) != {"calls", "made", "no_pair", "gated", "shadow"}:
                    raise ValueError("合成统计字段不完整")
                integer(craft["calls"], 0, 1000000, "craft_calls")
                for key in ("made", "no_pair", "gated", "shadow"):
                    if not isinstance(craft[key], dict) or set(craft[key]) - set(demo.items_mod.catalog(ruleset)):
                        raise ValueError("合成统计含未知装备")
                    for value in craft[key].values():
                        integer(value, 0, 1000000, "craft_count")
                for key in BOT_STATS:
                    setattr(seat, key, copy.deepcopy(stats[key]))
            shop_slots = 5 if is_arena else demo.SHOP_SLOTS_UI
            slots = sequence(record["shop"], shop_slots, "shop")
            if len(slots) != shop_slots:
                raise ValueError("商店格数不一致")
            for sid in slots:
                if sid is not None:
                    if type(sid) is not int or sid not in state.templates:
                        raise ValueError("商店未知棋子")
                    if state.is_family and sid not in demo.families_mod.families_for(state.arena_pool):
                        raise ValueError('商店不能售卖进化形态')
                    held[sid] += 1
            seat.shop.slots = list(slots)
            if not seat.alive and (seat.board or seat.bench or any(s is not None for s in slots)):
                raise ValueError("已淘汰席位仍占用卡池")
            components = record["components"]
            if set(components) != set(demo.items_mod.COMPONENT_ORDER):
                raise ValueError("组件字段不一致")
            seat.inventory.components = {k: integer(v, 0, 1000, k) for k, v in components.items()}
            finished = sequence(record["finished"], 1000, "finished")
            if any(key not in demo.items_mod.catalog(ruleset)
                   or pre_synergy_arena and key not in PRE_SYNERGY_ITEMS for key in finished):
                raise ValueError("仓库含未知装备")
            seat.inventory.finished = list(finished)
            machines = record.get('techniques', dict.fromkeys(techniques.ids_for(ruleset), 0))
            if pre_synergy_arena and (not isinstance(machines, dict) or set(machines) != PRE_SYNERGY_TECHNIQUES):
                raise ValueError('旧版竞技技能机仓库字段无效')
            if migrating_arena and isinstance(machines, dict) and set(machines) == {'cut', 'surf', 'rest'}:
                machines = {**dict.fromkeys(techniques.ids_for(ruleset), 0), **machines}
            if (migrating_expansion and isinstance(machines, dict)
                    and set(machines) == {'cut', 'surf', 'rest', 'thunderbolt', 'ice_beam', 'toxic', 'earthquake'}):
                machines = {**dict.fromkeys(techniques.ids_for(ruleset), 0), **machines}
            # 历代竞技场存档的机器仓库等于某个已知历史目录（PRE_SYNERGY /
            # PRE_TECHNIQUE_GROWTH / PRE_SUPPORT）时补零对齐；任意真子集
            # （如损坏缺失 roar）或错键仍拒绝。
            if (is_arena and fingerprint != current_fingerprint and isinstance(machines, dict)
                    and set(machines) in (PRE_SYNERGY_TECHNIQUES, PRE_TECHNIQUE_GROWTH_TECHNIQUES,
                                          PRE_SUPPORT_TECHNIQUES)):
                machines = {**dict.fromkeys(techniques.ids_for(ruleset), 0), **machines}
            if schema_version >= 3 and 'techniques' not in record:
                raise ValueError('缺少技能机仓库')
            if not isinstance(machines, dict) or set(machines) != set(techniques.ids_for(ruleset)):
                raise ValueError('技能机仓库字段无效')
            seat.inventory.techniques = {k: integer(v, 0, 1000, 'techniques') for k, v in machines.items()}
            if is_depth:
                counters = record.get('depth')
                seat.depth = self._decode_depth_seat(counters)
            elif 'depth' in record:
                raise ValueError('旧规则不能包含深度竞技席位记录')
        if is_depth:
            draft = (data.get('arena') or {}).get('draft')
            if draft is not None and isinstance(draft, dict) and draft.get('status') == 'pending':
                for option in sequence(draft.get('options'), 8, 'draft options'):
                    if option.get('taken_by') is None:
                        held[integer(option.get('family'), 1, 65535, 'draft family')] += 1
        if len(ranks) != len(set(ranks)) or (state.phase == "over" and len(ranks) != 8):
            raise ValueError("名次重复或终局名次不完整")
        saved_pool = data['pool']
        if migrating_expansion:
            predecessor = set(demo.arena_mod.ORIGINAL_ROSTER)
            if fingerprint == PRE_GEN2_FINGERPRINT:
                predecessor.update(demo.arena_mod.EXPANSION_ROSTER)
            missing = set(state.templates) - predecessor
            if set(saved_pool) == {str(s) for s in predecessor} and not any(held[s] for s in missing):
                saved_pool = {**saved_pool, **{str(s): demo.arena_mod.pool_cap(s) for s in missing}}
        pre_legendary_arena = is_arena and fingerprint != current_fingerprint
        if pre_legendary_arena:
            # 后加物种晚于全部已验证竞技指纹：缺失的新物种在无人持有时按新上限
            # 补满（传说档 + docs/49 补强档）；持有新物种却缺池记录的存档是伪造的，
            # 留给下面的种类校验拒绝。
            added = set(demo.arena_mod.LEGENDARY_ROSTER) | set(demo.arena_mod.REBALANCE_ROSTER)
            missing_added = {sid for sid in added if str(sid) not in saved_pool}
            if missing_added and not any(held[sid] for sid in added):
                saved_pool = {**saved_pool,
                              **{str(sid): demo.arena_mod.pool_cap(sid) for sid in missing_added}}
        if set(saved_pool) != {str(s) for s in state.templates}:
            raise ValueError("卡池种类与当前版本不一致")
        committed_pool = set(data['pool'])
        # docs/49 补强只增物种不改上限：该时代的存档按现行上限直接守恒。
        same_cap_era = fingerprint in (PRE_REBALANCE_FINGERPRINT, PRE_TACTICAL_RESEARCH_FINGERPRINT)
        for sid, template in state.templates.items():
            cap = (demo.families_mod.pool_caps(state.arena_pool)[sid] if state.is_family else
                   demo.arena_mod.pool_cap(sid) if is_arena else demo.shop_mod.POOL_COPIES[template.tier])
            if pre_legendary_arena and same_cap_era and str(sid) in committed_pool:
                count = integer(saved_pool[str(sid)], 0, cap, "pool")
                if count + held[sid] != cap:
                    raise ValueError("卡池守恒校验失败")
            elif pre_legendary_arena and str(sid) in committed_pool:
                # 先按存档时代的旧上限证明守恒，再把池剩余收紧到新上限：
                # 超出新上限的部分视为合法历史持仓，池剩余钳 0。
                old_cap = PRE_LEGENDARY_POOL_BY_COST.get(template.tier)
                if old_cap is None:
                    raise ValueError("旧版竞技存档不能包含传说档棋子")
                count = integer(saved_pool[str(sid)], 0, old_cap, "pool")
                if count + held[sid] != old_cap:
                    raise ValueError("卡池守恒校验失败")
                count = max(0, min(cap, cap - held[sid]))
            elif pre_legendary_arena:
                # 本次恢复按新上限补满的新物种（扩池/传说档/补强档），不允许已被持有。
                count = integer(saved_pool[str(sid)], 0, cap, "pool")
                if count != cap or held[sid]:
                    raise ValueError("卡池守恒校验失败")
            else:
                count = integer(saved_pool[str(sid)], 0, cap, "pool")
                if count + held[sid] != cap:
                    raise ValueError("卡池守恒校验失败")
            state.pool.remaining[sid] = count

        def seat_ref(value):
            return None if value is None else state.seats[integer(value, 0, 7, "seat reference")]

        for record, seat in zip(records, state.seats):
            seat._last_opp = seat_ref(record["last_opponent"])
            if seat._last_opp is seat:
                raise ValueError("上轮对手不能是自己")
        pair_data = data["pairs"]
        state.pairs = ([(seat_ref(a), seat_ref(b)) for a, b in sequence(pair_data, 4, "pairs")]
                       if pair_data is not None else None)
        participants = [s.seat for pair in state.pairs or [] for s in pair]
        if len(set(participants)) != len(participants):
            raise ValueError("重复配对")
        state.ghost_seat, state.ghost_src = seat_ref(data["ghost_seat"]), seat_ref(data["ghost_source"])
        if bool(state.ghost_seat) != bool(state.ghost_src) or state.ghost_seat is not None and (
                state.ghost_seat is state.ghost_src or state.ghost_seat.seat in participants):
            raise ValueError("幽灵配对不一致")
        if state.phase == "prep" and state.round_no % 5:
            paired = set(participants + ([state.ghost_seat.seat] if state.ghost_seat else []))
            if paired != {seat.seat for seat in state._alive()}:
                raise ValueError("准备阶段配对缺少存活席位")
        state.opponent_comp = ([piece(o, owned=False) for o in sequence(data["opponent_comp"], 12, "opponent_comp")]
                               if data["opponent_comp"] is not None else None)
        opponent_learned = data.get('opponent_learned')
        if schema_version >= 3 and 'opponent_learned' not in data:
            raise ValueError('缺少对手教学快照')
        if opponent_learned is not None:
            sequence(opponent_learned, 12, 'opponent_learned')
            if state.opponent_comp is None or len(opponent_learned) != len(state.opponent_comp):
                raise ValueError('对手教学快照长度无效')
            state.opponent_learned = [learning(
                (p[0] if isinstance(p, tuple) else p).species_id, t)
                for p, t in zip(state.opponent_comp, opponent_learned)]
        if state.round_no % 5 == 0:
            state.opp_view = state._pve_view(state.round_no)
        else:
            src = state.ghost_src if state.ghost_seat is state.player else next(
                (b if a is state.player else a for a, b in state.pairs or [] if state.player in (a, b)), None)
            if src is not None and state.opponent_comp is not None:
                import arena_depth as _ad
                comp = state.opponent_comp
                raw_arena = data.get('arena') if isinstance(data.get('arena'), dict) else {}
                opp_form = raw_arena.get('opponent_formation') if state.is_depth else None
                if opp_form is not None and (not isinstance(opp_form, str) or opp_form not in _ad.FORMATIONS):
                    raise ValueError('对手阵型快照无效')
                state.opponent_formation = opp_form
                views = [demo._piece_view(o[0], o[1], ruleset) if isinstance(o, tuple)
                         else demo._piece_view(o, ruleset=ruleset) for o in comp]
                if is_arena:
                    for view, learned in zip(views, state.opponent_learned or [None] * len(views)):
                        view['technique'] = techniques.view(learned, ruleset=ruleset)
                rows = (state._enemy_rows(views, formation_key=opp_form, entries=comp,
                                          side_hint=state.round_no + src.seat)
                        if opp_form is not None else state._enemy_rows(views))
                state.opp_view = {"name": (f"幽灵（{src.name} 镜像）" if state.ghost_seat is state.player else src.name),
                                  "hp": src.hp, "level": src.level, "rows": rows,
                                  "bench": [demo._piece_view(o.piece, o.item, ruleset) for o in src.bench]}
                if opp_form is not None:
                    state.opp_view['formation'] = _ad.formation_view(opp_form)
        log = sequence(data["log"], 240, "log")
        if any(not isinstance(line, str) or len(line) > 1000 for line in log):
            raise ValueError("战报文本无效")
        state.log = list(log)
        for key in ("player_battles", "player_frames_total"):
            setattr(state, key, integer(data[key], 0, 1000000, key))
        state.eliminated_round = (integer(data["eliminated_round"], 1, state.round_no, "eliminated_round")
                                  if data["eliminated_round"] is not None else None)
        state.final_team = ([demo._piece_view(p[0], p[1], ruleset) if isinstance(p, tuple) else demo._piece_view(p, ruleset=ruleset)
                             for p in [piece(o, owned=False, live_choice=False) for o in sequence(data["final_team"], 9, "final_team")]]
                            if data["final_team"] is not None else None)
        for record, view in zip(data['final_team'] or [], state.final_team or []):
            view['technique'] = techniques.view(learning(
                record['species'], record.get('technique')), ruleset=ruleset)
        summary = copy.deepcopy(data["last_battle"])
        if summary is not None:
            if not isinstance(summary, dict) or set(summary) - {
                    "winner", "survivors", "duration", "round", "pve", "ghost", "opp_name", "statistics", *REPORT_EFFECT_KEYS}:
                raise ValueError("战斗结算摘要字段无效")
            winner = summary["winner"]
            if winner is not None:
                integer(winner, 0, 1, "winner")
            if "survivors" in summary:
                survivors = summary["survivors"]
                if not isinstance(survivors, dict) or set(survivors) != {"0", "1"}:
                    raise ValueError("战斗存活数量无效")
                for value in survivors.values():
                    integer(value, 0, 12, "survivors")
            if "duration" in summary:
                duration = summary["duration"]
                if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 <= duration <= 10000:
                    raise ValueError("战斗时长无效")
            if "round" in summary:
                integer(summary["round"], 1, state.round_no, "battle round")
            for key in ("pve", "ghost"):
                if key in summary and type(summary[key]) is not bool:
                    raise ValueError("战斗类别无效")
            if 'opp_name' in summary:
                self._validate_opponent_name(summary['opp_name'])
            if 'statistics' in summary:
                self._validate_battle_statistics(summary['statistics'], state)
            self._decode_report_effects(summary, state, allow_new=current_layout)
            state.last_battle = {**copy.deepcopy(summary), "n": 0, "winner": winner, "round": summary.get('round', state.round_no), "restored": True,
                                 "headline": "已恢复战后结算，结果不会重复发放",
                                 "opp_name": summary.get('opp_name', (state.opp_view or {}).get("name", "对手")), "events": []}
        if 'battle_history' in data:
            self._decode_battle_history(state, data['battle_history'], allow_new=current_layout)
        elif fingerprint in (current_fingerprint, PRE_SKILL_IDENTITIES_FINGERPRINT,
                             PRE_COMBO_BRANCHES_FINGERPRINT, PRE_ATTACK_BRANCHES_FINGERPRINT,
                             PRE_ARENA_BONDS_FINGERPRINT, PRE_TRAITS_GEAR_FINGERPRINT,
                             PRE_ARENA_SYNERGY_FINGERPRINT, PRE_ATTRIBUTION_FINGERPRINT,
                             PRE_AUGMENT_REROLL_FINGERPRINT, PRE_GROWTH_AUGMENTS_FINGERPRINT,
                             PRE_PATHING_FIX_FINGERPRINT, PRE_TECHNIQUE_GROWTH_FINGERPRINT,
                             PRE_SUPPORT_TECHNIQUES_FINGERPRINT,
                             PRE_LEGENDARY_POOL_FINGERPRINT):
            raise ValueError('当前存档缺少本局战报记录')
        elif summary:
            # Old builds only kept the latest result, without unit counters.
            # Never reconstruct damage from requested event values or replay.
            state.battle_history = [{
                'round': state.last_battle['round'], 'winner': summary['winner'],
                'duration': summary.get('duration', 0), 'pve': summary.get('pve', False),
                'ghost': summary.get('ghost', False), 'opp_name': state.last_battle['opp_name'],
                'statistics': None,
            }]
        state.scouting_history = None
        if 'scouting_history' in data:
            if not is_arena or not current_layout or schema_version != 5:
                raise ValueError('旧版或非竞技存档不能包含侦察战报扩展')
            self._decode_scouting_history(state, data['scouting_history'])
        elif any(row.get('effect_version') == 1 for row in state.battle_history):
            raise ValueError('新战报存档缺少侦察记录扩展')
        state.damage_taken_by = {}
        state.last_defeat = {}
        if ('damage_taken_by' in data) != ('last_defeat' in data):
            raise ValueError('败因溯源记录字段不完整')
        if 'damage_taken_by' in data:
            if not is_arena or not current_layout:
                raise ValueError('旧版或非竞技存档不能包含败因溯源记录')
            state.damage_taken_by = self._decode_damage_taken_by(data['damage_taken_by'])
            state.last_defeat = self._decode_last_defeat(data['last_defeat'], state.round_no)
        state.save_warning = ('已识别旧版存档，继续使用 base_v1 规则'
                              if fingerprint == LEGACY_BASE_FINGERPRINT else None)
        from expedition import decode_extension
        decode_extension(state, data)
        # Schema 1/2 attached teaching to the partner loadout. Migrate it once to
        # a concrete unit (or inventory when that family is no longer owned).
        if state.expedition and state.expedition['technique']:
            if schema_version >= 3:
                raise ValueError('教学必须绑定棋子或存放仓库')
            import partners
            family = next(p['family_ids'] for p in partners.catalog()
                          if p['id'] == state.expedition['partner'])
            machine = state.expedition['technique']
            target = next((o for o in state.player.all_pieces()
                           if o.piece.species_id in family and o.technique is None), None)
            if target is not None:
                target.technique = techniques.validate_learning(target.piece.species_id, machine)
            else:
                state.player.inventory.techniques[machine] += 1
            state.expedition['technique'] = None
        minimum = max((int(uid[1:]) for uid in unit_ids), default=0) + 1
        if schema_version >= 3 and 'next_unit_id' not in data:
            raise ValueError('缺少棋子编号计数器')
        state.next_unit_id = integer(data.get('next_unit_id', minimum), minimum, 99999999, 'next_unit_id')
        state.ensure_unit_ids()
        if is_arena:
            self._decode_arena(state, data, migrating_arena,
                               fingerprint not in (current_fingerprint, PRE_AUGMENT_REROLL_FINGERPRINT,
                                                   PRE_GROWTH_AUGMENTS_FINGERPRINT,
                                                   PRE_ARENA_META_FINGERPRINT,
                                                   PRE_PATHING_FIX_FINGERPRINT,
                                                   PRE_TECHNIQUE_GROWTH_FINGERPRINT,
                                                   PRE_SUPPORT_TECHNIQUES_FINGERPRINT,
                                                   PRE_LEGENDARY_POOL_FINGERPRINT,
                                                   PRE_REBALANCE_FINGERPRINT,
                                                   PRE_TRAITS_GEAR_FINGERPRINT,
                                                   PRE_ARENA_SYNERGY_FINGERPRINT), pre_synergy_arena,
                               research_required=loaded_fingerprint in (
                                   current_fingerprint, PRE_BOND_DEPTH_FINGERPRINT),
                               reroll_required=fingerprint in (current_fingerprint,
                                                               PRE_GROWTH_AUGMENTS_FINGERPRINT,
                                                               PRE_ARENA_META_FINGERPRINT,
                                                               PRE_PATHING_FIX_FINGERPRINT,
                                                               PRE_TECHNIQUE_GROWTH_FINGERPRINT,
                                                               PRE_SUPPORT_TECHNIQUES_FINGERPRINT,
                                                               PRE_LEGENDARY_POOL_FINGERPRINT,
                                                               PRE_REBALANCE_FINGERPRINT,
                                                               PRE_TACTICAL_RESEARCH_FINGERPRINT))
        elif 'arena' in data:
            raise ValueError('旧规则不能包含竞技强化记录')
        if schema_version >= 4:
            self._decode_tactics(state, data)
        if is_arena and loaded_fingerprint == PRE_BOND_DEPTH_FINGERPRINT:
            state.save_warning = ('已更新羁绊战法；阵容、库存、奖励和本局研习已保留，'
                                  '历史战斗结果不会重算，新效果只在后续战斗生效。')
        if not allow_depth_bonds:
            from combination_view import DEPTH_BOND_NAMES
            def reject_new_reports(value):
                if isinstance(value, dict):
                    if 'total_controls' in value or value.get('id') in DEPTH_BOND_NAMES:
                        raise ValueError('旧版存档不能包含新羁绊战报')
                    for child in value.values():
                        reject_new_reports(child)
                elif isinstance(value, list):
                    for child in value:
                        reject_new_reports(child)
            for report in (state.last_battle, state.battle_history,
                           getattr(state, 'scouting_history', None)):
                reject_new_reports(report)
        if is_arena and fingerprint == PRE_NATIVE_SKILLS_FINGERPRINT:
            state.save_warning = '已加入18种专属原生技能；学习技能、装备和回合奖励进度已保留。'
        if is_arena and fingerprint == PRE_COMBINATIONS_FINGERPRINT:
            state.save_warning = '已加入联动玩法；原阵容、装备、学习技能与已选海克斯保留，新选择从后续回合进入。'
        if is_arena and fingerprint == PRE_SKILL_IDENTITIES_FINGERPRINT:
            state.save_warning = '已更新原生技能定位；阵容、装备、学习技能、海克斯与奖励账本已保留，历史战斗结果不会重算。'
        if is_arena and fingerprint == PRE_COMBO_BRANCHES_FINGERPRINT:
            state.save_warning = '已更新护盾、净化与击退联动；阵容、装备、学习技能、海克斯与奖励账本已保留，历史战斗结果不会重算。'
        if is_arena and fingerprint == PRE_ATTACK_BRANCHES_FINGERPRINT:
            state.save_warning = '已更新攻击构筑联动；阵容、装备、学习技能、海克斯与奖励账本已保留，历史战斗结果不会重算。'
        if is_arena and fingerprint == PRE_ARENA_BONDS_FINGERPRINT:
            state.save_warning = ('已更新竞技羁绊与阶段组件补给；阵容、装备、学习技能、海克斯与奖励账本已保留，'
                                  '历史战斗结果不会重算，组件补给只从后续结算轮次开始。')
        if is_arena and fingerprint == PRE_TRAITS_GEAR_FINGERPRINT:
            state.save_warning = ('已加入固定物种特性与装备联动；阵容、装备、学习技能、海克斯和补给账本已保留，'
                                  '历史战斗结果不会重算，新效果只在后续战斗生效。')
        if is_arena and fingerprint == PRE_ARENA_SYNERGY_FINGERPRINT:
            state.save_warning = ('已加入可选特性与竞技天气联动；原精灵保持默认特性，阵容、装备、教学和补给账本已保留，'
                                  '历史战斗结果不会重算，新效果只在后续战斗生效。')
        if is_arena and fingerprint == PRE_ATTRIBUTION_FINGERPRINT:
            state.save_warning = ('已加入击杀、MVP 与败因溯源；阵容、装备、学习技能、海克斯与历史战报已保留，'
                                  '旧战报没有击杀与 MVP 标记，败因从后续结算轮次开始累计。')
        if is_arena and fingerprint == PRE_AUGMENT_REROLL_FINGERPRINT:
            state.save_warning = ('已加入海克斯候选刷新；阵容、装备、学习技能、海克斯与历史账本已保留，'
                                  '每轮待选海克斯可免费刷新一次。')
        if is_arena and fingerprint == PRE_GROWTH_AUGMENTS_FINGERPRINT:
            state.save_warning = ('已加入成长型海克斯；阵容、装备、学习技能、海克斯与历史账本已保留，'
                                  '成长强度按选取轮与当前轮即时结算，旧选择不受影响。')
        if is_arena and fingerprint == PRE_ARENA_META_FINGERPRINT:
            state.save_warning = ('已加入竞技挑战与成长解锁；阵容、装备、学习技能、海克斯与历史账本已保留，'
                                  '新解锁的海克斯与特性从下一局开始进入候选。')
        if is_arena and fingerprint == PRE_PATHING_FIX_FINGERPRINT:
            state.save_warning = ('已修复战斗寻路：被堵住的目标不再让伙伴原地空等；阵容、装备、学习技能、'
                                  '海克斯与历史账本已保留，历史战斗结果不会重算。')
        if is_arena and fingerprint == PRE_TECHNIQUE_GROWTH_FINGERPRINT:
            state.save_warning = ('技能机已升级：使用次数等于携带者星级，并新增隐形岩、挑衅、催眠粉三种机制技能机；'
                                  '阵容、装备、已学技能、海克斯与历史账本已保留，历史战斗结果不会重算。')
        if is_arena and fingerprint == PRE_SUPPORT_TECHNIQUES_FINGERPRINT:
            state.save_warning = ('已加入守住、帮助、治愈铃声三种支援技能机；阵容、装备、已学技能、'
                                  '海克斯与历史账本已保留，历史战斗结果不会重算。')
        if is_arena and fingerprint == PRE_LEGENDARY_POOL_FINGERPRINT:
            state.save_warning = ('卡池上限调整为 20/16/10，新增三神鸟（4 费）与超梦、梦幻（5 费）传说档，同场限一；'
                                  '阵容、装备、已学技能、海克斯与历史账本已保留，历史战斗结果不会重算。')
        if is_arena and fingerprint == PRE_TACTICAL_RESEARCH_FINGERPRINT:
            state.save_warning = '已加入本局战术研习；历史回合不追溯，所有研习从零开始。'
        if is_arena and fingerprint == PRE_REBALANCE_FINGERPRINT:
            state.save_warning = ('竞技池补强：新增哈克龙、鬼斯通、迷唇姐、刺甲贝、黑暗鸦、梦妖、狃拉、盔甲鸟，'
                                  '快龙进入 5 费传说档（同场限一）；阵容、装备、已学技能、海克斯与历史账本已保留，'
                                  '新精灵从后续刷新进入，历史战斗结果不会重算。')
        if (is_arena and fingerprint in supported
                and fingerprint not in (current_fingerprint, PRE_LEGENDARY_POOL_FINGERPRINT,
                                        PRE_REBALANCE_FINGERPRINT,
                                        PRE_TACTICAL_RESEARCH_FINGERPRINT)):
            # 比传说档更老的存档同样完成卡池迁移（物种补满 + 上限收紧），把这条变化并入提示。
            previous = getattr(state, 'save_warning', '')
            pool_note = ('卡池上限调整为 20/16/10 并新增三神鸟（4 费）与超梦、梦幻（5 费）传说档，'
                         '同场限一；新精灵从后续刷新进入。')
            state.save_warning = (previous + ' ' if previous else '') + pool_note
        if migrating_expansion:
            previous = getattr(state, 'save_warning', '')
            state.save_warning = (previous + ' ' if previous else '') + '竞技池已扩为48种，新增第二世代精灵；原阵容、商店、资源与海克斯选择保留，新精灵从后续刷新进入。'
        return state

    @staticmethod
    def _validate_opponent_name(name):
        if not isinstance(name, str) or not name or len(name) > 120:
            raise ValueError('战报对手名称无效')

    @staticmethod
    def _decode_damage_taken_by(raw):
        """seat -> {对手席位: {'name','damage'}}；PvE 用席位键 -1。"""
        if not isinstance(raw, dict) or len(raw) > 8:
            raise ValueError('败因溯源记录无效')
        result = {}
        for seat_key, entries in raw.items():
            if not isinstance(seat_key, str) or not re.fullmatch(r'[0-7]', seat_key):
                raise ValueError('败因溯源席位无效')
            if not isinstance(entries, dict) or len(entries) > 8:
                raise ValueError('败因溯源对手列表无效')
            ledger = {}
            for opp_key, entry in entries.items():
                if not isinstance(opp_key, str) or not re.fullmatch(r'-1|[0-7]', opp_key):
                    raise ValueError('败因溯源对手席位无效')
                if not isinstance(entry, dict) or set(entry) != {'name', 'damage'}:
                    raise ValueError('败因溯源字段无效')
                SessionCodec._validate_opponent_name(entry['name'])
                ledger[int(opp_key)] = {'name': entry['name'],
                                        'damage': integer(entry['damage'], 0, 2 ** 31 - 1,
                                                          'damage_taken_by damage')}
            if ledger:
                result[int(seat_key)] = ledger
        return result

    @staticmethod
    def _decode_last_defeat(raw, max_round):
        if not isinstance(raw, dict) or len(raw) > 8:
            raise ValueError('最近败因记录无效')
        result = {}
        for seat_key, entry in raw.items():
            if not isinstance(seat_key, str) or not re.fullmatch(r'[0-7]', seat_key):
                raise ValueError('最近败因席位无效')
            if not isinstance(entry, dict) or set(entry) != {'round', 'name', 'damage', 'synergy'}:
                raise ValueError('最近败因字段无效')
            SessionCodec._validate_opponent_name(entry['name'])
            synergy = entry['synergy']
            if synergy is not None and (not isinstance(synergy, str) or not synergy or len(synergy) > 12):
                raise ValueError('最近败因主羁绊无效')
            result[int(seat_key)] = {
                'round': integer(entry['round'], 1, max_round, 'last_defeat round'),
                'name': entry['name'],
                'damage': integer(entry['damage'], 1, 2 ** 31 - 1, 'last_defeat damage'),
                'synergy': synergy}
        return result

    @staticmethod
    def _validate_battle_statistics(statistics, state):
        import items
        from data import pokedex
        if statistics is None:
            return  # Explicitly unrecorded legacy/test-render report.
        fields = set(BATTLE_STAT_FIELDS)
        if (not isinstance(statistics, dict) or set(statistics) != {'version', 'units', 'totals'}
                or type(statistics['version']) is not int or statistics['version'] != 1):
            raise ValueError('战斗统计版本或字段无效')
        rows = sequence(statistics['units'], 24, 'battle units')
        identities = {'idx', 'team', 'sid', 'name', 'star', 'role', 'item'}
        for expected_idx, row in enumerate(rows):
            # kills/mvp are optional post-battle annotations; pre-attribution
            # saves simply omit them.
            if not isinstance(row, dict) or set(row) - {'kills', 'mvp'} != fields | identities:
                raise ValueError('单位战斗统计字段无效')
            if 'kills' in row:
                integer(row['kills'], 0, 2 ** 31 - 1, 'battle kills')
            if 'mvp' in row and type(row['mvp']) is not bool:
                raise ValueError('单位 MVP 标记无效')
            if integer(row['idx'], 0, 23, 'battle idx') != expected_idx:
                raise ValueError('单位战斗统计编号重复或顺序无效')
            integer(row['team'], 0, 1, 'battle team')
            sid = integer(row['sid'], 1, 65535, 'battle species')
            # Classic PVE deploys unevolved wild species outside the shop pool.
            supported_species = state.templates if state.is_arena else pokedex().species
            if sid not in supported_species or row['name'] != pokedex().species_record(sid)['name_zh']:
                raise ValueError('单位战斗统计精灵无效')
            integer(row['star'], 1, 3 if state.is_arena else 1, 'battle star')
            expected_role = state.templates[sid].role_key if state.is_arena else None
            if row['role'] != expected_role:
                raise ValueError('单位战斗统计定位无效')
            if row['item'] is not None and row['item'] not in items.catalog(state.ruleset):
                raise ValueError('单位战斗统计装备无效')
            for field in BATTLE_STAT_FIELDS:
                integer(row[field], 0, 2 ** 31 - 1, 'battle ' + field)
            if row['self_healing'] > row['healing_done']:
                raise ValueError('自我治疗不能超过有效治疗总量')
        if any(sum(row['team'] == team for row in rows) > 12 for team in (0, 1)):
            raise ValueError('单位战斗统计超过阵容人数')
        totals = sequence(statistics['totals'], 2, 'battle totals')
        if len(totals) != 2:
            raise ValueError('战斗统计需要完整双方汇总')
        for team, total in enumerate(totals):
            if not isinstance(total, dict) or set(total) != fields | {'team'}:
                raise ValueError('战斗统计汇总字段无效')
            if integer(total['team'], 0, 1, 'battle total team') != team:
                raise ValueError('战斗统计汇总阵营重复或顺序无效')
            for field in BATTLE_STAT_FIELDS:
                value = integer(total[field], 0, 2 ** 31 - 1, 'battle total ' + field)
                if value != sum(row[field] for row in rows if row['team'] == team):
                    raise ValueError('战斗统计汇总与单位数值不一致')

    def _decode_battle_history(self, state, raw, allow_new=True):
        rows = copy.deepcopy(sequence(raw, 31, 'battle history'))
        previous = 0
        for row in rows:
            required = {'round', 'winner', 'duration', 'pve', 'ghost', 'opp_name', 'statistics'}
            if not isinstance(row, dict) or set(row) not in (required, required | set(REPORT_EFFECT_KEYS)):
                raise ValueError('本局战报字段无效')
            round_no = integer(row['round'], 1, state.round_no, 'history round')
            if round_no <= previous or (state.phase == 'prep' and round_no == state.round_no):
                raise ValueError('本局战报轮次重复、未结算或顺序无效')
            previous = round_no
            if row['winner'] is not None:
                integer(row['winner'], 0, 1, 'history winner')
            duration = row['duration']
            if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 <= duration <= 10000:
                raise ValueError('本局战报时长无效')
            if any(type(row[key]) is not bool for key in ('pve', 'ghost')) or row['pve'] and row['ghost']:
                raise ValueError('本局战报类别无效')
            self._validate_opponent_name(row['opp_name'])
            self._validate_battle_statistics(row['statistics'], state)
            self._decode_report_effects(row, state, allow_new=allow_new)
        if state.last_battle:
            if not rows or rows[-1]['round'] != state.last_battle['round']:
                raise ValueError('本局战报缺少最近已结算回合')
            latest = rows[-1]
            defaults = {'duration': 0, 'pve': False, 'ghost': False, 'statistics': None}
            compared = ('winner', 'duration', 'pve', 'ghost', 'opp_name', 'statistics')
            if latest.get('effect_version') == 1 or state.last_battle.get('effect_version') == 1:
                compared += REPORT_EFFECT_KEYS
            if any(latest.get(key) != state.last_battle.get(key, defaults.get(key)) for key in compared):
                raise ValueError('最近战报与战斗结算不一致')
        state.battle_history = copy.deepcopy(rows)

    @staticmethod
    def _pack_report(report, compact_statistics=False):
        """Portable optional presentation extension; legacy fields stay verbatim."""
        packed = copy.deepcopy(report)
        if packed.get('effect_version') == 1:
            for key in ('combinations', 'enemy_combinations'):
                version = 2 if 'total_controls' in packed[key] else 1
                counters = COMBINATION_COUNTERS + (('controls',) if version == 2 else ())
                rows = [[row['id'], *[row[counter] for counter in counters]]
                        for row in packed[key]['by_key']]
                compact = json.dumps(rows, separators=(',', ':'), allow_nan=False).encode('utf-8')
                packed[key] = {'version': version, 'encoding': 'zlib-json-v1',
                               'data': base64.b64encode(zlib.compress(compact)).decode('ascii')}
        if compact_statistics and packed['statistics'] is not None:
            packed['statistics'] = {'version': 1, 'units': [
                [row['team'], row['sid'], row['star'], row['item'], row.get('kills', 0),
                 *[row[field] for field in BATTLE_STAT_FIELDS]]
                for row in packed['statistics']['units']]}
        return packed

    def _decode_report_effects(self, report, state, allow_new=True):
        extended = 'effect_version' in report
        if extended:
            if not allow_new or not state.is_arena:
                raise ValueError('旧版或非竞技战报不能包含双方联动扩展')
            if type(report['effect_version']) is not int or report['effect_version'] != 1:
                raise ValueError('双方联动扩展版本无效')
            if not set(REPORT_EFFECT_KEYS) <= set(report):
                raise ValueError('双方联动扩展缺少字段')
        elif 'enemy_combinations' in report or 'enemy_fields' in report:
            raise ValueError('敌方联动缺少版本记录')
        for key in ('combinations', 'enemy_combinations'):
            if key not in report:
                continue
            if not state.is_arena:
                raise ValueError('非竞技存档不能包含联动统计')
            value = report[key]
            if isinstance(value, dict) and 'version' in value:
                if (not extended or set(value) != {'version', 'encoding', 'data'}
                        or type(value['version']) is not int or value['version'] not in (1, 2)
                        or value['encoding'] != 'zlib-json-v1' or not isinstance(value['data'], str)
                        or len(value['data']) > 128 * 1024):
                    raise ValueError('紧凑联动版本或字段无效')
                try:
                    compressed = base64.b64decode(value['data'], validate=True)
                    decoder = zlib.decompressobj()
                    decoded = decoder.decompress(compressed, 64 * 1024 + 1)
                    if len(decoded) > 64 * 1024 or not decoder.eof or decoder.unconsumed_tail or decoder.unused_data:
                        raise ValueError('紧凑联动数据超过上限或流不完整')
                    decoded_rows = json.loads(decoded)
                except (binascii.Error, zlib.error, UnicodeError, json.JSONDecodeError) as exc:
                    raise ValueError('紧凑联动压缩数据无效') from exc
                from combination_view import NAMES, battle_summary
                summary = battle_summary([], {})
                controls = value['version'] == 2
                counters = COMBINATION_COUNTERS + (('controls',) if controls else ())
                rows = sequence(decoded_rows, len(NAMES), 'compact combinations')
                for row in rows:
                    if not isinstance(row, list) or len(row) != len(counters) + 1:
                        raise ValueError('紧凑联动行长度无效')
                    combo = row[0]
                    if not isinstance(combo, str) or combo not in NAMES:
                        raise ValueError('紧凑联动类别无效')
                    summary['by_key'].append({'id': combo, 'name': NAMES[combo],
                                              **dict(zip(counters, row[1:]))})
                total_fields = {'triggers': 'triggers', 'total_energy': 'energy', 'total_shield': 'shield',
                                'absorbed': 'absorbed', 'total_charges': 'charges', 'total_damage': 'damage',
                                'damage_absorbed': 'damage_absorbed', 'total_vulnerable': 'vulnerable',
                                'total_spreads': 'spreads', 'total_tempo_stacks': 'tempo_stacks',
                                'total_offense_buffs': 'offense_buffs', 'total_healing': 'healing',
                                'total_cleanses': 'cleanses', 'total_statuses': 'statuses',
                                'total_mitigated': 'mitigated', 'total_accuracy_saves': 'accuracy_saves',
                                'total_weakens': 'weakens'}
                if controls:
                    total_fields['total_controls'] = 'controls'
                for row in summary['by_key']:
                    for counter in counters:
                        integer(row[counter], 0, 2 ** 31 - 1, 'compact combination counter')
                summary.update({key: sum(row[field] for row in summary['by_key'])
                                for key, field in total_fields.items()})
                report[key] = summary
            self._validate_combination_summary(report[key])
        for key in ('fields', 'enemy_fields'):
            if key not in report:
                continue
            if not state.is_arena or not isinstance(report[key], dict) or set(report[key]) != set(FIELD_COUNTERS):
                raise ValueError('地形统计字段无效')
            for value in report[key].values():
                integer(value, 0, 1000000, 'field summary')

    def _decode_scouting_history(self, state, raw):
        if not isinstance(raw, dict) or set(raw) != {'version', 'from_round', 'seats'}:
            raise ValueError('侦察记录扩展字段无效')
        if type(raw['version']) is not int or raw['version'] != 1:
            raise ValueError('侦察记录扩展版本无效')
        first = integer(raw['from_round'], 1, state.round_no, 'scouting first round')
        ledgers = copy.deepcopy(sequence(raw['seats'], 8, 'scouting seats'))
        if len(ledgers) != 8:
            raise ValueError('侦察记录需要完整8席位')
        required = {'round', 'winner', 'duration', 'pve', 'ghost', 'opp_name', 'opp_seat', 'source', 'statistics'}
        for seat, rows in enumerate(ledgers):
            sequence(rows, 3, 'scouting recent reports')
            previous = 0
            for row in rows:
                if not isinstance(row, dict) or set(row) != required | set(REPORT_EFFECT_KEYS):
                    raise ValueError('侦察战报字段无效')
                round_no = integer(row['round'], first, state.round_no, 'scouting round')
                if round_no <= previous or state.phase == 'prep' and round_no == state.round_no:
                    raise ValueError('侦察战报重复、未结算或顺序无效')
                previous = round_no
                if row['winner'] is not None:
                    integer(row['winner'], 0, 1, 'scouting winner')
                duration = row['duration']
                if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 <= duration <= 10000:
                    raise ValueError('侦察战报时长无效')
                if any(type(row[key]) is not bool for key in ('pve', 'ghost')) or row['pve'] and row['ghost'] or row['pve'] != (round_no % 5 == 0):
                    raise ValueError('侦察战报类别或轮次无效')
                if row['source'] not in ('battle', 'uncontested'):
                    raise ValueError('侦察战报来源无效')
                if row['pve']:
                    if row['opp_seat'] is not None:
                        raise ValueError('野怪战报不能归属训练家席位')
                elif integer(row['opp_seat'], 0, 7, 'scouting opponent') == seat:
                    raise ValueError('侦察对手不能是自己')
                self._validate_opponent_name(row['opp_name'])
                if not row['pve'] and row['opp_name'] != state.seats[row['opp_seat']].name:
                    raise ValueError('侦察对手名称与席位不一致')
                statistics = row['statistics']
                if statistics is None:
                    raise ValueError('新侦察战报必须包含已记录统计')
                if statistics is not None:
                    if not isinstance(statistics, dict) or set(statistics) != {'version', 'units'} or type(statistics['version']) is not int or statistics['version'] != 1:
                        raise ValueError('紧凑侦察统计字段或版本无效')
                    units = sequence(statistics['units'], 24, 'scouting unit counts')
                    converted = []
                    for idx, unit in enumerate(units):
                        if not isinstance(unit, list) or len(unit) != 5 + len(BATTLE_STAT_FIELDS):
                            raise ValueError('紧凑侦察统计行长度无效')
                        team = integer(unit[0], 0, 1, 'scouting unit team')
                        sid = integer(unit[1], 1, 65535, 'scouting unit species')
                        if sid not in state.templates:
                            raise ValueError('紧凑侦察精灵无效')
                        template = state.templates[sid]
                        converted.append({'idx': idx, 'team': team, 'sid': sid, 'name': template.name,
                                          'star': unit[2], 'item': unit[3],
                                          'kills': integer(unit[4], 0, 2 ** 31 - 1, 'scouting kills'),
                                          'role': template.role_key,
                                          **dict(zip(BATTLE_STAT_FIELDS, unit[5:]))})
                    # MVP is a pure function of the archived counters; rebuild
                    # it with the combat rule instead of trusting the payload.
                    from combat import mvp_unit_ids
                    marked = mvp_unit_ids(converted)
                    for unit_row in converted:
                        unit_row['mvp'] = unit_row['idx'] in marked
                    statistics = {'version': 1, 'units': converted, 'totals': [
                        {'team': team, **{field: sum(integer(unit[field], 0, 2 ** 31 - 1, 'scouting counter')
                                                    for unit in converted if unit['team'] == team)
                                          for field in BATTLE_STAT_FIELDS}} for team in (0, 1)]}
                    self._validate_battle_statistics(statistics, state)
                    if row['source'] == 'uncontested' and (duration != 0 or
                            all(any(unit['team'] == team for unit in converted) for team in (0, 1)) or
                            any(unit['kills'] for unit in converted) or
                            any(unit[field] for unit in converted for field in BATTLE_STAT_FIELDS)):
                        raise ValueError('不战而胜不能包含实战数值或完整双方')
                    row['statistics'] = statistics
                elif row['source'] == 'uncontested' and duration != 0:
                    raise ValueError('未交战报告时长必须为零')
                self._decode_report_effects(row, state)
                if row['source'] == 'uncontested' and any(
                        value for key in ('combinations', 'enemy_combinations', 'fields', 'enemy_fields')
                        for field, value in row[key].items() if field != 'by_key'):
                    raise ValueError('未交战报告不能包含已触发联动')
                if seat == 0:
                    global_row = next((report for report in state.battle_history if report['round'] == round_no), None)
                    if global_row is None or any(row.get(key) != global_row.get(key) for key in
                            ('winner', 'duration', 'pve', 'ghost', 'statistics', *REPORT_EFFECT_KEYS)):
                        raise ValueError('玩家侦察战报与本局记录不一致')
                    if row['opp_name'] != global_row['opp_name']:
                        raise ValueError('玩家侦察战报与本局对手不一致')
        # A PVP result is one combat with two read-only perspectives. Where
        # both retained windows cover that round, their identities/counters and
        # effects must agree; older opposite records may legitimately be pruned.
        def unit_signature(statistics, flip=False):
            return sorted((row['team'] ^ int(flip), row['sid'], row['star'], row['item'] or '',
                           row.get('kills', 0),
                           *[row[field] for field in BATTLE_STAT_FIELDS])
                          for row in statistics['units'])

        for seat, rows in enumerate(ledgers):
            for row in rows:
                if row['pve']:
                    continue
                opposite = ledgers[row['opp_seat']]
                counterpart = next((record for record in opposite if record['round'] == row['round']
                                    and not record['pve'] and record['opp_seat'] == seat), None)
                if row['ghost']:
                    if counterpart is not None:
                        raise ValueError('幽灵来源不能同时记录这场真实交战')
                    continue
                if counterpart is None:
                    if not opposite or opposite[-1]['round'] < row['round'] or opposite[0]['round'] <= row['round']:
                        raise ValueError('侦察真实交战缺少对手记录')
                    continue
                expected_winner = None if row['winner'] is None else row['winner'] ^ 1
                if (counterpart['ghost'] or counterpart['winner'] != expected_winner
                        or counterpart['duration'] != row['duration'] or counterpart['source'] != row['source']
                        or unit_signature(counterpart['statistics'], flip=True) != unit_signature(row['statistics'])
                        or any(row[ours] != counterpart[theirs] or row[theirs] != counterpart[ours]
                               for ours, theirs in (('combinations', 'enemy_combinations'), ('fields', 'enemy_fields')))):
                    raise ValueError('侦察双方战报不一致')
        state.scouting_history = {'version': 1, 'from_round': first, 'seats': ledgers}

    @staticmethod
    def _validate_combination_summary(summary):
        from combination_view import NAMES
        totals = {'triggers', 'total_energy', 'total_shield', 'absorbed'}
        extra_totals = {'total_charges', 'total_damage', 'damage_absorbed', 'total_vulnerable'}
        old_shape = totals | {'by_key'}
        new_shape = old_shape | extra_totals
        attack_totals = {'total_spreads', 'total_tempo_stacks', 'total_offense_buffs'}
        attack_shape = new_shape | attack_totals
        trait_fields = {'total_healing': 'healing', 'total_cleanses': 'cleanses',
                        'total_statuses': 'statuses', 'total_mitigated': 'mitigated',
                        'total_accuracy_saves': 'accuracy_saves', 'total_weakens': 'weakens'}
        trait_shape = attack_shape | set(trait_fields)
        control_shape = trait_shape | {'total_controls'}
        if not isinstance(summary, dict) or set(summary) not in (old_shape, new_shape, attack_shape, trait_shape, control_shape):
            raise ValueError('联动统计字段无效')
        extended = set(summary) != old_shape
        attack_extended = set(summary) in (attack_shape, trait_shape, control_shape)
        traits_extended = set(summary) in (trait_shape, control_shape)
        if set(summary) == control_shape:
            trait_fields['total_controls'] = 'controls'
        numeric_totals = (totals | (extra_totals if extended else set())
                          | (attack_totals if attack_extended else set())
                          | (set(trait_fields) if traits_extended else set()))
        for key in numeric_totals:
            integer(summary[key], 0, 2 ** 31 - 1, 'combination ' + key)
        seen = set()
        allowed = {'poison_catalyst', 'watch_echo', 'barrier_feedback', 'breach_momentum',
                   'native_inspiration', 'heart_bell', 'ward_bracer', 'clarity_charm',
                   'contagion_orb', 'metronome', 'bond_erosion', 'bond_combo',
                   'bond_guard', 'bond_inspiration'}
        if traits_extended:
            import arena_traits
            from combination_view import DEPTH_BOND_NAMES
            allowed.update(DEPTH_BOND_NAMES)
            allowed.update({'drain_fang', 'tide_shell', 'dew_charm', 'torrent_orb',
                            'pulse_band', 'relay_coil', 'grounding_cloak', 'storm_chime',
                            'life_orb', 'element_wet', 'element_conduct', 'element_bloom',
                            'arena_weather'})
            allowed.update(spec['id'] for spec in arena_traits.catalog(include_families=True))
        expected = {key: NAMES[key] for key in allowed}
        rows = sequence(summary['by_key'], len(expected), 'combination entries')
        row_fields = {'id', 'name', 'triggers', 'energy', 'shield', 'absorbed'}
        if extended:
            row_fields |= {'charges', 'damage', 'damage_absorbed', 'vulnerable'}
        if attack_extended:
            row_fields |= {'spreads', 'tempo_stacks', 'offense_buffs'}
        if traits_extended:
            row_fields |= set(trait_fields.values())
        numeric_fields = row_fields - {'id', 'name'}
        for row in rows:
            if not isinstance(row, dict) or set(row) != row_fields:
                raise ValueError('联动条目字段无效')
            key = row['id']
            if not isinstance(key, str) or key not in expected or key in seen or row['name'] != expected[key]:
                raise ValueError('联动条目未知或重复')
            seen.add(key)
            for count in numeric_fields:
                integer(row[count], 0, 2 ** 31 - 1, 'combination ' + count)
        fields = {'triggers': 'triggers', 'total_energy': 'energy',
                  'total_shield': 'shield', 'absorbed': 'absorbed'}
        if extended:
            fields.update({'total_charges': 'charges', 'total_damage': 'damage',
                           'damage_absorbed': 'damage_absorbed', 'total_vulnerable': 'vulnerable'})
        if attack_extended:
            fields.update({'total_spreads': 'spreads', 'total_tempo_stacks': 'tempo_stacks',
                           'total_offense_buffs': 'offense_buffs'})
        if traits_extended:
            fields.update(trait_fields)
        if any(summary[key] != sum(row[field] for row in rows) for key, field in fields.items()):
            raise ValueError('联动统计总量不一致')

    @staticmethod
    def _decode_arena_meta(raw):
        """Additive growth block: unlock snapshot + per-run challenge counters."""
        import arena
        import arena_traits
        import metagame
        if raw is None:
            return {'unlocks': {'augments': [], 'traits': []},
                    'run': {'kills': 0, 'bonds': [], 'combos': 0, 'streak': 0},
                    'new_challenges': []}
        if not isinstance(raw, dict) or set(raw) != {'unlocks', 'run', 'new_challenges'}:
            raise ValueError('竞技成长存档字段无效')
        unlocks = raw['unlocks']
        if not isinstance(unlocks, dict) or set(unlocks) != {'augments', 'traits'}:
            raise ValueError('竞技成长解锁字段无效')
        augments, traits = unlocks['augments'], unlocks['traits']
        if (not isinstance(augments, list) or len(augments) > len(arena.AUGMENT_LOCKS)
                or any(not isinstance(key, str) or key not in arena.AUGMENT_LOCKS for key in augments)
                or len(set(augments)) != len(augments)):
            raise ValueError('竞技成长海克斯解锁记录无效')
        if (not isinstance(traits, list) or len(traits) > len(arena_traits.TRAIT_LOCKS)
                or any(not isinstance(key, str) or key not in arena_traits.TRAIT_LOCKS for key in traits)
                or len(set(traits)) != len(traits)):
            raise ValueError('竞技成长特性解锁记录无效')
        run = raw['run']
        if not isinstance(run, dict) or set(run) != {'kills', 'bonds', 'combos', 'streak'}:
            raise ValueError('竞技成长对局统计字段无效')
        integer(run['kills'], 0, metagame.MAX_ARENA_KILLS_PER_RUN, 'arena run kills')
        integer(run['combos'], 0, metagame.MAX_ARENA_COMBOS_PER_BATTLE, 'arena run combos')
        integer(run['streak'], 0, metagame.MAX_ROUNDS, 'arena run streak')
        bonds = sequence(run['bonds'], metagame.MAX_ARENA_BONDS_PER_RUN, 'arena run bonds')
        if (any(not isinstance(bond, str) or not re.fullmatch(r'[A-Za-z_]{1,32}', bond)
                for bond in bonds) or len(set(bonds)) != len(bonds)):
            raise ValueError('竞技成长羁绊记录无效')
        challenge_ids = {challenge['id'] for challenge in metagame.ARENA_CHALLENGES}
        new_challenges = sequence(raw['new_challenges'], len(challenge_ids), 'arena new challenges')
        if (any(not isinstance(cid, str) or cid not in challenge_ids for cid in new_challenges)
                or len(set(new_challenges)) != len(new_challenges)):
            raise ValueError('竞技成长新完成挑战记录无效')
        return {'unlocks': {'augments': sorted(augments), 'traits': sorted(traits)},
                'run': {'kills': run['kills'], 'bonds': sorted(bonds),
                        'combos': run['combos'], 'streak': run['streak']},
                'new_challenges': list(new_challenges)}

    def _decode_arena(self, state, data, migrating=False, migrating_components=False,
                      pre_synergy=False, reroll_required=False, research_required=False):
        import arena
        raw = data.get('arena')
        fields = {'pending', 'selected'} if migrating else {'pending', 'selected', 'loot', 'loot_start'}
        component_fields = {'component_choices', 'component_choice_start'}
        if not isinstance(raw, dict):
            raise ValueError('竞技强化存档结构无效')
        # The growth meta block is additive (kills/mvp-style): predecessors
        # simply omit it and decode with defaults; a forged block must validate.
        meta = self._decode_arena_meta(raw.get('meta'))
        is_depth = getattr(state, 'is_depth', False)
        if is_depth != ('draft' in raw):
            raise ValueError('选秀记录与竞技规则不一致')
        if is_depth:
            state.arena_draft = self._decode_draft(state, raw['draft'])
            opp_form = raw.get('opponent_formation')
            if opp_form is not None:
                import arena_depth as _ad
                if not isinstance(opp_form, str) or opp_form not in _ad.FORMATIONS:
                    raise ValueError('对手阵型快照无效')
            state.opponent_formation = opp_form
        elif 'opponent_formation' in raw:
            raise ValueError('非深度版存档不能包含对手阵型快照')
        core = set(raw) - {'meta', 'research', 'draft', 'opponent_formation'}
        if core == fields and migrating_components:
            # Only a known predecessor may omit both new fields. Partial fields
            # and a current-rules snapshot are never treated as an old save.
            legacy_components = True
        elif core == fields | component_fields:
            legacy_components = False
        else:
            raise ValueError('竞技强化存档结构无效')
        import arena_research
        research_raw = raw.get('research')
        if research_required and research_raw is None:
            raise ValueError('当前存档缺少战术研习账本')
        if not research_required and research_raw is not None:
            raise ValueError('旧版存档不能包含战术研习账本')
        state.arena_research = (arena_research.validate_history(
            arena_research.normalize_state(research_raw), state.round_no, state.phase)
            if research_raw is not None else arena_research.initial_state())
        milestones = (1, 7, 13)
        available = sum(r <= state.round_no for r in milestones)
        rows = sequence(raw['selected'], 8, 'selected augments')
        if len(rows) != 8:
            raise ValueError('竞技强化需要完整八个席位')
        for seat, selected in zip(state.seats, rows):
            keys = sequence(selected, available, 'selected augment ids')
            if any(not isinstance(key, str) or key not in (arena.ALL_AUGMENTS if is_depth else arena.AUGMENTS)
                   for key in keys) or len(keys) != len(set(keys)):
                raise ValueError('竞技强化未知或重复')
            seat.arena_augments_selected = [arena.augment_view(key) for key in keys]
        pending = sequence(raw['pending'], 1, 'pending augments')
        rebuilt = []
        for row in pending:
            if not isinstance(row, dict) or not {'id', 'round', 'options'} <= set(row):
                raise ValueError('待选竞技强化字段无效')
            if reroll_required:
                if set(row) != {'id', 'round', 'options', 'rerolled'} or type(row['rerolled']) is not bool:
                    raise ValueError('待选竞技强化缺少刷新标记')
            elif set(row) != {'id', 'round', 'options'}:
                # Older verified builds never wrote the flag; it decodes as
                # still refreshable and must not be forged into old saves.
                raise ValueError('旧版存档不能伪造海克斯刷新标记')
            round_no = integer(row['round'], 1, state.round_no, 'augment round')
            if (round_no not in milestones or round_no != state.round_no or row['id'] != f'augment-r{round_no}'
                    or state.phase != 'prep' or not state.player.alive):
                raise ValueError('待选竞技强化生命周期无效')
            keys = sequence(row['options'], 3, 'augment options')
            used = {a['id'] for a in state.player.arena_augments_selected}
            if (len(keys) != 3 or any(not isinstance(key, str)
                                      or key not in (arena.ALL_AUGMENTS if is_depth else arena.AUGMENTS)
                                      or key in used for key in keys)
                    or len(keys) != len(set(keys))):
                raise ValueError('竞技强化候选无效')
            rebuilt.append({'id': row['id'], 'round': round_no,
                            'options': [arena.augment_view(key) for key in keys],
                            'rerolled': row.get('rerolled', False)})
        if state.player.alive and len(state.player.arena_augments_selected) + len(pending) != available:
            raise ValueError('竞技强化领取进度无效')
        for seat in state.bots:
            if seat.alive and len(seat.arena_augments_selected) != available:
                raise ValueError('机器人竞技强化领取进度无效')
        # Locked candidates enter only the recorded player unlocks; bots never.
        unlocked_augments = set(meta['unlocks']['augments'])
        for seat in state.seats:
            keys = [a['id'] for a in seat.arena_augments_selected]
            locked = [key for key in keys if key in arena.AUGMENT_LOCKS]
            if seat is not state.player and locked:
                raise ValueError('机器人不能包含挑战解锁的海克斯')
            if any(key not in unlocked_augments for key in locked):
                raise ValueError('挑战解锁的海克斯缺少解锁记录')
        for row in rebuilt:
            if any(option['id'] in arena.AUGMENT_LOCKS and option['id'] not in unlocked_augments
                   for option in row['options']):
                raise ValueError('待选竞技强化包含未解锁的挑战海克斯')
        import arena_traits
        unlocked_traits = set(meta['unlocks']['traits'])
        for seat in state.seats:
            for owned in seat.all_pieces():
                trait = getattr(owned, 'arena_trait', None)
                if trait in arena_traits.TRAIT_LOCKS and trait not in unlocked_traits:
                    raise ValueError('挑战解锁的特性缺少解锁记录')
        state.arena_unlocks = meta['unlocks']
        state.arena_run = meta['run']
        state.arena_new_challenges = meta['new_challenges']
        state.arena_augments_pending = rebuilt
        if migrating:
            state.arena_loot_start = state.round_no + (state.phase != 'prep')
            state.save_warning = '已升级为三排战场，原后排保留在第三排；新回合开始发放战利品。'
        else:
            self._decode_arena_loot(state, raw, pre_synergy)
        if legacy_components:
            # Never manufacture a supply for an already settled milestone.
            state.arena_component_choices = []
            state.arena_component_choice_start = state.round_no + (state.phase != 'prep')
        else:
            self._decode_arena_component_choices(state, raw)

    @staticmethod
    def _decode_depth_seat(counters):
        """Per-seat arena_v2 state. Keys added later default when absent."""
        import arena_depth
        numeric = ('free_refreshes', 'relief', 'sims', 'targeted', 'fast_track', 'awakened', 'climate_swap')
        known = set(numeric) | {'draft_uid', 'order', 'quests', 'quests_done', 'chase'}
        if not isinstance(counters, dict) or not {'free_refreshes', 'relief', 'sims'} <= set(counters) \
                or set(counters) - known:
            raise ValueError('深度竞技席位计数无效')
        state = {key: integer(counters.get(key, 0), 0, 100, key) for key in numeric}
        draft_uid = counters.get('draft_uid')
        if draft_uid is not None and (not isinstance(draft_uid, str)
                                      or not re.fullmatch(r'u[0-9]{8}', draft_uid)):
            raise ValueError('选秀棋子编号无效')
        state['draft_uid'] = draft_uid
        order = counters.get('order', 'none')
        if order not in arena_depth.ORDERS:
            raise ValueError('战术指令无效')
        state['order'] = order
        rules = {rule[1] for rule in arena_depth.BOND_RULES.values()}
        quests = counters.get('quests', {})
        done = counters.get('quests_done', [])
        if (not isinstance(quests, dict) or any(k not in rules for k in quests)
                or not isinstance(done, list) or any(k not in rules for k in done)
                or len(set(done)) != len(done)):
            raise ValueError('羁绊任务记录无效')
        state['quests'] = {k: integer(v, 0, 100, 'quest') for k, v in quests.items()}
        state['quests_done'] = list(done)
        if 'chase' in counters:
            import arena_families
            chase = counters['chase']
            if (not isinstance(chase, list) or len(chase) > 2 or len(set(chase)) != len(chase)
                    or any(type(f) is not int or f not in arena_families.FAMILIES or f in arena_families.RARE
                           for f in chase)):
                raise ValueError('追星记录无效')
            state['chase'] = list(chase)
        return state

    @staticmethod
    def _decode_draft(state, raw):
        if raw is None:
            return None
        if not isinstance(raw, dict) or set(raw) != {'round', 'options', 'order', 'status'}:
            raise ValueError('选秀记录字段无效')
        import arena_session
        round_no = integer(raw['round'], 1, state.round_no, 'draft round')
        if round_no not in arena_session.DRAFT_ROUNDS or raw['status'] not in ('pending', 'done'):
            raise ValueError('选秀轮次或状态无效')
        if raw['status'] == 'pending' and (round_no != state.round_no or state.phase != 'prep'):
            raise ValueError('选秀生命周期无效')
        order = sequence(raw['order'], 8, 'draft order')
        if len(set(order)) != len(order) or any(type(n) is not int or not 0 <= n < 8 for n in order):
            raise ValueError('选秀顺序无效')
        options = []
        for index, option in enumerate(sequence(raw['options'], 8, 'draft options')):
            if not isinstance(option, dict) or set(option) != {'index', 'family', 'species', 'name',
                                                                'cost', 'reward', 'taken_by'}:
                raise ValueError('选秀选项字段无效')
            from arena_families import FAMILIES
            if option['index'] != index or option['family'] not in FAMILIES:
                raise ValueError('选秀选项无效')
            taken = option['taken_by']
            if taken is not None and (type(taken) is not int or not -1 <= taken < 8):
                raise ValueError('选秀归属无效')
            from arena_rewards import reward_view
            reward_view(option['reward'])
            options.append(copy.deepcopy(option))
        return {'round': round_no, 'options': options, 'order': list(order), 'status': raw['status']}

    def _decode_arena_component_choices(self, state, raw):
        import items
        from arena_rewards import COMPONENT_CHOICE_ROUNDS
        start = integer(raw['component_choice_start'], state.arena_loot_start,
                        state.round_no + 1, 'component choice start')
        ledger = sequence(raw['component_choices'], 8 * len(COMPONENT_CHOICE_ROUNDS),
                          'component choices')
        settled_round = state.round_no - (state.phase == 'prep')
        eligible = {(row['round'], row['seat']) for row in state.arena_loot
                    if start <= row['round'] <= settled_round
                    and row['round'] in COMPONENT_CHOICE_ROUNDS}
        seen = set()
        previous_round = 0
        fields = {'id', 'round', 'seat', 'options', 'status', 'choice', 'closed_reason'}
        for row in ledger:
            if not isinstance(row, dict) or set(row) != fields:
                raise ValueError('阶段组件补给字段无效')
            round_no = integer(row['round'], start, settled_round, 'component choice round')
            seat_id = integer(row['seat'], 0, 7, 'component choice seat')
            key = (round_no, seat_id)
            if (round_no not in COMPONENT_CHOICE_ROUNDS or key not in eligible or key in seen
                    or round_no < previous_round
                    or row['id'] != f'{state.run_id}:r{round_no}:s{seat_id}:component'):
                raise ValueError('阶段组件补给编号、轮次或参赛记录无效')
            seen.add(key)
            previous_round = round_no
            if not isinstance(row['options'], list) or row['options'] != list(items.COMPONENT_ORDER):
                raise ValueError('阶段组件补给必须包含完整且顺序固定的八种组件')
            status, choice, reason = row['status'], row['choice'], row['closed_reason']
            if status == 'pending':
                if (seat_id != 0 or choice is not None or reason is not None
                        or not state.player.alive or state.phase == 'over'):
                    raise ValueError('待选阶段组件补给生命周期无效')
            elif status == 'claimed':
                if not isinstance(choice, str) or choice not in row['options'] or reason is not None:
                    raise ValueError('阶段组件补给领取记录无效')
            elif status == 'closed':
                if (seat_id != 0 or choice is not None
                        or not (reason == 'eliminated' and not state.player.alive
                                or reason == 'run_finished' and state.phase == 'over')):
                    raise ValueError('阶段组件补给关闭记录无效')
            else:
                raise ValueError('阶段组件补给状态无效')
        if seen != eligible:
            raise ValueError('阶段组件补给缺少已结算参赛席位的记录')
        state.arena_component_choice_start = start
        state.arena_component_choices = copy.deepcopy(ledger)

    def _decode_arena_loot(self, state, raw, pre_synergy=False):
        from arena_rewards import reward_view
        state.arena_loot_start = integer(raw['loot_start'], 1, state.round_no + 1, 'loot start')
        ledger = sequence(raw['loot'], 8 * state.round_no, 'round loot')
        ids = set()
        for row in ledger:
            if not isinstance(row, dict) or set(row) != {'id', 'round', 'seat', 'result', 'grants'}:
                raise ValueError('回合奖励记录字段无效')
            round_no = integer(row['round'], state.arena_loot_start, state.round_no, 'loot round')
            seat_id = integer(row['seat'], 0, 7, 'loot seat')
            if row['id'] != f'{state.run_id}:r{round_no}:s{seat_id}:loot' or row['id'] in ids:
                raise ValueError('回合奖励编号无效或重复')
            if round_no == state.round_no and state.phase == 'prep':
                raise ValueError('准备阶段不能提前发放本轮奖励')
            ids.add(row['id'])
            if row['result'] not in ('win', 'loss', 'draw'):
                raise ValueError('回合奖励胜负无效')
            grants = sequence(row['grants'], 2, 'loot grants')
            if getattr(state, 'is_depth', False):
                # arena_v2: one grant per battle; a lost battle may add one loss-streak component.
                if not (len(grants) == 1 or len(grants) == 2 and row['result'] == 'loss'
                        and grants[1].get('kind') == 'component'):
                    raise ValueError('回合奖励数量与胜负不一致')
            elif len(grants) != (2 if row['result'] == 'win' else 1):
                raise ValueError('回合奖励数量与胜负不一致')
            for grant in grants:
                if not isinstance(grant, dict) or set(grant) != {'kind', 'key'}:
                    raise ValueError('奖励物品字段无效')
                reward_view(grant)
                if pre_synergy and ((grant['kind'] == 'item' and grant['key'] not in PRE_SYNERGY_ITEMS)
                                    or (grant['kind'] == 'technique'
                                        and grant['key'] not in PRE_SYNERGY_TECHNIQUES)):
                    raise ValueError('旧版竞技奖励包含新增道具或技能机')
        state.arena_loot = copy.deepcopy(ledger)

    def _decode_tactics(self, state, data):
        import demo
        import techniques
        import tactics
        if tactics.enabled(state.ruleset) and state.expedition is None:
            raise ValueError('战术远征缺少主搭档配置')
        configurations = sequence(data['tactical'], 8, 'tactical')
        if len(configurations) != 8:
            raise ValueError('战术配置需要完整八个席位')
        for seat, config in zip(state.seats, configurations):
            try:
                state.validate_tactical(seat, config)
            except demo.DemoError as exc:
                raise ValueError(str(exc)) from exc
        state.tactical = copy.deepcopy(configurations)
        rewards = sequence(data['rewards'], 48, 'rewards')
        if not tactics.enabled(state.ruleset) and rewards:
            raise ValueError('旧规则不能包含战术待领奖励')
        reward_ids = set()
        for row in rewards:
            if not isinstance(row, dict) or set(row) != {
                    'id', 'seat', 'round', 'kind', 'status', 'options', 'choice', 'closed_reason'}:
                raise ValueError('待领奖励字段无效')
            seat_id = integer(row['seat'], 0, 7, 'reward seat')
            round_no = integer(row['round'], 5, state.round_no, 'reward round')
            expected_id = f'{state.run_id}:r{round_no}:s{seat_id}:technique'
            if round_no % 5 or row['id'] != expected_id or row['id'] in reward_ids or row['kind'] != 'technique':
                raise ValueError('待领奖励编号无效或重复')
            reward_ids.add(row['id'])
            options = sequence(row['options'], 3, 'reward options')
            if (len(options) != 3 or any(type(option) is not str for option in options)
                    or len(set(options)) != 3 or set(options) - set(techniques.ids_for(state.ruleset))):
                raise ValueError('奖励候选无效')
            status, choice, reason = row['status'], row['choice'], row['closed_reason']
            if status == 'pending':
                if (choice is not None or reason is not None or not state.seats[seat_id].alive
                        or state.phase == 'over' or round_no < state.round_no - 1
                        or round_no < state.round_no and state.phase != 'prep'):
                    raise ValueError('待领奖励生命周期无效')
            elif status == 'claimed':
                if choice not in options or reason is not None:
                    raise ValueError('奖励领取记录无效')
            elif status == 'closed':
                if not (choice == 'skip' and reason == 'skipped' or choice is None and reason in ('terminal', 'eliminated')):
                    raise ValueError('奖励关闭记录无效')
            else:
                raise ValueError('奖励状态无效')
        state.rewards = copy.deepcopy(rewards)
        config = data['opponent_tactics']
        if config is None:
            if tactics.enabled(state.ruleset) and state.opponent_comp is not None:
                raise ValueError('缺少对手战术快照')
            return
        if not tactics.enabled(state.ruleset) or state.opponent_comp is None:
            raise ValueError('对手战术快照不适用')
        if not isinstance(config, dict) or set(config) != {'guard', 'weather'}:
            raise ValueError('对手战术快照字段无效')
        count = len(state.opponent_comp)
        learned = state.opponent_learned or [None] * count
        for kind, fields in (('guard', {'source', 'target'}), ('weather', {'source'})):
            entry = config[kind]
            if entry is None:
                continue
            if not isinstance(entry, dict) or set(entry) != fields:
                raise ValueError('对手战术快照内容无效')
            for index in entry.values():
                integer(index, 0, count - 1, 'opponent tactic index')
            technique = learned[entry['source']]
            if kind == 'weather' and technique not in ('sunny_day', 'rain_dance'):
                raise ValueError('对手天气手教学不符')
            if kind == 'guard':
                a, b = entry['source'], entry['target']
                if technique != 'guard' or abs(a % 6 - b % 6) + abs(a // 6 - b // 6) != 1:
                    raise ValueError('对手护卫教学或相邻关系无效')
        state.opponent_tactics = copy.deepcopy(config)
