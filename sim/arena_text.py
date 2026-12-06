"""Data-driven Chinese rule-text generators for arena keywords and signatures.

Single source of truth (Route B step 2): all player-facing rule descriptions for
``arena_keywords.TEMPLATES``, ``arena_keywords.SIGNATURE``,
``arena_keywords.REACTIONS``, 3★ reaction inspirations, and
``arena_signatures.SIGNATURES`` are rendered directly from structured rule data
and closed template tables rather than hand-written strings.

This module intentionally imports only the Python standard library so
``arena_keywords`` stays isolated from ``combat``.
"""
import re

_PLACEHOLDER_RE = re.compile(r'\{([a-zA-Z0-9_]+)(?::([^}]+))?\}')

MARK_NAMES = {'burn': '灼烧', 'toxin': '剧毒', 'shock': '感电', 'frost': '寒霜'}
STATUS_NAMES = {'sleep': '睡眠', 'para': '麻痹', 'freeze': '冰冻', 'burn': '灼烧', 'poison': '中毒'}


def fmt_num(value):
    """Format an int/float compactly (``1.0 -> '1'``, ``0.4 -> '0.4'``)."""
    if isinstance(value, bool):
        return '是' if value else '否'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if abs(value - round(value)) < 1e-9:
            return str(int(round(value)))
        return f'{value:g}'
    return str(value)


def fmt_pct(value):
    """Format a fraction as a percentage (``0.04 -> '4%'``, ``0.025 -> '2.5%'``)."""
    pct = float(value) * 100.
    if abs(pct - round(pct)) < 1e-6:
        return f'{int(round(pct))}%'
    return f'{pct:.1f}%'


_ADJ_SPECIAL = {'adj': '所有邻格敌人'}
_ALL_SPECIAL = {'all': '全体敌人'}

FORMATTERS = {
    '': fmt_num,
    '%': fmt_pct,
    'adj_targets': lambda v: _ADJ_SPECIAL.get(v) or f'最多 {int(v)} 名邻格敌人',
    'all_targets': lambda v: _ALL_SPECIAL.get(v) or f'最近 {int(v)} 名敌人',
    'mult': lambda v: '翻倍' if abs(float(v) - 2.) < 1e-9 else f'变为 {fmt_num(v)} 倍',
    'every_inv': lambda v: fmt_num(max(1, int(round(1. / float(v))))),
    'flinch': lambda v: '使其畏缩' if v else '不触发畏缩',
}


def template_placeholders(template):
    """Return the set of parameter names referenced by ``template``."""
    return {m.group(1) for m in _PLACEHOLDER_RE.finditer(template)}


def render_template(template, params, *, extra=None):
    """Render a Chinese rule template using ``params`` and optional ``extra`` context."""
    ctx = dict(extra) if extra else {}
    ctx.update(params)

    def _replace(match):
        key, spec = match.group(1), match.group(2) or ''
        if key not in ctx:
            raise KeyError(f'模板占位符 {key!r} 不在参数表 {sorted(ctx)} 中')
        return FORMATTERS[spec](ctx[key])

    return _PLACEHOLDER_RE.sub(_replace, template)


# ------------------------------------------------------------------ signatures
_PATIENT_BY_TRIGGER = {
    'heal': '被治疗队友',
    'ally_low': '该队友',
}

SIG_SELECTORS = {
    'target': '目标',
    'attacker': '攻击者',
    'patient': '目标队友',
    'recipient': '被充能队友',
    'self': '自身',
    'adj': '目标所有邻格敌人',
    'adj1': '目标邻格 1 名敌人',
    'near1': '邻格所有敌人',
    'near2': '2 格内所有敌人',
    'near3': '3 格内所有敌人',
    'all': '全体敌人',
    'nearest': '最近的敌人',
    'nearest3': '3 格内最近的敌人',
    'other2': '2 格内另一名敌人',
    'enemy_energy': '3 格内能量最高的敌人',
    'enemy_energy_all': '全场能量最高的敌人',
    'enemy_weak': '3 格内生命最低的敌人',
    'front': '敌方前排敌人',
    'taunted': '被自己嘲讽的敌人',
    'ally_low': '2 格内生命最低的队友',
    'ally_atk': '2 格内攻击最高的队友',
    'allies2': '2 格内所有队友',
    'team': '全体队友',
}

SIG_TRIGGERS = {
    'start': lambda s: '【开战】',
    'cast': lambda s: '【施法后】',
    'cast_hit': lambda s: '【施法命中】',
    'heal': lambda s: '【治疗时】',
    'energy': lambda s: '【充能时】',
    'basic': lambda s: f"【普攻第 {int(s['n'])} 次】",
    'hit': lambda s: '【普攻命中】' if ('basic',) in s['cond'] else '【直接命中】',
    'hurt': lambda s: '【受击时】',
    'low': lambda s: f"【低血时】首次降到 {fmt_pct(s['thr'])} 以下时，",
    'kill': lambda s: '【击倒时】',
    'knock': lambda s: '【击退时】',
    'tick': lambda s: f"【每 {fmt_num(s['n'])} 秒】",
    'ally_low': lambda s: f"【队友危急】2 格内队友首次降到 {fmt_pct(s['thr'])} 以下时，",
    'passive': lambda s: '【被动】',
    'guardian': lambda s: '【守护】',
}

SIG_CONDS = {
    'basic': lambda c: None,
    'adjacent': lambda c: '攻击者位于邻格',
    'blocked': lambda c: '目标身后被挡住',
    'blocked_or_controlled': lambda c: '目标受控或身后被挡住',
    'marks': lambda c: f"目标〔{MARK_NAMES[c[1]]}〕≥{int(c[2])} 层",
    'controlled': lambda c: '目标受控',
    'exposed': lambda c: '目标带〔破绽〕',
    'para': lambda c: '目标处于麻痹',
    'shocked': lambda c: '目标带〔感电〕或麻痹',
    'energy_le': lambda c: f"目标能量 ≤{int(c[1])}",
    'hp_le': lambda c: f"目标生命 ≤{fmt_pct(c[1])}",
    'full': lambda c: '目标满生命',
}

_DMG_BASE = {
    'lost': lambda r, t: f"{t}受到 {fmt_pct(r)} 追加伤害" if t else f"受到 {fmt_pct(r)} 追加伤害",
    'atk': lambda r, t: f"{t}受到攻击 {fmt_pct(r)} 伤害" if t else f"受到攻击 {fmt_pct(r)} 伤害",
    'tmax': lambda r, t: f"{t}受到目标最大生命 {fmt_pct(r)} 伤害" if t else f"受到目标最大生命 {fmt_pct(r)} 伤害",
    'smax': lambda r, t: f"{t}受到自身最大生命 {fmt_pct(r)} 伤害" if t else f"受到自身最大生命 {fmt_pct(r)} 伤害",
}

_NO_TARGET_EFFECTS = frozenset({'multiscale', 'reap', 'pierce', 'guard_ally'})
_NEEDS_EXPLICIT_TARGET = frozenset({'detonate', 'ignite', 'taunt', 'beacon', 'hunt'})


def _pref(tgt, verb):
    return f'{tgt}{verb}' if tgt else verb


def _prep(preposition, tgt, verb):
    if not tgt:
        return verb
    gap = ' ' if tgt[:1].isdigit() else ''
    return f'{preposition}{gap}{tgt}{verb}'


SIG_EFFECTS = {
    'marks': lambda fx, t: _pref(t, f"叠 {int(fx[2])} 层〔{MARK_NAMES[fx[1]]}〕"),
    'expose': lambda fx, t: _pref(t, f"进入 {fmt_pct(fx[1])}〔破绽〕{fmt_num(fx[2])} 秒"),
    'daunt': lambda fx, t: _pref(t, f"被〔威压〕{fmt_pct(fx[1])} {fmt_num(fx[2])} 秒"),
    'root': lambda fx, t: _pref(t, f"定身 {fmt_num(fx[1])} 秒"),
    'root_extend': lambda fx, t: _pref(t, f"定身延长 {fmt_num(fx[1])} 秒"),
    'stun': lambda fx, t: _pref(t, f"眩晕 {fmt_num(fx[1])} 秒"),
    'status': lambda fx, t: _pref(t, f"陷入{STATUS_NAMES[fx[1]]}"),
    'dmg': lambda fx, t: _DMG_BASE[fx[1]](fx[2], t),
    'dmg_if_controlled': lambda fx, t: f"{t}受控时{_DMG_BASE[fx[1]](fx[2], '')}",
    'detonate': lambda fx, t: _prep('引爆', t, f"〔{MARK_NAMES[fx[1]]}〕（每层 {fmt_pct(fx[2])} 最大生命伤害）"),
    'ignite': lambda fx, t: _prep('引燃', t, '〔灼烧〕（结算剩余层数 ×3 秒伤害并清层）'),
    'spread': lambda fx, t: _pref(t, f"叠 1 层〔{MARK_NAMES[fx[1]]}〕"),
    'shield': lambda fx, t: _pref(t, f"获得 {fmt_pct(fx[1])} 护盾"),
    'heal': lambda fx, t: _pref(t, f"回复 {fmt_pct(fx[1])} 生命"),
    'energy': lambda fx, t: _pref(t, f" +{int(fx[1])} 能量") if t else f"+{int(fx[1])} 能量",
    'drain': lambda fx, t: _pref(t, f"失去 {int(fx[1])} 能量"),
    'push': lambda fx, t: _prep('将', t, '击退 1 格'),
    'pull': lambda fx, t: _prep('将', t, '拉到身边'),
    'leap': lambda fx, t: _prep('跃迁至', t, '身旁'),
    'haste': lambda fx, t: _pref(t, f" {fmt_num(fx[2])} 秒攻速 +{fmt_pct(fx[1])}") if t else f"{fmt_num(fx[2])} 秒攻速 +{fmt_pct(fx[1])}",
    'taunt': lambda fx, t: _prep('嘲讽', t, f" {fmt_num(fx[1])} 秒"),
    'spikes': lambda fx, t: _prep('在', t, '脚下铺岩钉') if t else '在脚下铺岩钉',
    'cleanse': lambda fx, t: _prep('净化', t, ' 1 个异常') if t else '净化 1 个异常',
    'dr': lambda fx, t: _pref(t, f" {fmt_num(fx[2])} 秒受到伤害 -{fmt_pct(fx[1])}") if t else f"{fmt_num(fx[2])} 秒受到伤害 -{fmt_pct(fx[1])}",
    'ctrl_immune': lambda fx, t: _pref(t, f" {fmt_num(fx[1])} 秒免疫控制") if t else f"{fmt_num(fx[1])} 秒免疫控制",
    'next_bonus': lambda fx, t: _pref(t, f"下一次本命伤害 +{fmt_pct(fx[1])}"),
    'echo': lambda fx, t: _prep('对', t, f"追加 {fmt_pct(fx[1])} 回响"),
    'echo_next': lambda fx, t: _pref(t, f"下一次本命追加 {fmt_pct(fx[1])} 回响"),
    'beacon': lambda fx, t: _prep('标记', t, f" {fmt_num(fx[1])} 秒：全队直接命中各叠 1 层〔感电〕（每人 1 秒一次）"),
    'reflect': lambda fx, t: _pref(t, f" {fmt_num(fx[2])} 秒受到直接伤害反弹 {fmt_pct(fx[1])}") if t else f"{fmt_num(fx[2])} 秒受到直接伤害反弹 {fmt_pct(fx[1])}",
    'multihit': lambda fx, t: _prep('对', t, f"连发 {int(fx[2])} 枚 {fmt_pct(fx[1])} 伤害并各叠 1 层〔{MARK_NAMES[fx[3]]}〕"),
    'execute': lambda fx, t: _prep('直接击倒', t, '') if t else '直接击倒',
    'kill_stack': lambda fx, t: _pref(t, f"本场攻速 +10%（最多 {int(fx[1])} 层）"),
    'hunt': lambda fx, t: _prep('锁定', t, f"：全队对其伤害 +{fmt_pct(fx[1])}，直至倒下"),
    'ramp': lambda fx, t: f"连续攻击同一目标每次攻速 +{fmt_pct(fx[1])}（最多 +{fmt_pct(fx[2])}，换目标清空）",
    'multiscale': lambda fx, t: '满生命时受到的首次直接伤害减半',
    'reap': lambda fx, t: f"本命对生命低于 50% 的目标伤害 +{fmt_pct(fx[1])}",
    'pierce': lambda fx, t: f"本命伤害 +{fmt_pct(fx[1])}，且无视目标〔威压〕",
    'guard_ally': lambda fx, t: f"2 格内队友受到致命伤时保留 1 生命并获得 {fmt_pct(fx[1])} 护盾，自身失去 {fmt_pct(fx[1])} 生命",
}


def _selector_label(who, trigger_on):
    if who in ('patient',):
        return _PATIENT_BY_TRIGGER.get(trigger_on, SIG_SELECTORS[who])
    return SIG_SELECTORS[who]


def render_signature_text(spec):
    """Generate the Chinese rule text for an ``arena_signatures`` spec from its data fields."""
    on = spec['on']
    head = SIG_TRIGGERS[on](spec)

    cond_parts = [part for c in spec['cond'] for part in (SIG_CONDS[c[0]](c),) if part]
    if cond_parts:
        joined_cond = '且'.join(cond_parts)
        gap = ' ' if joined_cond[-1] in '0123456789%' else ''
        cond_str = f'{joined_cond}{gap}时，'
    else:
        cond_str = ''

    effects = spec['fx']
    body = []
    prev_who = None
    for idx, fx in enumerate(effects):
        kind = fx[0]
        if kind in _NO_TARGET_EFFECTS:
            clause = SIG_EFFECTS[kind](fx, '')
            body.append(('，' if idx else '') + clause)
            prev_who = None
            continue
        who = fx[-1]
        same_who = (who == prev_who)
        tgt = '' if (same_who and kind not in _NEEDS_EXPLICIT_TARGET) else _selector_label(who, on)
        clause = SIG_EFFECTS[kind](fx, tgt)
        next_same = (idx + 1 < len(effects) and effects[idx + 1][0] not in _NO_TARGET_EFFECTS
                     and effects[idx + 1][-1] == who)
        if idx == 0:
            sep = ''
        elif same_who and not next_same:
            sep = '，并 ' if clause[:1] in '0123456789+-' else '，并'
        else:
            sep = '，'
        body.append(sep + clause)
        prev_who = who

    limits = []
    if spec['cd']:
        scope = '同一目标 ' if spec['cd_target'] else ''
        limits.append(f"{scope}{fmt_num(spec['cd'])} 秒一次")
    if spec['limit'] is not None:
        limits.append(f"每战 {int(spec['limit'])} 次")
    tail = f"（{'，'.join(limits)}）" if limits else ''
    return f"{head}{cond_str}{''.join(body)}{tail}"
