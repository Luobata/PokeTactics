"""Opt-in, small-pool arena rules. Classic species evolution is unchanged."""
import copy

from data import pokedex
from roster import Piece, LEVEL_BY_TIER, MELEE, RANGED
import techniques
import rng as rng_mod

RULESET = 'arena_v1'
DEPTH_RULESET = 'arena_v2'
KEYWORD_RULESET = 'arena_v3'
ROUTE_RULESET = 'arena_v4'
DEPTH_RULESETS = (DEPTH_RULESET, KEYWORD_RULESET, ROUTE_RULESET)
RULESETS = (RULESET, DEPTH_RULESET, KEYWORD_RULESET, ROUTE_RULESET)
ROLE_NAMES = {'attack': '攻击型', 'defense': '防守型', 'support': '辅助型'}
ROLE_DESCRIPTIONS = {
    'attack': '攻击与特攻提高 12%，专注输出；需要队友保护。',
    'defense': '生命提高 25%，受到伤害降低 18%，攻击与特攻降低 15%；在前排持续消耗。',
    'support': '攻击与特攻降低 20%；可行动时每秒获得 4 能量。本命技能分为治疗、护盾、净化、充能与救援，援护技能无需先攻击敌人。',
}
# arena_v4 (docs/83): four-axis panel and recalibrated role multipliers (combat.ROLE_V4).
ROLE_DESCRIPTIONS_V4 = {
    'attack': '攻击提高 15%、生命提高 5%，专注输出；需要队友保护。',
    'defense': '生命提高 5%，受到伤害降低 7%，攻击降低 15%；在前排承受火力。',
    'support': '生命提高 30%、攻击提高 10%；可行动时每秒获得 4 能量。本命技能分为治疗、护盾、净化、充能与救援，援护技能无需先攻击敌人。',
}
# Keep the original pool explicit so verified old saves can add new stock once.
ORIGINAL_ROSTER = {
    26: (1, 'attack'), 68: (1, 'attack'), 31: (1, 'defense'), 76: (1, 'defense'),
    40: (1, 'support'), 12: (1, 'support'),
    34: (2, 'attack'), 94: (2, 'attack'), 59: (2, 'defense'), 73: (2, 'defense'),
    36: (2, 'support'), 45: (2, 'support'),
    6: (3, 'attack'), 65: (3, 'attack'), 9: (3, 'defense'), 80: (3, 'defense'),
    3: (3, 'support'), 121: (3, 'support'),
}
EXPANSION_ROSTER = {
    95: (1, 'defense'), 106: (1, 'attack'), 108: (1, 'support'), 114: (1, 'defense'),
    113: (2, 'support'), 122: (2, 'support'), 125: (2, 'attack'), 127: (2, 'attack'),
    123: (3, 'attack'), 128: (3, 'defense'), 131: (3, 'support'), 142: (3, 'attack'),
}
GEN2_ROSTER = {
    162: (1, 'attack'), 211: (1, 'attack'), 195: (1, 'defense'), 237: (1, 'defense'),
    164: (1, 'support'), 171: (1, 'support'),
    181: (2, 'attack'), 196: (2, 'attack'), 214: (2, 'attack'), 197: (2, 'defense'),
    208: (2, 'defense'), 242: (2, 'support'),
    157: (3, 'attack'), 212: (3, 'attack'), 230: (3, 'attack'), 160: (3, 'defense'),
    248: (3, 'defense'), 154: (3, 'support'),
}
# Rebalance additions (docs/49): activate the dead dragon/ghost bond groups and
# thicken ice/dark/steel. Gen2 members keep their species in pokemon_gen2.json;
# 149 joins the legendary tier below as the 600-BST pseudo-legendary.
REBALANCE_ROSTER = {
    93: (2, 'attack'), 124: (2, 'attack'), 148: (2, 'support'),
    198: (2, 'attack'), 200: (2, 'attack'), 215: (2, 'attack'),
    91: (3, 'defense'), 227: (3, 'defense'),
}
# Legendary tier (docs/12 §1): the three birds at 4-cost, Mewtwo/Mew at 5-cost.
# One legendary at most per seat (board + bench), regardless of species; the
# limit makes collecting three copies of one species impossible, so legendaries
# never star up and combine() needs no special case.
LEGENDARY_ROSTER = {
    144: (4, 'attack'), 145: (4, 'attack'), 146: (4, 'attack'),
    150: (5, 'attack'), 151: (5, 'attack'), 149: (5, 'attack'),
}
LEGENDARY = frozenset(LEGENDARY_ROSTER)
ROSTER = {**ORIGINAL_ROSTER, **EXPANSION_ROSTER, **GEN2_ROSTER, **LEGENDARY_ROSTER,
          **REBALANCE_ROSTER}
POOL_BY_COST = {1: 20, 2: 16, 3: 10, 4: 10, 5: 8}
PVE_WAVES = ((76, 76), (68, 68, 12), (31, 34, 73, 40),
             (9, 9, 65, 36), (59, 59, 6, 6, 3), (9, 9, 6, 6, 65, 121))
PVE_LABELS = ('滚石试炼', '四臂试炼', '毒刺试炼', '水炮试炼', '火焰试炼', '进化精英试炼')
AUGMENTS = {
    'sharp_focus': {'name': '精准火力', 'scope': 'team', 'brief': '全队攻击与特攻 +12%', 'description': '全队攻击与特攻提高 12%。'},
    'iron_wall': {'name': '坚不可摧', 'scope': 'team', 'brief': '全队额外减伤 8%（与其他减伤相乘）', 'description': '全队额外减伤 8%，与其他减伤相乘。'},
    'first_aid': {'name': '急救花园', 'scope': 'support', 'brief': '辅助型每次团队回复量 +30%', 'description': '辅助型的每次团队回复量提高 30%。'},
    'vitality': {'name': '生命之泉', 'scope': 'team', 'brief': '全队最大生命 +15%', 'description': '全队最大生命提高 15%。'},
    'quick_step': {'name': '迅捷步伐', 'scope': 'team', 'brief': '全队攻击速度 +12%', 'description': '全队攻击速度提高 12%。'},
    'mana_flow': {'name': '能量涌动', 'scope': 'team', 'brief': '全队开战能量 +20', 'description': '全队开战时获得 20 点能量，更早施放招式。'},
    'poison_catalyst': {'name': '毒性催化', 'scope': 'team', 'brief': '条件触发：原生技能主命中施法前已中毒目标并造成实际生命损失后，施法者回 8 能量', 'description': '原生技能主命中对施法前已中毒的目标造成实际生命损失后，施法者获得 8 能量；每只冷却 2 秒、每战最多 3 次。教学、毒伤和侧击不触发。'},
    'watch_echo': {'name': '守望回响', 'scope': 'team', 'brief': '条件触发：辅助原生技能有效治疗队友后，为两格内能量最高的攻击型队友回 8 能量', 'description': '辅助原生技能有效治疗其他队友后，为两格内未满能量、能量最高的攻击型队友补 8 能量；每名辅助冷却 4 秒、每战最多 3 次。被动回复和睡觉不触发。'},
    'barrier_feedback': {'name': '屏障回流', 'shield_threshold': .05, 'energy': 8,
                         'cooldown': 4., 'limit': 3, 'scope': 'team',
                         'brief': '条件触发：供盾实吸累计达受盾者最大生命 5%，为施盾者回 8 能量',
                         'description': '自己提供给其他队友的护盾实际吸收累计达到受盾者最大生命的 5%，为施盾者补 8 能量。同一连续护盾周期最多触发一次，更强覆盾不重置资格；每名施盾者冷却 4 秒、每战最多 3 次。自盾、已阵亡或满能量的施盾者无收益。'},
    'native_inspiration': {'name': '充能鼓舞', 'damage_bonus': .25, 'duration': 3.,
                           'cooldown': 5., 'limit': 3, 'scope': 'team',
                           'brief': '条件触发：收到其他友军本命回能后，3 秒直接攻击伤害 +25%',
                           'description': '实际收到其他友军本命技能回能后，直接攻击伤害提高 25%，持续 3 秒；每只受益宝可梦冷却 5 秒、每战最多 3 次。强化普攻、攻击技能及按正常直接命中结算的反击，不强化毒伤、岩钉或治疗。不叠加；自回能、普攻回能、教学及其他海克斯回能不触发。'},
    'breach_momentum': {'name': '乘隙追击', 'vulnerability': .12, 'duration': 4.,
                        'cooldown': 4., 'limit': 3, 'scope': 'team',
                        'brief': '条件触发：原生技能或吼叫击退存活敌人后，其受伤 +12% 持续 4 秒',
                        'description': '原生技能或吼叫成功把存活敌人击退后，使其受到的伤害提高 12%、持续 4 秒。每名推动者冷却 4 秒、每战最多 3 次。移动、救援、闪现及被边界或堵路阻止的击退不触发，当前技能不能吃到自己新施加的易伤。'},
    'growth_mark': {'name': '成长印记', 'scope': 'team', 'brief': '成长型：每过一轮全队攻击与特攻 +2%，至多 +10%',
                    'description': '成长型：选取后每经过一轮，全队攻击与特攻提高 2%，最多叠加 5 层（+10%）。'},
    'growth_bulwark': {'name': '积蓄力量', 'scope': 'team', 'brief': '成长型：每过一轮全队最大生命 +2%，至多 +10%',
                       'description': '成长型：选取后每经过一轮，全队最大生命提高 2%，最多叠加 5 层（+10%）。'},
    'war_drum': {'name': '战鼓催征', 'scope': 'team', 'brief': '成长型：全队攻速 +1%×当前轮数，第 12 轮封顶 +12%',
                 'description': '成长型：全队攻击速度提高 1%×当前轮数，第 12 轮起封顶（+12%）。'},
    'xp_doctrine': {'name': '经验学说', 'scope': 'economy', 'brief': '每轮开始自动获得经验',
                    'description': '成长型：选取后的每轮开始自动获得 1 点经验；持有满 6 轮后改为每轮 2 点。'},
    'war_banner': {'name': '战旗高扬', 'scope': 'team', 'brief': '全队攻击与特攻 +6% · 攻速 +6%',
                   'description': '全队攻击与特攻提高 6%，攻击速度提高 6%。完成竞技挑战「竞技首秀」后进入候选池。'},
    'deep_reserves': {'name': '深厚储备', 'scope': 'team', 'brief': '全队最大生命 +8% · 开战能量 +10',
                      'description': '全队最大生命提高 8%，开战时获得 10 点能量。完成竞技挑战「竞技场冠军」后进入候选池。'},
}
import arena_depth as _depth  # noqa: E402
# Every key a Battle may receive: v1 panels plus arena_v2 rule augments.
ALL_AUGMENTS = {**AUGMENTS, **{key: {k: v for k, v in spec.items() if k != 'tags'}
                               for key, spec in _depth.AUGMENTS.items()}}
# Challenge-locked candidates: an option unlock for future runs, never a
# permanent buff. Bots always draw from the base pool; the player's pool gains
# unlocked entries from the run-start profile snapshot (session.arena_unlocks).
AUGMENT_LOCKS = {'war_banner': 'arena_first_finish', 'deep_reserves': 'arena_first_win'}
AUGMENT_MILESTONES = (1, 7, 13)
# Growth augments derive every bonus from the pick milestone index and the
# current round, so no per-round hook or extra ledger ever reaches the save.
GROWTH_STAT_KEYS = frozenset({'growth_mark', 'growth_bulwark'})
GROWTH_STAT_STEP = .02
GROWTH_STAT_CAP = 5
WAR_DRUM_STEP = .01
WAR_DRUM_CAP_ROUND = 12
XP_DOCTRINE_STEP_ROUNDS = 6
GROWTH_KEYS = frozenset({'growth_mark', 'growth_bulwark', 'war_drum', 'xp_doctrine'})
GROWTH_STACK_LIMIT = WAR_DRUM_CAP_ROUND


def augment_view(key):
    if key not in ALL_AUGMENTS:
        raise ValueError('未知海克斯强化')
    view = {'id': key, **copy.deepcopy(ALL_AUGMENTS[key])}
    if key in _depth.AUGMENTS or key in _depth.AUGMENT_TAGS:
        view['tags'] = list(_depth.augment_tags(key))
    return view


def build_templates():
    dex = pokedex()
    result = {}
    for sid, (cost, role) in ROSTER.items():
        move = dex.signature_move(sid)
        base = dex.species_record(sid)['base']
        distance = RANGED if role == 'support' or base['special_attack'] > base['attack'] else MELEE
        p = Piece(sid, cost, LEVEL_BY_TIER[cost], move_id=move and move['id'], distance=distance)
        p.star, p.shiny, p.role_key = 1, False, role
        result[sid] = p
    return result


def pool_cap(species_id):
    return POOL_BY_COST[ROSTER[species_id][0]]


def holds_legendary(owned_pieces):
    """限一判定：场上 + 备战席（含商店格不算持有）已有一只传说精灵。"""
    from arena_families import rare_piece
    return any(rare_piece(owned.piece) for owned in owned_pieces)


def pool_caps():
    return {sid: pool_cap(sid) for sid in ROSTER}


def technique_catalog(ruleset=None):
    return [{**t, 'cost': 2} for t in techniques.catalog(ruleset or RULESET)]


def init_seat(seat):
    seat.arena_augments_selected = []
    seat.inventory.finished.append('sash')
    seat.inventory.add_component('band')
    seat.inventory.add_component('magnet')


def _keys(seat):
    return [a['id'] if isinstance(a, dict) else a for a in seat.arena_augments_selected]


def augment_pool(session, seat):
    """Unclaimed candidates for one seat; locked entries need the player's unlocks."""
    locked = set(AUGMENT_LOCKS)
    if seat is session.player:
        locked -= set(getattr(session, 'arena_unlocks', {}).get('augments', ()))
    if getattr(session, 'ruleset', RULESET) in DEPTH_RULESETS:
        pool = (set(AUGMENTS) - _depth.V2_EXCLUDED) | set(_depth.AUGMENTS)
        return sorted(pool - set(_keys(seat)) - locked)
    return sorted(set(AUGMENTS) - set(_keys(seat)) - locked)


def growth_stacks(seat, round_no):
    """Live growth values; the pick milestone index fixes the elapsed rounds."""
    stacks = {}
    for index, key in enumerate(_keys(seat)):
        elapsed = max(0, round_no - AUGMENT_MILESTONES[index])
        if key in GROWTH_STAT_KEYS:
            stacks[key] = min(GROWTH_STAT_CAP, elapsed)
        elif key == 'war_drum':
            stacks[key] = min(WAR_DRUM_CAP_ROUND, max(0, round_no))
        elif key == 'xp_doctrine':
            stacks[key] = 2 if elapsed >= XP_DOCTRINE_STEP_ROUNDS else 1
    return stacks


def augment_status(session, seat, key):
    """Panel view: static augments stay verbatim; growth augments show live strength."""
    view = augment_view(key)
    stacks = growth_stacks(seat, session.round_no)
    cap = int(round(GROWTH_STAT_CAP * GROWTH_STAT_STEP * 100))
    if key in GROWTH_STAT_KEYS:
        current = int(round(stacks[key] * GROWTH_STAT_STEP * 100))
        view['current'] = f'当前 +{current}%（{stacks[key]}/{GROWTH_STAT_CAP} 层，上限 +{cap}%）'
    elif key == 'war_drum':
        view['current'] = (f'当前 +{stacks[key]}% 攻速'
                           f'（第 {WAR_DRUM_CAP_ROUND} 轮起封顶 +{WAR_DRUM_CAP_ROUND}%）')
    elif key == 'xp_doctrine':
        view['current'] = f'当前每轮开始 +{stacks[key]} 经验'
    return view


def _grant_bonus_xp(level, xp, amount):
    import economy
    xp += amount
    while True:
        need = economy.xp_to_next(level)
        if need is None or xp < need:
            return level, xp
        xp -= need
        level += 1


def begin_round(session):
    r = session.round_no
    # 经验学说在本轮三选一发放之前结算，本轮刚选取的从下一轮开始收益。
    for seat in session.seats:
        if seat.alive and 'xp_doctrine' in _keys(seat):
            seat.level, seat.xp = _grant_bonus_xp(seat.level, seat.xp,
                                                  growth_stacks(seat, r)['xp_doctrine'])
    if r in AUGMENT_MILESTONES:
        for seat in session.seats:
            if not seat.alive:
                continue
            available = augment_pool(session, seat)
            rng = rng_mod.derive(session.seed, r, 'bots', 8000 + seat.seat)
            options = [augment_view(k) for k in rng.sample(available, 3)]
            if seat is session.player:
                session.arena_augments_pending = [{'id': f'augment-r{r}', 'round': r, 'options': options,
                                                   'rerolled': False}]
            elif session.ruleset in DEPTH_RULESETS:
                choice = bot_augment_choice(seat, options)
                seat.arena_augments_selected.append(choice)
                import arena_session
                arena_session.on_augment_claimed(session, seat, choice['id'])
            else:
                seat.arena_augments_selected.append(options[rng.randrange(3)])
    # One paid teaching per AI per round, after purchasing and deployment.
    for seat in session.bots:
        if not seat.alive:
            continue
        if seat.gold >= 2:
            owned, key = bot_teaching_choice(seat.board, session.ruleset)
            if owned is not None:
                owned.technique = key
                seat.gold -= 2
        rain = any(owned.technique == 'rain_dance' for owned in seat.board)
        for owned in seat.all_pieces():
            sid = owned.piece.species_id
            if sid == 34:
                owned.arena_trait = 'trait_sheer_force' if owned.item == 'life_orb' else None
            elif sid == 9:
                owned.arena_trait = 'trait_rain_dish' if rain else None


def augment_signals(seat):
    """Visible team facts the augment scorer reads (board first, bench when empty)."""
    pieces = [owned.piece for owned in seat.board] or [owned.piece for owned in seat.bench]
    roles = [getattr(p, 'role_key', 'attack') for p in pieces]
    melee = sum(1 for p in pieces if getattr(p, 'distance', None) == MELEE)
    import arena_bonds
    return {'pieces': pieces, 'roles': roles, 'melee': melee, 'ranged': len(pieces) - melee,
            'counts': arena_bonds.count(pieces), 'finished': len(seat.inventory.finished),
            'level': seat.level}


def augment_fit(seat, key, signals=None):
    """Bot score for one augment plus the human reasons behind each term.

    The numeric value is exactly what arena_v2 bots maximise (golden-checked);
    the reasons let the prep UI explain the same read-out to the player."""
    s = signals or augment_signals(seat)
    tags = set(_depth.augment_tags(key))
    roles, counts = s['roles'], s['counts']
    value = 1.
    reasons = []

    def term(tag, bonus, ok, good, bad):
        nonlocal value
        if tag not in tags:
            return
        value += bonus * ok
        reasons.append((good if ok else bad, bool(ok)))

    term('melee', 2., s['melee'] >= 3, f'你有 {s["melee"]} 只近战 → 全员触发',
         f'近战只有 {s["melee"]} 只（3 只起才划算）')
    term('ranged', 2., s['ranged'] >= 3, f'你有 {s["ranged"]} 只远程 → 全员吃到加成',
         f'远程只有 {s["ranged"]} 只（3 只起才划算）')
    term('support', 1.5, roles.count('support') >= 2, f'{roles.count("support")} 名辅助型可以触发',
         f'辅助型只有 {roles.count("support")} 名（2 名起才稳定）')
    term('frontline', 1.5, roles.count('defense') >= 2, f'{roles.count("defense")} 名防守型站前排',
         f'防守型只有 {roles.count("defense")} 名（2 名起才划算）')
    pairs = sum(1 for n in counts.values() if n >= 2)
    term('bonds', 1.5, pairs >= 3, f'{pairs} 组属性已有 2 名成员 → 每组 +1',
         f'只有 {pairs} 组属性凑到 2 名（3 组起才划算）')
    term('poison', 1., counts.get('POISON', 0) >= 2, f'毒系 {counts.get("POISON", 0)} 名 → 中毒稳定',
         f'毒系只有 {counts.get("POISON", 0)} 名')
    term('items', 1., s['finished'] >= 2, f'仓库 {s["finished"]} 件成品 → 立刻用上',
         f'仓库只有 {s["finished"]} 件成品')
    term('economy', .5, s['level'] <= 5, f'Lv.{s["level"]}，经济收益还能滚很多轮',
         f'Lv.{s["level"]}，经济类收益期已不长')
    return value, reasons


def bot_augment_choice(seat, options):
    """arena_v2 bots score augments against their board instead of rolling dice."""
    signals = augment_signals(seat)
    return max(options, key=lambda option: (augment_fit(seat, option['id'], signals)[0], option['id']))


# 类别 × 携带者定位匹配分：伤害给攻击位，控制/反制给前排，恢复/支援/启动给非攻击位。
_BOT_ROLE_MATCH = {
    'damage': {'attack': 3, 'defense': 1, 'support': 1},
    'control': {'defense': 3, 'support': 2, 'attack': 1},
    'counter': {'defense': 3, 'support': 2, 'attack': 1},
    'recovery': {'support': 3, 'defense': 2},
    'survival': {'defense': 3, 'support': 1, 'attack': 1},
    'support': {'support': 3, 'defense': 1},
    'startup': {'support': 3, 'defense': 1, 'attack': 1},
}
_ROLE_ZH = {'attack': '攻击型', 'defense': '防守型', 'support': '辅助型'}
_TM_CATEGORY_ZH = {'damage': '伤害', 'control': '控制', 'counter': '反制', 'recovery': '恢复',
                   'survival': '生存', 'support': '支援', 'startup': '启动'}


def teaching_context(board, ruleset=None):
    """Board-wide facts the machine scorer reads (weather pairs, known machines)."""
    known = {owned.technique for owned in board}
    types = [set(owned.piece.types) for owned in board]
    engines = None
    if ruleset == ROUTE_RULESET:
        import arena_engines
        engines = arena_engines.roster_state(arena_engines.owned_rows(board))
    return {
        'board': board, 'known': known, 'engines': engines,
        'weather_known': bool(known.intersection({'rain_dance', 'sunny_day'})),
        'wants_rain': (any('WATER' in row for row in types)
                       and (any('ELECTRIC' in row for row in types)
                            or any(owned.piece.species_id == 230 for owned in board))),
        'wants_sun': (sum(bool(row.intersection({'GRASS', 'FIRE'})) for row in types) >= 2
                      and any(owned.piece.species_id == 3 for owned in board)),
    }


def teaching_fit(ctx, owned, key):
    """Bot value of teaching `key` to `owned`, plus the reasons (prep UI)."""
    board, known = ctx['board'], ctx['known']
    role = getattr(owned.piece, 'role_key', 'attack')
    category = techniques.category_of(key) or ''
    value = _BOT_ROLE_MATCH.get(category, {}).get(role, 0)
    reasons = []
    if value >= 3:
        reasons.append(f'{_TM_CATEGORY_ZH.get(category, category)}招式最适合{_ROLE_ZH.get(role, role)}')
    elif value:
        reasons.append(f'{_ROLE_ZH.get(role, role)}也能用好{_TM_CATEGORY_ZH.get(category, category)}招式')
    # 既有特判保留为加分项：天气对、雨后打雷连招、强行尼多王冰光。
    if key == 'rain_dance' and ctx['wants_rain'] or key == 'sunny_day' and ctx['wants_sun']:
        value += 4
        reasons.append('队里有' + ('水系 + 电系，开雨天直接联动' if key == 'rain_dance' else '草/火系与妙蛙花，晴天联动'))
    if key == 'thunder' and 'rain_dance' in known and 'thunder' not in known:
        value += 4
        reasons.append('已经有人会求雨 → 雨天打雷必中')
    if key == 'ice_beam' and owned.piece.species_id == 34 and owned.item == 'life_orb':
        value += 4
        reasons.append('强行尼多王 + 生命宝珠 → 冰光吃满加成')
    engines = ctx.get('engines')
    if engines:
        # arena_v4 (docs/84 §10): a machine can supply the missing half of an engine.
        import arena_engines
        tag = arena_engines.TECHNIQUE_TAGS.get(key, {})
        for engine in tag.get('provides', ()):
            state = engines[engine]
            if state['makers'] == 0 and state['users'] >= 2:
                value += 5
                reasons.append(f"队里有 {state['users']} 只吃{arena_engines.ENGINES[engine]['name']}的，"
                               f"缺{arena_engines.ENGINES[engine]['provide']}：这台机器补上制造者")
        for engine in tag.get('needs', ()):
            if engines[engine]['makers'] >= 1 and key not in known:
                value += 3
                reasons.append(f"队里已经能提供{arena_engines.ENGINES[engine]['provide']}：这台机器直接吃到")
        word = arena_engines.TECHNIQUE_KEYWORDS.get(key)
        if word and value:
            import arena_keywords
            axis = arena_keywords.KEYWORDS[word]['axis']
            count = ctx.setdefault('axis_counts', None)
            if count is None:
                import arena_session
                count = ctx['axis_counts'] = arena_keywords.axis_counts(
                    [arena_session.piece_keywords(o, ROUTE_RULESET) for o in board])
            have = count.get(axis, 0)
            carried = {arena_keywords.KEYWORDS[k]['axis'] for k in arena_session_keys(owned)}
            if have + 1 in arena_keywords.RESONANCE_THRESHOLDS and axis not in carried:
                value += 2
                reasons.append(f"补一个〔{arena_keywords.KEYWORDS[word]['name']}〕，"
                               f"{arena_keywords.AXES[axis]['name']}流派到 {have + 1} 档")
    # 机制机的阵容适配加分：守住给承伤前排，帮助要有攻击核心可标记，
    # 治愈铃声要有足够队友可净化。
    if key == 'protect' and role == 'defense':
        value += 1
        reasons.append('防守型承伤时守住收益最高')
    if key == 'helping_hand' and any(
            mate is not owned and getattr(mate.piece, 'role_key', 'attack') == 'attack'
            for mate in board):
        value += 2
        reasons.append('场上有攻击型可以接受帮助')
    if key == 'heal_bell' and len(board) >= 3:
        value += 2
        reasons.append(f'场上 {len(board)} 名队友都能被净化')
    # 兜底偏好：没有任何定位分时，维持 rest/surf/cut 的现有偏好序。
    if not value:
        if key == 'rest' and role != 'attack':
            value = 1
        elif key == 'surf' and 'WATER' in owned.piece.types:
            value = 1
        elif key == 'cut':
            value = 1
        if value:
            reasons.append('通用兜底选择')
    return value, reasons


def arena_session_keys(owned):
    import arena_session
    return set(arena_session.piece_keywords(owned, ROUTE_RULESET))


def teaching_learner(candidates, key):
    """The bots' preferred compatible carrier: supports first, attackers last."""
    eligible = [owned for owned in candidates if techniques.compatible_species(
        owned.piece.species_id, key, RULESET)]
    return min(eligible, key=lambda owned: (
        owned.piece.role_key != 'support', owned.piece.role_key == 'attack',
        owned.piece.species_id), default=None)


def bot_teaching_choice(board, ruleset=None):
    """Score every learnable machine against its best carrier on the board."""
    unused = [owned for owned in board if owned.technique is None]
    if not unused:
        return None, None
    ctx = teaching_context(board, ruleset)
    best_owned, best_key, best_score = None, None, 0
    for key in techniques.ids_for(RULESET):
        if key in ('rain_dance', 'sunny_day') and ctx['weather_known']:
            continue
        owned = teaching_learner(unused, key)
        if owned is None:
            continue
        value = teaching_fit(ctx, owned, key)[0]
        if value > best_score:
            best_owned, best_key, best_score = owned, key, value
    if best_owned is None:
        # 与旧兜底一致：实在没分更好的，至少有全场可学的 rest。
        best_owned, best_key = unused[0], 'rest'
    return best_owned, best_key


def claim_augment(session, reward_id, choice):
    pending = session.arena_augments_pending
    row = next((r for r in pending if r['id'] == reward_id), None)
    if row is None or row['round'] != session.round_no:
        raise ValueError('这次海克斯选择已经结束')
    if choice not in [a['id'] for a in row['options']] or choice in _keys(session.player):
        raise ValueError('请选择本轮提供的海克斯强化')
    session.player.arena_augments_selected.append(augment_view(choice))
    pending.remove(row)
    if session.ruleset in DEPTH_RULESETS:
        import arena_session
        arena_session.on_augment_claimed(session, session.player, choice)
    return '获得海克斯：' + ALL_AUGMENTS[choice]['name']


def reroll_augment(session, reward_id):
    pending = session.arena_augments_pending
    row = next((r for r in pending if r['id'] == reward_id), None)
    if row is None or row['round'] != session.round_no:
        raise ValueError('这次海克斯选择已经结束')
    if row.get('rerolled'):
        raise ValueError('本轮海克斯候选已经刷新过一次')
    replaced = {a['id'] for a in row['options']}
    available = sorted(set(augment_pool(session, session.player)) - replaced)
    if len(available) < 3:
        raise ValueError('没有足够的海克斯强化可供刷新')
    rng = rng_mod.derive(session.seed, row['round'], 'bots', 8100 + session.player.seat)
    row['options'] = [augment_view(k) for k in rng.sample(available, 3)]
    row['rerolled'] = True
    return '海克斯候选已刷新：原来的三个强化不可再选'


def learn(session, loc, key):
    catalog = {t['id']: t for t in technique_catalog()}
    if key not in catalog:
        raise ValueError('未知教学技能')
    owned, _, _ = session.locate(loc)
    techniques.validate_learning(owned.piece.species_id, key, ruleset=RULESET)
    if owned.technique == key:
        raise ValueError('已经学会这个技能')
    cost = catalog[key]['cost']
    if session.player.inventory.techniques[key] > 0:
        session.player.inventory.techniques[key] -= 1
        owned.technique = key
        return f'{owned.piece.name}学会{catalog[key]["name"]}（消耗1台技能机，替换不返还旧技能）'
    if session.player.gold < cost:
        raise ValueError(f'学习需要 {cost} 金币')
    session.player.gold -= cost
    owned.technique = key
    return f'{owned.piece.name}学会{catalog[key]["name"]}（-{cost} 金币，替换不返还旧技能）'


def set_trait(session, loc, key):
    """One mutually exclusive species ability, chosen freely before combat."""
    import arena_traits
    if session.ruleset not in RULESETS or session.phase != 'prep' or not session.player.alive:
        raise ValueError('只能在竞技准备期选择特性')
    owned, _, _ = session.locate(loc)
    if isinstance(key, str) and key in arena_traits.TRAIT_LOCKS and key not in getattr(
            session, 'arena_unlocks', {}).get('traits', ()):
        raise ValueError('该特性需要先完成对应的竞技挑战解锁')
    choice = arena_traits.validate_choice(owned.piece.species_id, key)
    selected = arena_traits.for_species(owned.piece.species_id, choice)
    if selected is None:
        raise ValueError('该宝可梦尚未配置特性')
    owned.arena_trait = choice
    return f'{owned.piece.name}选择特性：{selected["name"]}'


def battle_piece(owned):
    """Snapshot an owned choice without changing a shared species template."""
    import arena_traits
    piece = copy.copy(owned.piece)
    piece.arena_trait_key = arena_traits.validate_choice(
        piece.species_id, getattr(owned, 'arena_trait', None))
    # arena_v2 owned state (absent on v1 pieces, which keeps v1 snapshots identical).
    if getattr(owned, 'skill_mods', None):
        piece.skill_mods = tuple(owned.skill_mods)
    if getattr(owned, 'is_core', False):
        piece.is_core = True
    if getattr(owned, 'extra_item', None):
        piece.extra_item = owned.extra_item
    return piece


def battle_comp(owned_pieces):
    result = []
    for owned in owned_pieces:
        piece = battle_piece(owned)
        result.append((piece, owned.item) if owned.item else piece)
    return result


def battle_options(session, a, b):
    ruleset = session.ruleset if session.ruleset in RULESETS else RULESET
    options = {'ruleset': ruleset, 'stat_mode': 'budget_v1',
               'arena_teams': [_keys(seat) if seat is not None else [] for seat in (a, b)],
               'arena_growth': [growth_stacks(seat, session.round_no) if seat is not None else {}
                                for seat in (a, b)]}
    if ruleset in DEPTH_RULESETS:
        options['arena_terrain'] = _depth.terrain_for_round(session.seed, session.round_no)
        import arena_session
        import arena_climate
        swapped = any(seat is not None and seat is session.player
                      and arena_session.seat_state(seat).get('climate_swap') == session.round_no
                      for seat in (a, b))
        options['arena_climate'] = arena_climate.schedule_for(session.seed, session.round_no, swapped)
        options['arena_orders'] = [arena_session.order_of(session, seat) for seat in (a, b)]
    if session.ruleset in RULESETS:
        from arena_research import stacks_for
        research = getattr(session, 'arena_research', None)
        if research is not None:
            options['arena_research'] = [
                stacks_for(research, seat.seat, before_round=session.round_no)
                if seat is not None else {} for seat in (a, b)]
    terrain = options.get('arena_terrain')
    orders = options.get('arena_orders', ('none', 'none'))
    if a is not None and a is not session.player:
        opp_b = b.board if b is not None else None
        opp_aug_b = _keys(b) if b is not None else ()
        options['positions_a'] = positions_for(
            a.board, 0, terrain, opponent=opp_b, opponent_augments=opp_aug_b,
            opponent_order=orders[1], ruleset=ruleset, side_hint=session.round_no + a.seat)
    if b is not None:
        opp_a = a.board if a is not None else None
        opp_aug_a = _keys(a) if a is not None else ()
        options['positions_b'] = positions_for(
            b.board, 1, terrain, opponent=opp_a, opponent_augments=opp_aug_a,
            opponent_order=orders[0], ruleset=ruleset, side_hint=session.round_no + b.seat)
    return options


def positions_for(comp, team, terrain=None, *, opponent=None, formation_key=None,
                  opponent_augments=(), opponent_order='none', ruleset=RULESET, side_hint=0):
    """Place defenders toward the centre, support behind, or select a depth formation."""
    if terrain is not None:
        return _depth.formation(
            comp, team, terrain, opponent=opponent, formation_key=formation_key,
            opponent_augments=opponent_augments, opponent_order=opponent_order,
            ruleset=ruleset, side_hint=side_hint)
    occupied, positions = set(), []
    for entry in comp:
        if isinstance(entry, tuple):
            entry = entry[0]
        p = entry if isinstance(entry, dict) else getattr(entry, 'piece', entry)
        role = p.get('role_key', 'attack') if isinstance(p, dict) else getattr(p, 'role_key', 'attack')
        from profiles import effective_range
        ranged = p.get('ranged', False) if isinstance(p, dict) else effective_range(p) > 1
        rows = (2, 1, 0) if role == 'support' else (1, 2, 0) if role == 'attack' and ranged else (0, 1, 2)
        pos = next((r, c) for r in rows for c in (2, 3, 1, 4, 0, 5) if (r, c) not in occupied)
        occupied.add(pos)
        r, c = pos
        positions.append((c, r + 3) if team == 0 else (5 - c, 2 - r))
    return positions


def combine(board, bench, inventory=None, *, single=False, only_species=None):
    """Merge owned card accounting without taking an extra pool copy."""
    from shop import OwnedPiece
    if any(hasattr(o.piece, 'family_id') for o in board + bench):
        from arena_families import combine as combine_family
        return combine_family(board, bench, inventory, single=single, only_species=only_species)
    logs = []
    while True:
        grouped = {}
        for owned in board + bench:
            sid, star = owned.piece.species_id, owned.piece.star
            if star < 3 and (only_species is None or sid == only_species):
                grouped.setdefault((sid, star), []).append(owned)
        group = next((v[:3] for k, v in sorted(grouped.items()) if len(v) >= 3), None)
        if group is None:
            break
        p = copy.copy(group[0].piece)
        p.star += 1
        p.shiny = p.star == 3
        merged = OwnedPiece(p, sum(o.invested for o in group))
        merged.uid = group[0].uid
        # The survivor keeps both its UID and mutually exclusive ability.
        merged.arena_trait = getattr(group[0], 'arena_trait', None)
        merged.sources = [s for o in group for s in o.sources]
        for owned in group:
            if owned.item:
                if merged.item is None:
                    merged.item = owned.item
                elif inventory is not None:
                    inventory.finished.append(owned.item)
            if owned.technique and merged.technique is None:
                merged.technique = owned.technique
            (board if owned in board else bench).remove(owned)
        bench.append(merged)
        logs.append(f'{p.name}升为{p.star}星' + ('闪光' if p.shiny else ''))
        if single:
            break
    return logs
