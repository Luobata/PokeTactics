"""Gameplay & Build Studio adapter for PokeTactics (Phase 1).

Exports the closed building-block vocabulary (`effect-vocab.v1`), converts all 73
exclusive mechanics in `sim/arena_signatures.py` to/from `effect-spec.v1` JSON
losslessly, validates specs against the closed vocabulary, renders live card text,
and manages non-playable proposal drafts.

Python (`sim/arena_signatures.py`) remains the single source of truth; JSON specs
act purely as a playtest overlay and export format.
"""
from __future__ import annotations

import copy
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

PROPOSAL_DIR = ROOT / '.build' / 'studio' / 'proposals'

MARK_LABELS = {'burn': '灼烧', 'toxin': '剧毒', 'shock': '感电', 'frost': '寒霜'}
MARK_COLORS = {'burn': '#ff8a3c', 'toxin': '#b56ae0', 'shock': '#ffd84a', 'frost': '#86dcff'}
STATUS_LABELS = {
    'sleep': '睡眠',
    'para': '麻痹',
    'burn': '灼伤',
    'poison': '中毒',
    'freeze': '冰冻',
    'flinch': '畏缩',
}
DMG_BASE_LABELS = {
    'lost': '本次触发伤害',
    'atk': '自身攻强',
    'tmax': '目标最大生命',
    'smax': '自身最大生命',
}

# Canonical parameter schemas matching sim/arena_v3.py (_sig_cond, _sig_fire, _sig_apply, _pick).
TRIGGERS: dict[str, dict[str, Any]] = {
    'start': {
        'label': '开战',
        'text': '【开战】',
        'description': '战斗开始第 0 秒立即结算一次。',
        'ctx': [],
        'needs': [],
        'playable': True,
    },
    'cast': {
        'label': '施法后',
        'text': '【施法后】',
        'description': '施放原生本命技能后触发。',
        'ctx': [],
        'needs': [],
        'playable': True,
    },
    'cast_hit': {
        'label': '施法命中',
        'text': '【施法命中】',
        'description': '本命技能主命中造成伤害时触发。',
        'ctx': ['target', 'lost'],
        'needs': [],
        'playable': True,
    },
    'heal': {
        'label': '治疗时',
        'text': '【治疗时】',
        'description': '本命治疗实际回复队友生命时触发。',
        'ctx': ['patient', 'target'],
        'needs': ['治疗'],
        'playable': True,
    },
    'energy': {
        'label': '充能时',
        'text': '【充能时】',
        'description': '本命为其他队友回复能量时触发。',
        'ctx': ['recipient'],
        'needs': ['充能'],
        'playable': True,
    },
    'basic': {
        'label': '普攻第 N 次',
        'text': '【普攻第 {n} 次】',
        'description': '每完成 N 次有效普攻触发一次。',
        'params': {
            'n': {'type': 'integer', 'label': '每 N 次', 'min': 2, 'max': 6, 'step': 1, 'default': 3, 'display': 'integer'},
        },
        'ctx': ['target', 'lost', 'basic'],
        'needs': [],
        'playable': True,
    },
    'hit': {
        'label': '直接命中',
        'text': '【直接命中】',
        'description': '普攻或技能直接命中敌方造成伤害时触发。',
        'ctx': ['target', 'lost', 'basic'],
        'needs': [],
        'playable': True,
    },
    'hurt': {
        'label': '受击时',
        'text': '【受击时】',
        'description': '承受敌方直接伤害且仍存活时触发。',
        'ctx': ['attacker', 'target'],
        'needs': ['被攻击'],
        'playable': True,
    },
    'low': {
        'label': '低血时',
        'text': '【低血时（≤{thr}）】',
        'description': '自身生命首次跌破阈值时触发。',
        'params': {
            'thr': {'type': 'number', 'label': '血线阈值', 'min': 0.1, 'max': 0.8, 'step': 0.05, 'default': 0.5, 'display': 'percent'},
        },
        'ctx': ['attacker'],
        'needs': ['掉血'],
        'playable': True,
    },
    'kill': {
        'label': '击倒时',
        'text': '【击倒时】',
        'description': '亲自击倒一名敌方单位时触发。',
        'ctx': ['target'],
        'needs': ['残血敌人'],
        'playable': True,
    },
    'knock': {
        'label': '击退时',
        'text': '【击退时】',
        'description': '成功将敌方击退时触发。',
        'ctx': ['target'],
        'needs': ['位移'],
        'playable': True,
    },
    'tick': {
        'label': '每 N 秒',
        'text': '【每 {n} 秒】',
        'description': '战斗中按固定秒数周期触发。',
        'params': {
            'n': {'type': 'number', 'label': '周期（秒）', 'min': 1.0, 'max': 10.0, 'step': 0.5, 'default': 3.0, 'unit': 's', 'display': 'seconds'},
        },
        'ctx': [],
        'needs': [],
        'playable': True,
    },
    'ally_low': {
        'label': '队友危急',
        'text': '【队友危急（≤{thr}）】',
        'description': '2 格内队友首次生命跌破阈值时触发。',
        'params': {
            'thr': {'type': 'number', 'label': '血线阈值', 'min': 0.1, 'max': 0.7, 'step': 0.05, 'default': 0.3, 'display': 'percent'},
        },
        'ctx': ['patient', 'target'],
        'needs': ['队友掉血'],
        'playable': True,
    },
    'passive': {
        'label': '被动常驻',
        'text': '【被动】',
        'description': '在伤害结算阶段常驻生效的被动机制。',
        'ctx': [],
        'needs': [],
        'passive': True,
        'playable': True,
    },
    'guardian': {
        'label': '守护挺身',
        'text': '【守护】',
        'description': '2 格内队友承受致命伤害时触发抵死守护。',
        'ctx': [],
        'needs': [],
        'passive': True,
        'playable': True,
    },
}

CONDITIONS: dict[str, dict[str, Any]] = {
    'blocked_or_controlled': {
        'label': '身后被挡 或 受控',
        'text': '目标受控或身后被挡住时，',
        'description': '目标处于控制状态，或被击退方向已被岩墙/边界/单位挡住。',
        'requires_ctx': ['target'],
        'needs': ['被挡住|受控'],
        'rare': True,
        'playable': True,
    },
    'blocked': {
        'label': '身后被挡住',
        'text': '目标身后被挡住无法击退时，',
        'description': '目标远离自身的一格被岩墙、棋盘边界或单位阻挡。',
        'requires_ctx': ['target'],
        'needs': ['被挡住'],
        'rare': True,
        'playable': True,
    },
    'controlled': {
        'label': '目标受控',
        'text': '目标处于受控状态时，',
        'description': '目标正处于眩晕、定身、睡眠、冰冻、麻痹或嘲讽状态。',
        'requires_ctx': ['target'],
        'needs': ['受控'],
        'rare': False,
        'playable': True,
    },
    'exposed': {
        'label': '目标带〔破绽〕',
        'text': '目标带有〔破绽〕时，',
        'description': '目标正处于易伤/破绽窗口。',
        'requires_ctx': ['target'],
        'needs': ['破绽'],
        'rare': False,
        'playable': True,
    },
    'marks': {
        'label': '目标层数 ≥ N',
        'text': '目标〔{mark}〕≥{n} 层时，',
        'description': '目标身上的指定异常层数达到门槛。',
        'params': {
            'mark': {'type': 'enum', 'label': '标记类型', 'ref': '@marks', 'default': 'toxin', 'display': 'enum'},
            'n': {'type': 'integer', 'label': '最低层数', 'min': 1, 'max': 8, 'step': 1, 'default': 3, 'display': 'integer'},
        },
        'param_order': ['mark', 'n'],
        'requires_ctx': ['target'],
        'needs': ['层:{mark}'],
        'rare': False,
        'playable': True,
    },
    'shocked': {
        'label': '目标带〔感电〕或麻痹',
        'text': '目标带〔感电〕或麻痹时，',
        'description': '目标身上有感电层数或处于麻痹异常。',
        'requires_ctx': ['target'],
        'needs': ['层:shock'],
        'rare': False,
        'playable': True,
    },
    'para': {
        'label': '目标处于麻痹',
        'text': '目标处于麻痹状态时，',
        'description': '目标当前主要异常为麻痹。',
        'requires_ctx': ['target'],
        'needs': ['麻痹'],
        'rare': True,
        'playable': True,
    },
    'energy_le': {
        'label': '目标能量 ≤ N',
        'text': '目标能量 ≤{n} 时，',
        'description': '目标当前能量不高于指定值（适合配掠能队）。',
        'params': {
            'n': {'type': 'integer', 'label': '能量上限', 'min': 0, 'max': 100, 'step': 5, 'default': 35, 'display': 'integer'},
        },
        'param_order': ['n'],
        'requires_ctx': ['target'],
        'needs': ['低能量'],
        'rare': True,
        'playable': True,
    },
    'hp_le': {
        'label': '目标生命 ≤ X',
        'text': '目标生命 ≤{x} 时，',
        'description': '目标当前生命比例不高于阈值。',
        'params': {
            'x': {'type': 'number', 'label': '血量上限', 'min': 0.1, 'max': 0.9, 'step': 0.05, 'default': 0.3, 'display': 'percent'},
        },
        'param_order': ['x'],
        'requires_ctx': ['target'],
        'needs': ['残血敌人'],
        'rare': False,
        'playable': True,
    },
    'full': {
        'label': '目标满生命',
        'text': '目标满生命时，',
        'description': '目标尚未损失生命（适合先手开局爆发）。',
        'requires_ctx': ['target'],
        'needs': ['满血目标'],
        'rare': True,
        'playable': True,
    },
    'adjacent': {
        'label': '攻击者邻格',
        'text': '攻击者处于邻格时，',
        'description': '仅当贴脸近身攻击者触发时成立。',
        'requires_ctx': ['attacker'],
        'needs': ['近身贴脸'],
        'rare': False,
        'playable': True,
    },
    'basic': {
        'label': '仅普攻触发',
        'text': '（仅普攻）',
        'description': '限定本次直接命中必须来自普通攻击。',
        'requires_ctx': ['basic'],
        'needs': [],
        'rare': False,
        'playable': True,
    },
}

EFFECTS: dict[str, dict[str, Any]] = {
    'dmg': {
        'label': '追加伤害',
        'category': 'damage',
        'text': '造成 {ratio} {base}伤害',
        'params': {
            'base': {'type': 'enum', 'label': '伤害基准', 'ref': '@dmg_bases', 'default': 'lost', 'display': 'enum'},
            'ratio': {'type': 'number', 'label': '倍率', 'min': 0.005, 'max': 1.5, 'step': 0.01, 'default': 0.3, 'display': 'percent'},
        },
        'param_order': ['base', 'ratio'],
        'requires_target': True,
        'default_target': 'target',
        'moment': 'burst',
        'default_fx': 'cat.burst',
        'playable': True,
    },
    'dmg_if_controlled': {
        'label': '受控追加伤害',
        'category': 'damage',
        'text': '若受控则追加 {ratio} {base}伤害',
        'params': {
            'base': {'type': 'enum', 'label': '伤害基准', 'ref': '@dmg_bases', 'default': 'tmax', 'display': 'enum'},
            'ratio': {'type': 'number', 'label': '倍率', 'min': 0.01, 'max': 1.5, 'step': 0.01, 'default': 0.09, 'display': 'percent'},
        },
        'param_order': ['base', 'ratio'],
        'requires_target': True,
        'default_target': 'target',
        'needs': ['受控'],
        'moment': 'burst',
        'default_fx': 'cat.execute',
        'playable': True,
    },
    'marks': {
        'label': '叠层',
        'category': 'mark',
        'text': '叠 {stacks} 层〔{mark}〕',
        'params': {
            'mark': {'type': 'enum', 'label': '标记', 'ref': '@marks', 'default': 'burn', 'display': 'enum'},
            'stacks': {'type': 'integer', 'label': '层数', 'min': 1, 'max': 6, 'step': 1, 'default': 1, 'display': 'integer'},
        },
        'param_order': ['mark', 'stacks'],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['层:{mark}'],
        'moment': 'sigil',
        'default_fx': 'cat.poison',
        'playable': True,
    },
    'detonate': {
        'label': '引爆层数',
        'category': 'damage',
        'text': '引爆〔{mark}〕，每层造成 {ratio} 目标最大生命伤害',
        'params': {
            'mark': {'type': 'enum', 'label': '标记', 'ref': '@marks', 'default': 'toxin', 'display': 'enum'},
            'ratio': {'type': 'number', 'label': '每层倍率', 'min': 0.01, 'max': 0.25, 'step': 0.01, 'default': 0.03, 'display': 'percent'},
        },
        'param_order': ['mark', 'ratio'],
        'requires_target': True,
        'default_target': 'target',
        'needs': ['层:{mark}'],
        'moment': 'burst',
        'default_fx': 'cat.burst',
        'playable': True,
    },
    'ignite': {
        'label': '引燃灼烧',
        'category': 'damage',
        'text': '立即引燃目标全部〔灼烧〕层数',
        'param_order': [],
        'requires_target': True,
        'default_target': 'target',
        'needs': ['层:burn'],
        'moment': 'burst',
        'default_fx': 'cat.burst',
        'playable': True,
    },
    'spread': {
        'label': '扩散 1 层标记',
        'category': 'mark',
        'text': '扩散 1 层〔{mark}〕',
        'params': {
            'mark': {'type': 'enum', 'label': '标记', 'ref': '@marks', 'default': 'burn', 'display': 'enum'},
        },
        'param_order': ['mark'],
        'requires_target': True,
        'default_target': 'adj',
        'provides': ['层:{mark}'],
        'moment': 'sigil',
        'default_fx': 'cat.area',
        'playable': True,
    },
    'multihit': {
        'label': '多段连发叠层',
        'category': 'damage',
        'text': '连发 {hits} 段，每段 {ratio} 伤害并各叠 1 层〔{mark}〕',
        'params': {
            'ratio': {'type': 'number', 'label': '每段倍率', 'min': 0.05, 'max': 1.0, 'step': 0.02, 'default': 0.22, 'display': 'percent'},
            'hits': {'type': 'integer', 'label': '段数', 'min': 2, 'max': 6, 'step': 1, 'default': 3, 'display': 'integer'},
            'mark': {'type': 'enum', 'label': '标记', 'ref': '@marks', 'default': 'frost', 'display': 'enum'},
        },
        'param_order': ['ratio', 'hits', 'mark'],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['层:{mark}'],
        'moment': 'burst',
        'default_fx': 'cat.combo',
        'playable': True,
    },
    'expose': {
        'label': '施加破绽',
        'category': 'debuff',
        'text': '施加 {ratio} 破绽 {seconds} 秒',
        'params': {
            'ratio': {'type': 'number', 'label': '易伤幅度', 'min': 0.02, 'max': 0.5, 'step': 0.02, 'default': 0.1, 'display': 'percent'},
            'seconds': {'type': 'number', 'label': '持续时间', 'min': 1.0, 'max': 10.0, 'step': 0.5, 'default': 3.0, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['ratio', 'seconds'],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['破绽'],
        'moment': 'sigil',
        'default_fx': 'cat.execute',
        'playable': True,
    },
    'daunt': {
        'label': '施加威压',
        'category': 'debuff',
        'text': '施加 {ratio} 威压 {seconds} 秒',
        'params': {
            'ratio': {'type': 'number', 'label': '降伤幅度', 'min': 0.02, 'max': 0.5, 'step': 0.02, 'default': 0.1, 'display': 'percent'},
            'seconds': {'type': 'number', 'label': '持续时间', 'min': 1.0, 'max': 10.0, 'step': 0.5, 'default': 3.0, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['ratio', 'seconds'],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['威压'],
        'moment': 'sigil',
        'default_fx': 'cat.control',
        'playable': True,
    },
    'root': {
        'label': '定身',
        'category': 'control',
        'text': '定身 {seconds} 秒',
        'params': {
            'seconds': {'type': 'number', 'label': '时长', 'min': 0.3, 'max': 4.0, 'step': 0.1, 'default': 1.0, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['seconds'],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['受控'],
        'moment': 'chain',
        'default_fx': 'cat.root',
        'playable': True,
    },
    'root_extend': {
        'label': '延长定身',
        'category': 'control',
        'text': '延长定身 {seconds} 秒',
        'params': {
            'seconds': {'type': 'number', 'label': '延长时间', 'min': 0.2, 'max': 3.0, 'step': 0.1, 'default': 0.5, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['seconds'],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['受控'],
        'needs': ['受控'],
        'moment': 'chain',
        'default_fx': 'cat.root',
        'playable': True,
    },
    'stun': {
        'label': '眩晕',
        'category': 'control',
        'text': '眩晕 {seconds} 秒',
        'params': {
            'seconds': {'type': 'number', 'label': '时长', 'min': 0.3, 'max': 3.0, 'step': 0.1, 'default': 1.2, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['seconds'],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['受控'],
        'moment': 'quake',
        'default_fx': 'cat.control',
        'playable': True,
    },
    'status': {
        'label': '施加异常',
        'category': 'control',
        'text': '施加〔{status}〕',
        'params': {
            'status': {'type': 'enum', 'label': '异常类型', 'ref': '@statuses', 'default': 'sleep', 'display': 'enum'},
        },
        'param_order': ['status'],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['受控'],
        'moment': 'sigil',
        'default_fx': 'cat.control',
        'playable': True,
    },
    'taunt': {
        'label': '嘲讽',
        'category': 'control',
        'text': '嘲讽 {seconds} 秒',
        'params': {
            'seconds': {'type': 'number', 'label': '时长', 'min': 0.5, 'max': 5.0, 'step': 0.5, 'default': 2.0, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['seconds'],
        'requires_target': True,
        'default_target': 'near1',
        'provides': ['受控', '被攻击'],
        'moment': 'chain',
        'default_fx': 'cat.taunt',
        'playable': True,
    },
    'push': {
        'label': '击退 1 格',
        'category': 'displacement',
        'text': '击退 1 格（被挡时触发碰撞）',
        'param_order': [],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['位移'],
        'needs': ['被挡住'],
        'moment': 'quake',
        'default_fx': 'cat.displacement',
        'playable': True,
    },
    'pull': {
        'label': '拉到身边',
        'category': 'displacement',
        'text': '拉到身边',
        'param_order': [],
        'requires_target': True,
        'default_target': 'enemy_weak',
        'provides': ['位移'],
        'moment': 'chain',
        'default_fx': 'cat.displacement',
        'playable': True,
    },
    'leap': {
        'label': '突进贴身',
        'category': 'displacement',
        'text': '突进到目标身边并锁定',
        'param_order': [],
        'requires_target': True,
        'default_target': 'enemy_weak',
        'provides': ['位移'],
        'moment': 'dash',
        'default_fx': 'cat.pursuit',
        'playable': True,
    },
    'spikes': {
        'label': '铺设岩钉',
        'category': 'field',
        'text': '在脚下铺设岩钉',
        'param_order': [],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['岩钉'],
        'moment': 'quake',
        'default_fx': 'area_quake',
        'playable': True,
    },
    'shield': {
        'label': '护盾',
        'category': 'defense',
        'text': '获得 {ratio} 最大生命护盾',
        'params': {
            'ratio': {'type': 'number', 'label': '护盾比例', 'min': 0.02, 'max': 0.5, 'step': 0.01, 'default': 0.12, 'display': 'percent'},
        },
        'param_order': ['ratio'],
        'requires_target': True,
        'default_target': 'self',
        'provides': ['护盾'],
        'moment': 'ward',
        'default_fx': 'cat.shield',
        'playable': True,
    },
    'heal': {
        'label': '治疗',
        'category': 'defense',
        'text': '回复 {ratio} 最大生命',
        'params': {
            'ratio': {'type': 'number', 'label': '回复比例', 'min': 0.01, 'max': 0.6, 'step': 0.01, 'default': 0.08, 'display': 'percent'},
        },
        'param_order': ['ratio'],
        'requires_target': True,
        'default_target': 'ally_low',
        'provides': ['治疗'],
        'moment': 'bloom',
        'default_fx': 'cat.heal',
        'playable': True,
    },
    'cleanse': {
        'label': '净化异常',
        'category': 'defense',
        'text': '净化一个异常状态',
        'param_order': [],
        'requires_target': True,
        'default_target': 'ally_low',
        'provides': ['净化'],
        'moment': 'bloom',
        'default_fx': 'cat.cleanse',
        'playable': True,
    },
    'reflect': {
        'label': '反弹伤害',
        'category': 'defense',
        'text': '{seconds} 秒内反弹 {ratio} 直接伤害',
        'params': {
            'ratio': {'type': 'number', 'label': '反弹比例', 'min': 0.05, 'max': 0.6, 'step': 0.05, 'default': 0.2, 'display': 'percent'},
            'seconds': {'type': 'number', 'label': '持续时间', 'min': 1.0, 'max': 8.0, 'step': 0.5, 'default': 3.0, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['ratio', 'seconds'],
        'requires_target': True,
        'default_target': 'ally_low',
        'provides': ['反伤'],
        'moment': 'ward',
        'default_fx': 'cat.retaliation',
        'playable': True,
    },
    'dr': {
        'label': '团队减伤',
        'category': 'defense',
        'text': '{seconds} 秒内受到伤害 -{ratio}',
        'params': {
            'ratio': {'type': 'number', 'label': '减伤比例', 'min': 0.05, 'max': 0.5, 'step': 0.05, 'default': 0.15, 'display': 'percent'},
            'seconds': {'type': 'number', 'label': '持续时间', 'min': 1.0, 'max': 8.0, 'step': 0.5, 'default': 3.0, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['ratio', 'seconds'],
        'requires_target': True,
        'default_target': 'allies2',
        'provides': ['减伤'],
        'moment': 'ward',
        'default_fx': 'cat.guard',
        'playable': True,
    },
    'ctrl_immune': {
        'label': '免疫控制',
        'category': 'defense',
        'text': '{seconds} 秒免疫控制',
        'params': {
            'seconds': {'type': 'number', 'label': '持续时间', 'min': 0.5, 'max': 8.0, 'step': 0.5, 'default': 3.0, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['seconds'],
        'requires_target': True,
        'default_target': 'self',
        'provides': ['免控'],
        'moment': 'ward',
        'default_fx': 'cat.guard',
        'playable': True,
    },
    'energy': {
        'label': '回复能量',
        'category': 'resource',
        'text': '+{amount} 能量',
        'params': {
            'amount': {'type': 'integer', 'label': '能量值', 'min': 1, 'max': 100, 'step': 1, 'default': 10, 'display': 'integer'},
        },
        'param_order': ['amount'],
        'requires_target': True,
        'default_target': 'self',
        'provides': ['充能'],
        'moment': 'surge',
        'default_fx': 'cat.energy',
        'playable': True,
    },
    'drain': {
        'label': '掠夺能量',
        'category': 'resource',
        'text': '掠走 {amount} 能量',
        'params': {
            'amount': {'type': 'integer', 'label': '掠能量', 'min': 1, 'max': 60, 'step': 1, 'default': 10, 'display': 'integer'},
        },
        'param_order': ['amount'],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['低能量', '充能'],
        'moment': 'drain',
        'default_fx': 'cat.drain',
        'playable': True,
    },
    'haste': {
        'label': '攻速提升',
        'category': 'tempo',
        'text': '{seconds} 秒攻速 +{ratio}',
        'params': {
            'ratio': {'type': 'number', 'label': '攻速增幅', 'min': 0.05, 'max': 0.8, 'step': 0.05, 'default': 0.25, 'display': 'percent'},
            'seconds': {'type': 'number', 'label': '持续时间', 'min': 1.0, 'max': 10.0, 'step': 0.5, 'default': 3.0, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['ratio', 'seconds'],
        'requires_target': True,
        'default_target': 'self',
        'provides': ['加速'],
        'moment': 'surge',
        'default_fx': 'cat.combo',
        'playable': True,
    },
    'next_bonus': {
        'label': '下次本命增伤',
        'category': 'tempo',
        'text': '下一次本命伤害 +{ratio}',
        'params': {
            'ratio': {'type': 'number', 'label': '增伤比例', 'min': 0.05, 'max': 1.0, 'step': 0.05, 'default': 0.2, 'display': 'percent'},
        },
        'param_order': ['ratio'],
        'requires_target': True,
        'default_target': 'self',
        'provides': ['增伤'],
        'moment': 'surge',
        'default_fx': 'cat.energy',
        'playable': True,
    },
    'echo': {
        'label': '追加回响',
        'category': 'damage',
        'text': '追加 {ratio} 回响伤害',
        'params': {
            'ratio': {'type': 'number', 'label': '回响比例', 'min': 0.05, 'max': 1.0, 'step': 0.05, 'default': 0.3, 'display': 'percent'},
        },
        'param_order': ['ratio'],
        'requires_target': True,
        'default_target': 'target',
        'moment': 'surge',
        'default_fx': 'cat.burst',
        'playable': True,
    },
    'echo_next': {
        'label': '赋予下次本命回响',
        'category': 'tempo',
        'text': '下一次本命追加 {ratio} 回响',
        'params': {
            'ratio': {'type': 'number', 'label': '回响比例', 'min': 0.05, 'max': 1.0, 'step': 0.05, 'default': 0.5, 'display': 'percent'},
        },
        'param_order': ['ratio'],
        'requires_target': True,
        'default_target': 'recipient',
        'provides': ['回响'],
        'moment': 'surge',
        'default_fx': 'cat.chain',
        'playable': True,
    },
    'hunt': {
        'label': '全队集火标记',
        'category': 'debuff',
        'text': '全队对其伤害 +{ratio} 直至倒下',
        'params': {
            'ratio': {'type': 'number', 'label': '集火增伤', 'min': 0.05, 'max': 0.5, 'step': 0.02, 'default': 0.12, 'display': 'percent'},
        },
        'param_order': ['ratio'],
        'requires_target': True,
        'default_target': 'enemy_weak',
        'provides': ['集火'],
        'moment': 'chain',
        'default_fx': 'cat.pursuit',
        'playable': True,
    },
    'ramp': {
        'label': '连续攻击叠攻速',
        'category': 'tempo',
        'text': '连打同目标每次攻速 +{step}（最高 +{cap}）',
        'params': {
            'step': {'type': 'number', 'label': '每层攻速', 'min': 0.02, 'max': 0.2, 'step': 0.01, 'default': 0.05, 'display': 'percent'},
            'cap': {'type': 'number', 'label': '上限', 'min': 0.1, 'max': 0.8, 'step': 0.05, 'default': 0.3, 'display': 'percent'},
        },
        'param_order': ['step', 'cap'],
        'requires_target': True,
        'default_target': 'self',
        'moment': 'surge',
        'default_fx': 'cat.combo',
        'playable': True,
    },
    'kill_stack': {
        'label': '击倒叠层攻速',
        'category': 'tempo',
        'text': '本场攻速 +10%（最多 {max_stacks} 层）',
        'params': {
            'max_stacks': {'type': 'integer', 'label': '最大层数', 'min': 1, 'max': 8, 'step': 1, 'default': 3, 'display': 'integer'},
        },
        'param_order': ['max_stacks'],
        'requires_target': True,
        'default_target': 'self',
        'moment': 'surge',
        'default_fx': 'cat.combo',
        'playable': True,
    },
    'beacon': {
        'label': '感电信标',
        'category': 'mark',
        'text': '标记 {seconds} 秒，全队命中各叠 1 层〔感电〕',
        'params': {
            'seconds': {'type': 'number', 'label': '持续时间', 'min': 1.0, 'max': 12.0, 'step': 0.5, 'default': 6.0, 'unit': 's', 'display': 'seconds'},
        },
        'param_order': ['seconds'],
        'requires_target': True,
        'default_target': 'target',
        'provides': ['层:shock'],
        'moment': 'chain',
        'default_fx': 'cat.chain',
        'playable': True,
    },
    'execute': {
        'label': '直接处决',
        'category': 'damage',
        'text': '直接击倒目标',
        'param_order': [],
        'requires_target': True,
        'default_target': 'target',
        'moment': 'execute',
        'default_fx': 'cat.execute',
        'playable': True,
    },
    'multiscale': {
        'label': '多重鳞片（满血减半）',
        'category': 'passive',
        'text': '满生命时受到的首次直接伤害减半',
        'param_order': [],
        'requires_target': False,
        'allowed_triggers': ['passive'],
        'moment': 'ward',
        'default_fx': 'cat.guard',
        'playable': True,
    },
    'reap': {
        'label': '残血收割增伤',
        'category': 'passive',
        'text': '本命对生命低于 50% 的目标伤害 +{ratio}',
        'params': {
            'ratio': {'type': 'number', 'label': '增伤比例', 'min': 0.05, 'max': 1.0, 'step': 0.05, 'default': 0.35, 'display': 'percent'},
        },
        'param_order': ['ratio'],
        'requires_target': False,
        'allowed_triggers': ['passive'],
        'needs': ['残血敌人'],
        'moment': 'execute',
        'default_fx': 'cat.execute',
        'playable': True,
    },
    'pierce': {
        'label': '穿透无视威压',
        'category': 'passive',
        'text': '本命伤害 +{ratio} 且无视目标威压',
        'params': {
            'ratio': {'type': 'number', 'label': '增伤比例', 'min': 0.05, 'max': 1.0, 'step': 0.05, 'default': 0.15, 'display': 'percent'},
        },
        'param_order': ['ratio'],
        'requires_target': False,
        'allowed_triggers': ['passive'],
        'moment': 'burst',
        'default_fx': 'cat.pierce',
        'playable': True,
    },
    'guard_ally': {
        'label': '替身保命守护',
        'category': 'passive',
        'text': '2 格内队友受致命伤时保留 1 生命并获 {ratio} 护盾，自身失 {ratio} 生命',
        'params': {
            'ratio': {'type': 'number', 'label': '护盾/代价比例', 'min': 0.05, 'max': 0.5, 'step': 0.05, 'default': 0.15, 'display': 'percent'},
        },
        'param_order': ['ratio'],
        'requires_target': False,
        'allowed_triggers': ['guardian'],
        'provides': ['护盾'],
        'moment': 'ward',
        'default_fx': 'cat.rescue',
        'playable': True,
    },
}

SELECTORS: dict[str, dict[str, Any]] = {
    'target': {'label': '当前目标', 'group': 'context', 'requires_ctx': ['target']},
    'attacker': {'label': '攻击者', 'group': 'context', 'requires_ctx': ['attacker']},
    'patient': {'label': '被治疗/危急队友', 'group': 'context', 'requires_ctx': ['patient']},
    'recipient': {'label': '被充能队友', 'group': 'context', 'requires_ctx': ['recipient']},
    'self': {'label': '自身', 'group': 'self'},
    'adj': {'label': '目标邻格所有敌人', 'group': 'enemy', 'requires_ctx': ['target']},
    'adj1': {'label': '目标邻格 1 名敌人', 'group': 'enemy', 'requires_ctx': ['target']},
    'near1': {'label': '1 格内所有敌人', 'group': 'enemy'},
    'near2': {'label': '2 格内所有敌人', 'group': 'enemy'},
    'near3': {'label': '3 格内所有敌人', 'group': 'enemy'},
    'all': {'label': '全场所有敌人', 'group': 'enemy'},
    'nearest': {'label': '最近的敌人', 'group': 'enemy'},
    'nearest3': {'label': '3 格内最近的敌人', 'group': 'enemy'},
    'other2': {'label': '2 格内另一名敌人', 'group': 'enemy'},
    'enemy_energy': {'label': '3 格内能量最高的敌人', 'group': 'enemy'},
    'enemy_energy_all': {'label': '全场能量最高的敌人', 'group': 'enemy'},
    'enemy_weak': {'label': '3 格内生命比例最低的敌人', 'group': 'enemy'},
    'front': {'label': '正前方的敌人', 'group': 'enemy'},
    'taunted': {'label': '被自己嘲讽的敌人', 'group': 'enemy'},
    'ally_low': {'label': '2 格内生命最低的队友', 'group': 'ally'},
    'ally_atk': {'label': '2 格内攻击最高的队友', 'group': 'ally'},
    'allies2': {'label': '2 格内所有队友', 'group': 'ally'},
    'team': {'label': '全体队友', 'group': 'ally'},
}

MOMENTS: dict[str, dict[str, str]] = {
    'sigil': {'label': '印记（叠层/破绽/威压）'},
    'burst': {'label': '爆发（追加/引爆伤害）'},
    'execute': {'label': '处决（斩杀/收割）'},
    'ward': {'label': '守护（护盾/减伤/反伤）'},
    'bloom': {'label': '绽放（治疗/净化）'},
    'surge': {'label': '涌动（充能/加速/回响）'},
    'drain': {'label': '汲取（掠夺能量）'},
    'chain': {'label': '束缚（定身/嘲讽/拉拽）'},
    'quake': {'label': '震击（眩晕/击退/岩钉）'},
    'dash': {'label': '突进（位移贴身）'},
}

TOKEN_DEFS: dict[str, dict[str, Any]] = {
    '受控': {'rare': False, 'description': '眩晕、定身、睡眠、冰冻、麻痹或嘲讽'},
    '被挡住': {'rare': True, 'engine': 'wall', 'description': '目标身后被岩墙、棋盘边界或单位阻挡'},
    '岩墙': {'rare': True, 'engine': 'wall', 'description': '岩墙制造者立起的阻挡格'},
    '破绽': {'rare': False, 'description': '目标受到伤害提高的易伤窗口'},
    '威压': {'rare': False, 'description': '目标造成伤害降低的压制窗口'},
    '低能量': {'rare': True, 'description': '目标能量被掠夺到低水位'},
    '位移': {'rare': False, 'description': '击退、拉拽或突进位移'},
    '麻痹': {'rare': True, 'description': '满层感电或直接麻痹触发'},
    '残血敌人': {'rare': False, 'description': '低血量收割目标'},
    '满血目标': {'rare': True, 'description': '尚未受伤的目标'},
    '层:burn': {'label': '灼烧层数', 'rare': False},
    '层:toxin': {'label': '剧毒层数', 'rare': False},
    '层:shock': {'label': '感电层数', 'rare': False},
    '层:frost': {'label': '寒霜层数', 'rare': False},
}


def _route_name(final: int) -> str:
    from data import pokedex
    return pokedex().species_record(final).get('name_zh') or str(final)


def _compute_supply_counts() -> dict[str, tuple[int, list[str]]]:
    """Count how many routes/machines in PokeTactics supply each condition resource."""
    import arena_engines as eng
    import arena_signatures as sg

    providers: dict[str, list[str]] = {
        'blocked': [],
        'controlled': [],
        'blocked_or_controlled': [],
        'exposed': [],
        'marks': [],
        'shocked': [],
        'para': [],
        'energy_le': [],
        'hp_le': [],
        'full': [],
        'adjacent': [],
        'basic': [],
    }
    # Wall makers supply blocked
    wall_makers = [_route_name(f) for f in eng.WALL_MAKERS]
    wall_makers.append('技能机·隐形岩')
    providers['blocked'] = list(dict.fromkeys(wall_makers))

    for final, spec in sorted(sg.SIGNATURES.items()):
        name = _route_name(final)
        for fx in spec['fx']:
            kind = fx[0]
            if kind in ('stun', 'root', 'root_extend', 'taunt', 'status'):
                providers['controlled'].append(name)
            if kind == 'expose':
                providers['exposed'].append(name)
            if kind in ('marks', 'multihit', 'spread', 'beacon'):
                providers['marks'].append(name)
                if (kind == 'marks' and fx[1] == 'shock') or kind == 'beacon':
                    providers['shocked'].append(name)
                    providers['para'].append(name)
            if kind == 'drain':
                providers['energy_le'].append(name)
            if kind in ('dmg', 'detonate', 'ignite', 'echo', 'multihit'):
                providers['hp_le'].append(name)

    providers['blocked_or_controlled'] = list(dict.fromkeys(providers['blocked'] + providers['controlled']))
    for k in list(providers):
        providers[k] = list(dict.fromkeys(providers[k]))
    return {k: (len(v), v[:8]) for k, v in providers.items()}


def load_fx_recipe_ids() -> list[str]:
    """Read available FX recipe IDs from assets/vfx/*.json (read-only)."""
    vfx_dir = ROOT / 'assets' / 'vfx'
    ids: set[str] = set()
    if vfx_dir.is_dir():
        for path in sorted(vfx_dir.glob('*.json')):
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            recipes = data.get('recipes')
            if isinstance(recipes, dict):
                ids.update(k for k in recipes if isinstance(k, str))
    return sorted(ids)


def export_vocab() -> dict[str, Any]:
    """Export PokeTactics closed building-block vocabulary as effect-vocab.v1."""
    import arena_keywords as kw

    supply = _compute_supply_counts()
    conditions = copy.deepcopy(CONDITIONS)
    for key, cdef in conditions.items():
        cnt, names = supply.get(key, (0, []))
        cdef['supply_count'] = cnt
        if names:
            cdef['providers'] = names

    tokens = copy.deepcopy(TOKEN_DEFS)
    tokens['被挡住']['supply_count'] = supply['blocked'][0]
    tokens['岩墙']['supply_count'] = supply['blocked'][0]
    tokens['受控']['supply_count'] = supply['controlled'][0]
    tokens['破绽']['supply_count'] = supply['exposed'][0]
    tokens['低能量']['supply_count'] = supply['energy_le'][0]

    keywords_list = [
        {
            'value': k,
            'label': spec['name'],
            'axis': spec['axis'],
            'color': kw.AXES[spec['axis']]['color'],
        }
        for k, spec in kw.KEYWORDS.items()
    ]

    return {
        'schema_version': 1,
        'kind': 'effect_vocab',
        'game': 'poketactics',
        'version': 'arena_v4',
        'description': 'PokeTactics 专属机制封闭积木词表（自动同步自 sim/arena_v3.py、sim/arena_signatures.py 与 sim/arena_engines.py）。',
        'lists': {
            'marks': [
                {'value': k, 'label': MARK_LABELS[k], 'color': MARK_COLORS[k]}
                for k in ('burn', 'toxin', 'shock', 'frost')
            ],
            'statuses': [{'value': k, 'label': v} for k, v in STATUS_LABELS.items()],
            'dmg_bases': [{'value': k, 'label': v} for k, v in DMG_BASE_LABELS.items()],
            'keywords': keywords_list,
        },
        'triggers': copy.deepcopy(TRIGGERS),
        'conditions': conditions,
        'effects': copy.deepcopy(EFFECTS),
        'selectors': copy.deepcopy(SELECTORS),
        'tokens': tokens,
        'moments': copy.deepcopy(MOMENTS),
    }


def _fmt_num(value: Any, display: str | None = None) -> str:
    if isinstance(value, bool):
        return '是' if value else '否'
    if isinstance(value, (int, float)):
        if display == 'percent':
            pct = value * 100.0
            if abs(pct - round(pct)) < 1e-6:
                return f'{int(round(pct))}%'
            return f'{pct:.1f}%'
        if isinstance(value, float) and abs(value - round(value)) < 1e-6:
            return str(int(round(value)))
        return f'{value:g}'
    return str(value)


def _format_template(template: str, params: dict[str, Any], param_defs: dict[str, Any]) -> str:
    def repl(match: re.Match[str]) -> str:
        key = match.group(1)
        val = params.get(key)
        pdef = param_defs.get(key, {}) if isinstance(param_defs, dict) else {}
        if key == 'mark' and isinstance(val, str):
            return MARK_LABELS.get(val, val)
        if key == 'status' and isinstance(val, str):
            return STATUS_LABELS.get(val, val)
        if key == 'base' and isinstance(val, str):
            return '' if val == 'lost' else DMG_BASE_LABELS.get(val, val)
        display = pdef.get('display') if isinstance(pdef, dict) else None
        return _fmt_num(val, display)

    return re.sub(r'\{([a-z0-9_]+)\}', repl, template)


def render_spec_text(spec: dict[str, Any], vocab: dict[str, Any] | None = None) -> str:
    """Generate readable Chinese card text directly from building blocks."""
    vocab = vocab or export_vocab()
    trig = spec.get('trigger') or {}
    trig_key = trig.get('on', '')
    tdef = vocab['triggers'].get(trig_key)
    proposal_labels = {
        (p.get('kind'), p.get('key')): p.get('label') or p.get('key')
        for p in (spec.get('proposals') or [])
        if isinstance(p, dict)
    }

    if tdef:
        head = _format_template(tdef['text'], trig, tdef.get('params') or {})
    else:
        lbl = proposal_labels.get(('trigger', trig_key), trig_key or '未知触发')
        head = f'【{lbl}（提案）】'

    cond_parts: list[str] = []
    for cond in spec.get('conditions') or []:
        ckey = cond.get('is', '')
        cdef = vocab['conditions'].get(ckey)
        if cdef:
            cond_parts.append(_format_template(cdef['text'], cond, cdef.get('params') or {}))
        else:
            lbl = proposal_labels.get(('condition', ckey), ckey or '未知条件')
            cond_parts.append(f'满足〔{lbl}（提案）〕时，')

    eff_parts: list[str] = []
    selectors = vocab.get('selectors') or {}
    for eff in spec.get('effects') or []:
        ekey = eff.get('do', '')
        edef = vocab['effects'].get(ekey)
        to_key = eff.get('to')
        sel_obj = selectors.get(to_key) if to_key else None
        sel_label = sel_obj['label'] if isinstance(sel_obj, dict) else (sel_obj or (to_key or ''))
        if edef:
            body = _format_template(edef['text'], eff, edef.get('params') or {})
            if edef.get('requires_target', True) and sel_label:
                eff_parts.append(f'对{sel_label}{body}')
            else:
                eff_parts.append(body)
        else:
            lbl = proposal_labels.get(('effect', ekey), ekey or '未知效果')
            prefix = f'对{sel_label}' if sel_label else ''
            eff_parts.append(f'{prefix}{lbl}（提案）')

    limits = spec.get('limits') or {}
    limit_parts: list[str] = []
    cd = limits.get('cooldown') or 0
    if cd:
        scope = '同一目标 ' if limits.get('per_target') else ''
        limit_parts.append(f'{scope}{_fmt_num(cd)} 秒一次')
    uses = limits.get('uses')
    if uses is not None:
        limit_parts.append(f'每战 {int(uses)} 次')

    tail = f"（{'，'.join(limit_parts)}）" if limit_parts else ''
    return f"{head}{''.join(cond_parts)}{'，并'.join(eff_parts)}{tail}"


def derive_tokens(spec: dict[str, Any], vocab: dict[str, Any] | None = None) -> dict[str, list[str]]:
    """Derive provides / needs resource tokens directly from a spec's blocks."""
    vocab = vocab or export_vocab()
    provides: list[str] = []
    needs: list[str] = []

    def expand(tokens: list[str], params: dict[str, Any]) -> list[str]:
        out: list[str] = []
        for tok in tokens:
            expanded = re.sub(
                r'\{([a-z0-9_]+)\}',
                lambda m: str(params.get(m.group(1), m.group(1))),
                tok,
            )
            out.append(expanded)
        return out

    trig = spec.get('trigger') or {}
    tdef = vocab['triggers'].get(trig.get('on', ''))
    if tdef:
        provides.extend(expand(tdef.get('provides') or [], trig))
        needs.extend(expand(tdef.get('needs') or [], trig))

    for cond in spec.get('conditions') or []:
        cdef = vocab['conditions'].get(cond.get('is', ''))
        if cdef:
            needs.extend(expand(cdef.get('needs') or [], cond))

    for eff in spec.get('effects') or []:
        edef = vocab['effects'].get(eff.get('do', ''))
        if edef:
            provides.extend(expand(edef.get('provides') or [], eff))
            needs.extend(expand(edef.get('needs') or [], eff))

    for prop in spec.get('proposals') or []:
        if isinstance(prop, dict):
            provides.extend(prop.get('provides') or [])
            needs.extend(prop.get('needs') or [])

    return {
        'provides': list(dict.fromkeys(provides)),
        'needs': list(dict.fromkeys(needs)),
    }


def export_signature(final: int, vocab: dict[str, Any] | None = None) -> dict[str, Any]:
    """Export one entry from sim/arena_signatures.SIGNATURES as effect-spec.v1."""
    import arena_signatures as sg

    if final not in sg.SIGNATURES:
        raise KeyError(f'Unknown signature route final: {final}')
    raw = sg.SIGNATURES[final]
    vocab = vocab or export_vocab()

    trigger: dict[str, Any] = {'on': raw['on']}
    if raw['n'] is not None:
        trigger['n'] = int(raw['n']) if raw['on'] == 'basic' else float(raw['n'])
    if raw['thr'] is not None:
        trigger['thr'] = float(raw['thr'])

    conditions: list[dict[str, Any]] = []
    for ctuple in raw['cond']:
        ckey = ctuple[0]
        cdef = CONDITIONS[ckey]
        entry: dict[str, Any] = {'is': ckey}
        for pname, pval in zip(cdef.get('param_order', ()), ctuple[1:]):
            entry[pname] = pval
        conditions.append(entry)

    effects: list[dict[str, Any]] = []
    for ftuple in raw['fx']:
        ekey = ftuple[0]
        edef = EFFECTS[ekey]
        entry = {'do': ekey}
        needs_target = edef.get('requires_target', True)
        param_vals = ftuple[1:-1] if needs_target else ftuple[1:]
        if needs_target:
            entry['to'] = ftuple[-1]
        for pname, pval in zip(edef.get('param_order', ()), param_vals):
            entry[pname] = pval
        effects.append(entry)

    spec: dict[str, Any] = {
        'schema_version': 1,
        'kind': 'effect_spec',
        'id': f'sig:{final}',
        'name': raw['name'],
        'owner': {'kind': 'unit', 'ref': str(final), 'name': _route_name(final)},
        'keyword': raw['keyword'],
        'trigger': trigger,
        'conditions': conditions,
        'effects': effects,
        'limits': {
            'cooldown': float(raw['cd']),
            'per_target': bool(raw['cd_target']),
            'uses': int(raw['limit']) if raw['limit'] is not None else None,
        },
        'idea': raw['idea'],
        'text': {
            'auto': False,
            'override': raw['text'],
        },
        'core': [str(raw['core'][0]), str(raw['core'][1])],
        'status': 'playable',
    }
    spec['text']['rendered'] = render_spec_text(spec, vocab)
    return spec


def export_all_signatures(vocab: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Export all 73 signatures keyed by 'sig:<final>'."""
    import arena_signatures as sg

    vocab = vocab or export_vocab()
    return {f'sig:{final}': export_signature(final, vocab) for final in sorted(sg.SIGNATURES)}


def _extract_numbers(text: str) -> list[str]:
    return re.findall(r'\d+(?:\.\d+)?%?', text or '')


def check_core_collision(spec: dict[str, Any]) -> dict[str, Any]:
    """Check whether this spec's (trigger, effect_kinds) core collides with another route."""
    import arena_signatures as sg

    owner_ref = str((spec.get('owner') or {}).get('ref', ''))
    try:
        own_final = int(owner_ref)
    except ValueError:
        own_final = None

    trig_on = (spec.get('trigger') or {}).get('on', '')
    eff_sig = '+'.join(e.get('do', '') for e in (spec.get('effects') or []))
    cond_sig = '+'.join(c.get('is', '') for c in (spec.get('conditions') or []))
    candidate_shape = (trig_on, cond_sig, eff_sig)

    collisions: list[dict[str, Any]] = []
    for final, raw in sorted(sg.SIGNATURES.items()):
        if final == own_final:
            continue
        other_eff = '+'.join(fx[0] for fx in raw['fx'])
        other_cond = '+'.join(c[0] for c in raw['cond'])
        if (raw['on'], other_cond, other_eff) == candidate_shape:
            collisions.append({
                'id': f'sig:{final}',
                'owner': _route_name(final),
                'name': raw['name'],
                'core': list(raw['core']),
            })
    return {'collides': bool(collisions), 'matches': collisions}


def validate_spec(
    spec: Any,
    vocab: dict[str, Any] | None = None,
    *,
    known_fx_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Validate an effect-spec.v1 dict against PokeTactics' closed vocabulary.

    Returns:
      {
        valid: bool,           # structurally valid schema + in-range params
        playable: bool,        # can be compiled & run in the battle engine
        is_proposal: bool,     # references non-playable / unknown proposal blocks
        errors: list[str],     # blocking errors (with field paths)
        proposal_reasons: list[str],
        warnings: list[str],   # non-blocking hints (e.g. override number mismatch, ctx hint)
        auto_text: str,
        display_text: str,
        tokens: {provides, needs},
        collision: {collides, matches},
      }
    """
    vocab = vocab or export_vocab()
    if known_fx_ids is None:
        known_fx_ids = set(load_fx_recipe_ids())

    errors: list[str] = []
    proposal_reasons: list[str] = []
    warnings: list[str] = []

    if not isinstance(spec, dict):
        return {
            'valid': False, 'playable': False, 'is_proposal': False,
            'errors': ['/: spec must be a JSON object'], 'proposal_reasons': [], 'warnings': [],
            'auto_text': '', 'display_text': '', 'tokens': {'provides': [], 'needs': []},
            'collision': {'collides': False, 'matches': []},
        }

    if spec.get('schema_version') != 1:
        errors.append('schema_version: must be 1')
    if spec.get('kind') != 'effect_spec':
        errors.append('kind: must be "effect_spec"')
    if not isinstance(spec.get('id'), str) or not re.match(r'^[A-Za-z0-9_.:-]{1,64}$', spec['id']):
        errors.append('id: must be a non-empty identifier (A-Za-z0-9_.:-)')
    if not isinstance(spec.get('name'), str) or not spec['name'].strip():
        errors.append('name: must be a non-empty string')

    declared_proposals = {
        (p.get('kind'), p.get('key'))
        for p in (spec.get('proposals') or [])
        if isinstance(p, dict)
    }

    lists = vocab.get('lists') or {}

    def _allowed_list(ref: str) -> list[str]:
        key = ref[1:] if ref.startswith('@') else ref
        items = lists.get(key) or []
        return [item['value'] if isinstance(item, dict) else item for item in items]

    def _check_param(path: str, pdef: Any, val: Any) -> None:
        if isinstance(pdef, list) and len(pdef) == 2:
            lo, hi = pdef
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                errors.append(f'{path}: 必须为数字')
            elif not lo <= val <= hi:
                errors.append(f'{path}: {val} 超出范围 [{lo}, {hi}]')
            return
        if isinstance(pdef, str) and pdef.startswith('@'):
            allowed = _allowed_list(pdef)
            if val not in allowed:
                errors.append(f'{path}: "{val}" 不在 {pdef} ({", ".join(allowed)}) 中')
            return
        if not isinstance(pdef, dict):
            return
        ptype = pdef.get('type')
        if ptype == 'integer':
            if isinstance(val, bool) or not isinstance(val, int):
                errors.append(f'{path}: 必须为整数')
                return
            if 'min' in pdef and val < pdef['min']:
                errors.append(f'{path}: {val} 小于最小值 {pdef["min"]}')
            if 'max' in pdef and val > pdef['max']:
                errors.append(f'{path}: {val} 大于最大值 {pdef["max"]}')
        elif ptype == 'number':
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                errors.append(f'{path}: 必须为数字')
                return
            if 'min' in pdef and val < pdef['min']:
                errors.append(f'{path}: {val} 小于最小值 {pdef["min"]}')
            if 'max' in pdef and val > pdef['max']:
                errors.append(f'{path}: {val} 大于最大值 {pdef["max"]}')
        elif ptype == 'enum':
            allowed = pdef.get('enum') or (_allowed_list(pdef['ref']) if pdef.get('ref') else [])
            if val not in allowed:
                errors.append(f'{path}: "{val}" 不是合法选项（允许：{", ".join(allowed)}）')
        elif ptype == 'boolean' and not isinstance(val, bool):
            errors.append(f'{path}: 必须为布尔值')
        elif ptype == 'string' and not isinstance(val, str):
            errors.append(f'{path}: 必须为字符串')

    # 1. Trigger
    trig = spec.get('trigger')
    trig_ctx: set[str] = set()
    trig_on = ''
    if not isinstance(trig, dict) or not isinstance(trig.get('on'), str):
        errors.append('trigger.on: 缺少触发器')
    else:
        trig_on = trig['on']
        tdef = vocab['triggers'].get(trig_on)
        if tdef is None:
            if ('trigger', trig_on) in declared_proposals or spec.get('status') == 'proposal':
                proposal_reasons.append(f'trigger.on: "{trig_on}" 不在封闭词表中（提案积木，需 Agent 实现）')
            else:
                errors.append(f'trigger.on: 未知触发器 "{trig_on}"（不在封闭词表中，可另存为提案）')
        else:
            trig_ctx = set(tdef.get('ctx') or ())
            if tdef.get('playable') is False:
                proposal_reasons.append(f'trigger.on: "{trig_on}" 为提案积木，暂不可试玩')
            tparams = tdef.get('params') or {}
            for pname, pdef in tparams.items():
                if pname not in trig:
                    errors.append(f'trigger.{pname}: 缺少必填参数')
                else:
                    _check_param(f'trigger.{pname}', pdef, trig[pname])
            for extra in set(trig) - {'on'} - set(tparams):
                errors.append(f'trigger.{extra}: 未声明的参数')

    # 2. Conditions
    conds = spec.get('conditions', [])
    if not isinstance(conds, list):
        errors.append('conditions: 必须为数组')
        conds = []
    for idx, cond in enumerate(conds):
        if not isinstance(cond, dict) or not isinstance(cond.get('is'), str):
            errors.append(f'conditions[{idx}].is: 缺少条件类型')
            continue
        ckey = cond['is']
        cdef = vocab['conditions'].get(ckey)
        if cdef is None:
            if ('condition', ckey) in declared_proposals or spec.get('status') == 'proposal':
                proposal_reasons.append(f'conditions[{idx}].is: "{ckey}" 不在封闭词表中（提案积木）')
            else:
                errors.append(f'conditions[{idx}].is: 未知条件 "{ckey}"（不在封闭词表中，可另存为提案）')
            continue
        if cdef.get('playable') is False:
            proposal_reasons.append(f'conditions[{idx}].is: "{ckey}" 为提案积木，暂不可试玩')
        req_ctx = set(cdef.get('requires_ctx') or ())
        if trig_on in vocab['triggers'] and req_ctx and not (req_ctx <= trig_ctx):
            missing = ', '.join(sorted(req_ctx - trig_ctx))
            warnings.append(f'conditions[{idx}] ({cdef["label"]}): 触发「{vocab["triggers"][trig_on]["label"]}」通常不提供 {missing}，该条件可能恒不满足')
        cparams = cdef.get('params') or {}
        for pname, pdef in cparams.items():
            if pname not in cond:
                errors.append(f'conditions[{idx}].{pname}: 缺少必填参数')
            else:
                _check_param(f'conditions[{idx}].{pname}', pdef, cond[pname])
        for extra in set(cond) - {'is'} - set(cparams):
            errors.append(f'conditions[{idx}].{extra}: 未声明的参数')

    # 3. Effects
    effects = spec.get('effects')
    if not isinstance(effects, list) or not effects:
        errors.append('effects: 至少需要 1 个效果积木')
        effects = []
    selectors = vocab.get('selectors') or {}
    for idx, eff in enumerate(effects):
        if not isinstance(eff, dict) or not isinstance(eff.get('do'), str):
            errors.append(f'effects[{idx}].do: 缺少效果类型')
            continue
        ekey = eff['do']
        edef = vocab['effects'].get(ekey)
        if edef is None:
            if ('effect', ekey) in declared_proposals or spec.get('status') == 'proposal':
                proposal_reasons.append(f'effects[{idx}].do: "{ekey}" 不在封闭词表中（提案积木）')
            else:
                errors.append(f'effects[{idx}].do: 未知效果 "{ekey}"（不在封闭词表中，可另存为提案）')
            continue
        if edef.get('playable') is False:
            proposal_reasons.append(f'effects[{idx}].do: "{ekey}" 为提案积木，暂不可试玩')
        allowed_triggers = edef.get('allowed_triggers')
        if allowed_triggers and trig_on and trig_on not in allowed_triggers:
            errors.append(f'effects[{idx}].do: "{ekey}" 仅支持触发器 {", ".join(allowed_triggers)}')
        needs_target = edef.get('requires_target', True)
        to_val = eff.get('to')
        if needs_target:
            if not isinstance(to_val, str) or not to_val:
                errors.append(f'effects[{idx}].to: 缺少目标选择器')
            elif to_val not in selectors:
                if ('selector', to_val) in declared_proposals or spec.get('status') == 'proposal':
                    proposal_reasons.append(f'effects[{idx}].to: "{to_val}" 为提案选择器')
                else:
                    errors.append(f'effects[{idx}].to: 未知目标选择器 "{to_val}"')
            else:
                sel_def = selectors[to_val]
                if isinstance(sel_def, dict) and trig_on in vocab['triggers']:
                    sel_req = set(sel_def.get('requires_ctx') or ())
                    if sel_req and not (sel_req <= trig_ctx):
                        warnings.append(f'effects[{idx}].to ({sel_def["label"]}): 触发「{vocab["triggers"][trig_on]["label"]}」可能缺少 {",".join(sorted(sel_req))}')
        elif to_val is not None and to_val not in selectors:
            errors.append(f'effects[{idx}].to: 未知目标选择器 "{to_val}"')

        eparams = edef.get('params') or {}
        for pname, pdef in eparams.items():
            if pname not in eff:
                errors.append(f'effects[{idx}].{pname}: 缺少必填参数')
            else:
                _check_param(f'effects[{idx}].{pname}', pdef, eff[pname])
        for extra in set(eff) - {'do', 'to', 'fx'} - set(eparams):
            errors.append(f'effects[{idx}].{extra}: 未声明的参数')

        fx_id = eff.get('fx')
        if fx_id is not None:
            if not isinstance(fx_id, str) or not re.match(r'^[A-Za-z0-9_.:-]{1,64}$', fx_id):
                errors.append(f'effects[{idx}].fx: 特效配方 ID 格式非法')
            elif known_fx_ids and fx_id not in known_fx_ids:
                warnings.append(f'effects[{idx}].fx: 配方 "{fx_id}" 未在本地 assets/vfx 中找到，回放将退回默认招牌模板')

    # 4. Limits
    limits = spec.get('limits')
    if limits is not None:
        if not isinstance(limits, dict):
            errors.append('limits: 必须为对象')
        else:
            cd = limits.get('cooldown', 0)
            if isinstance(cd, bool) or not isinstance(cd, (int, float)) or not 0 <= cd <= 120:
                errors.append('limits.cooldown: 必须在 0–120 秒之间')
            if 'per_target' in limits and not isinstance(limits['per_target'], bool):
                errors.append('limits.per_target: 必须为布尔值')
            uses = limits.get('uses')
            if uses is not None and (isinstance(uses, bool) or not isinstance(uses, int) or not 1 <= uses <= 99):
                errors.append('limits.uses: 必须为 1–99 的整数或 null')

    # 5. Keyword check
    keyword = spec.get('keyword')
    if keyword is not None:
        allowed_kw = _allowed_list('@keywords')
        if allowed_kw and keyword not in allowed_kw:
            errors.append(f'keyword: 未知词条 "{keyword}"')

    # 6. Auto text & override numeric consistency warning
    auto_text = render_spec_text(spec, vocab) if isinstance(trig, dict) and effects else ''
    text_obj = spec.get('text') or {}
    override = text_obj.get('override') if isinstance(text_obj, dict) else None
    use_auto = text_obj.get('auto', True) if isinstance(text_obj, dict) else True
    display_text = auto_text if (use_auto or not override) else override
    if override and not use_auto and auto_text:
        auto_nums = set(_extract_numbers(auto_text))
        over_nums = set(_extract_numbers(override))
        if auto_nums and over_nums != auto_nums:
            warnings.append(
                f'text.override: 手写文案中的数字 ({", ".join(sorted(over_nums)) or "无"}) 与自动文案 ({", ".join(sorted(auto_nums))}) 不完全一致'
            )

    is_proposal = bool(proposal_reasons) or spec.get('status') == 'proposal'
    valid = len(errors) == 0
    playable = valid and not is_proposal
    return {
        'valid': valid,
        'playable': playable,
        'is_proposal': is_proposal,
        'errors': errors,
        'proposal_reasons': proposal_reasons,
        'warnings': warnings,
        'auto_text': auto_text,
        'display_text': display_text,
        'tokens': derive_tokens(spec, vocab),
        'collision': check_core_collision(spec),
    }


def compile_signature(
    spec: dict[str, Any],
    vocab: dict[str, Any] | None = None,
    *,
    include_fx_meta: bool = False,
) -> dict[str, Any]:
    """Compile a validated effect-spec.v1 dict into PokeTactics' native SIGNATURES dict shape.

    Raises ValueError if the spec is invalid or is a non-playable proposal.
    """
    vocab = vocab or export_vocab()
    check = validate_spec(spec, vocab)
    if not check['playable']:
        reasons = check['errors'] + check['proposal_reasons']
        raise ValueError('机制无法编译试玩：' + '；'.join(reasons or ['提案积木需 Agent 实现']))

    trig = spec['trigger']
    trig_on = trig['on']
    n_val = None
    thr_val = None
    if trig_on == 'basic':
        n_val = int(trig['n'])
    elif trig_on == 'tick':
        n_val = float(trig['n'])
    elif trig_on in ('low', 'ally_low'):
        thr_val = float(trig['thr'])

    cond_tuples: list[tuple[Any, ...]] = []
    for cond in spec.get('conditions') or []:
        ckey = cond['is']
        order = CONDITIONS[ckey].get('param_order', ())
        cond_tuples.append((ckey, *(cond[p] for p in order)))

    fx_tuples: list[tuple[Any, ...]] = []
    fx_recipes: list[str] = []
    fx_by_effect: list[dict[str, Any]] = []
    for idx, eff in enumerate(spec['effects']):
        ekey = eff['do']
        edef = EFFECTS[ekey]
        order = edef.get('param_order', ())
        vals = [eff[p] for p in order]
        if edef.get('requires_target', True):
            vals.append(eff['to'])
        fx_tuples.append((ekey, *vals))
        if eff.get('fx'):
            fx_recipes.append(eff['fx'])
            fx_by_effect.append({
                'index': idx,
                'do': ekey,
                'to': eff.get('to'),
                'fx': eff['fx'],
            })

    limits = spec.get('limits') or {}
    core_raw = spec.get('core')
    if isinstance(core_raw, list) and len(core_raw) == 2:
        core = (str(core_raw[0]), str(core_raw[1]))
    else:
        core = (trig_on, '+'.join(e['do'] for e in spec['effects']))

    text_obj = spec.get('text') or {}
    override = text_obj.get('override') if isinstance(text_obj, dict) else None
    text_str = check['auto_text'] if (text_obj.get('auto', True) or not override) else override

    compiled: dict[str, Any] = {
        'name': spec['name'],
        'text': text_str,
        'idea': spec.get('idea') or '',
        'keyword': spec.get('keyword') or 'impact',
        'on': trig_on,
        'fx': tuple(fx_tuples),
        'core': core,
        'cond': tuple(cond_tuples),
        'n': n_val,
        'thr': thr_val,
        'cd': float(limits.get('cooldown', 0.0) or 0.0),
        'limit': int(limits['uses']) if limits.get('uses') is not None else None,
        'cd_target': bool(limits.get('per_target', False)),
    }
    if include_fx_meta and fx_recipes:
        compiled['fx_recipes'] = tuple(fx_recipes)
        compiled['fx_by_effect'] = tuple(fx_by_effect)
    return compiled


FX_THUMB_CACHE_DIR = ROOT / '.build' / 'studio' / 'fx-thumbnails'
GAME_KIT_ROOT = Path('/data00/home/yaochenghao/luobata/game-kit')
GAME_KIT_THUMBS_DIR = GAME_KIT_ROOT / 'data' / 'poketactics-fx' / 'thumbnails'


def safe_fx_thumb_name(recipe_id: str) -> str:
    return re.sub(r'[^A-Za-z0-9_.-]+', '_', recipe_id) + '.png'


def load_fx_catalog() -> list[dict[str, Any]]:
    """Return metadata for all local assets/vfx recipes (core + skills) with fx-preview thumbnail URLs."""
    vfx_dir = ROOT / 'assets' / 'vfx'
    packs: dict[str, dict[str, Any]] = {}
    all_recipes: dict[str, dict[str, Any]] = {}
    for pack_name in ('core', 'skills'):
        fp = vfx_dir / f'{pack_name}.json'
        if not fp.is_file():
            continue
        data = json.loads(fp.read_text(encoding='utf-8'))
        packs[pack_name] = data
        for rid, rspec in (data.get('recipes') or {}).items():
            all_recipes[rid] = rspec

    def _root_base(rid: str) -> str:
        cur = rid
        seen = set()
        while cur in all_recipes and all_recipes[cur].get('extends') and cur not in seen:
            seen.add(cur)
            cur = all_recipes[cur]['extends']
        return cur

    rows: list[dict[str, Any]] = []
    for pack_name in ('core', 'skills'):
        data = packs.get(pack_name)
        if not data:
            continue
        for rid, rspec in sorted((data.get('recipes') or {}).items()):
            layers = list(rspec.get('layers') or []) + list(rspec.get('add') or [])
            shapes = []
            for lyr in layers:
                sh = lyr.get('shape')
                if sh and sh not in shapes:
                    shapes.append(sh)
            cat = 'category' if rid.startswith('cat.') else ('skill' if rid.startswith('skill.') else 'core')
            base_id = _root_base(rid)
            direct_thumb = GAME_KIT_THUMBS_DIR / safe_fx_thumb_name(rid)
            base_thumb = GAME_KIT_THUMBS_DIR / safe_fx_thumb_name(base_id)
            rows.append({
                'id': rid,
                'pack': pack_name,
                'category': cat,
                'extends': rspec.get('extends'),
                'base': base_id,
                'note': str(rspec.get('note') or ''),
                'layers': len(layers),
                'shapes': shapes[:4],
                'thumb_url': f'/api/studio/fx-thumbnail?recipe={rid}',
                'prebuilt': direct_thumb.is_file() or base_thumb.is_file(),
            })
    return rows


def resolve_fx_thumbnail(recipe_id: str, element_type: str = 'FIRE', *, render_on_miss: bool = True) -> Path | None:
    """Resolve or render a PixiJS v8 `fx-preview` PNG thumbnail strip for `recipe_id`."""
    if not isinstance(recipe_id, str) or not re.match(r'^[A-Za-z0-9_.:-]{1,64}$', recipe_id):
        return None
    el = re.sub(r'[^A-Z]', '', str(element_type or 'FIRE').upper()) or 'FIRE'
    fname = safe_fx_thumb_name(recipe_id)

    # 1. Pre-rendered game-kit fx-preview thumbnail strip (instant!)
    if el == 'FIRE':
        prebuilt = GAME_KIT_THUMBS_DIR / fname
        if prebuilt.is_file():
            return prebuilt

    # 2. Local server cache
    type_dir = FX_THUMB_CACHE_DIR / el
    cached = type_dir / fname
    if cached.is_file():
        return cached

    # 3. Generate on-demand via game-kit fx-thumbnails (PixiJS v8 fx-preview)
    if render_on_miss and (GAME_KIT_ROOT / 'tools' / 'fx-thumbnails.ts').is_file():
        import subprocess
        type_dir.mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.run(
                [
                    'npx', 'tsx', 'tools/fx-thumbnails.ts',
                    '--recipes', recipe_id,
                    '--type', el,
                    '--out', str(type_dir),
                ],
                cwd=str(GAME_KIT_ROOT),
                capture_output=True,
                text=True,
                timeout=20,
            )
            if proc.returncode == 0 and cached.is_file():
                return cached
        except (OSError, subprocess.SubprocessError):
            pass

    # 4. Graceful fallback to inherited base prebuilt thumbnail
    vfx_dir = ROOT / 'assets' / 'vfx'
    recipes_map: dict[str, dict[str, Any]] = {}
    for pname in ('core', 'skills'):
        fp = vfx_dir / f'{pname}.json'
        if fp.is_file():
            recipes_map.update(json.loads(fp.read_text(encoding='utf-8')).get('recipes') or {})
    cur = recipe_id
    seen = set()
    while cur in recipes_map and cur not in seen:
        seen.add(cur)
        cand = GAME_KIT_THUMBS_DIR / safe_fx_thumb_name(cur)
        if cand.is_file():
            return cand
        cur = recipes_map[cur].get('extends') or ''
    return None


def spec_route_final(spec: dict[str, Any]) -> int:
    """Resolve the numeric route final species ID from an effect-spec."""
    owner = spec.get('owner') or {}
    if isinstance(owner, dict) and owner.get('ref') is not None:
        try:
            return int(owner['ref'])
        except (TypeError, ValueError):
            pass
    sid = str(spec.get('id') or '')
    match = re.match(r'^sig:(\d+)', sid)
    if match:
        return int(match.group(1))
    raise ValueError(f'无法从机制 {sid!r} 解析所属角色路线编号（需要 owner.ref 或 sig:<id>）')


def agent_handoff_note(spec: dict[str, Any], vocab: dict[str, Any] | None = None) -> str:
    """Short export note telling an Agent how to write a finalized spec back to Python."""
    vocab = vocab or export_vocab()
    check = validate_spec(spec, vocab)
    if check['is_proposal']:
        blocks = ', '.join(
            f"{p.get('kind')}:{p.get('key')}({p.get('label')})"
            for p in (spec.get('proposals') or [])
            if isinstance(p, dict)
        )
        return (
            f"提案草稿（暂不可试玩）：包含尚未实现的积木 {blocks or '未登记'}。"
            f"需由 Agent 先在 sim/arena_v3.py 实现原语，再写入 sim/arena_signatures.py。"
        )
    try:
        final = spec_route_final(spec)
    except ValueError:
        final = 0
    col = check['collision']
    col_note = (
        f"注意：结构与 {'、'.join(m['owner'] + '·' + m['name'] for m in col['matches'])} 重复"
        if col['collides']
        else '结构未与现有 73 条专属机制撞车'
    )
    return f"可替换 sim/arena_signatures.py 中 _sig({final}, …)；{col_note}。"


def save_proposal(spec: dict[str, Any], directory: Path | None = None) -> dict[str, Any]:
    """Persist a proposal spec (containing blocks outside closed vocab) as JSON."""
    if not isinstance(spec, dict):
        raise ValueError('提案内容必须为 JSON 对象')
    out_dir = Path(directory) if directory is not None else PROPOSAL_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    record = copy.deepcopy(spec)
    record['status'] = 'proposal'
    vocab = export_vocab()
    check = validate_spec(record, vocab)
    if check['errors']:
        raise ValueError('提案格式有误：' + '；'.join(check['errors']))
    ts = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    safe_id = re.sub(r'[^A-Za-z0-9_-]+', '_', str(record.get('id') or 'proposal')).strip('_') or 'proposal'
    filename = f'{safe_id}_{ts}.proposal.json'
    path = out_dir / filename
    payload = {
        'saved_at': ts,
        'playable': False,
        'handoff': agent_handoff_note(record, vocab),
        'auto_text': check['auto_text'],
        'proposal_reasons': check['proposal_reasons'],
        'spec': record,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {'ok': True, 'filename': filename, 'path': str(path), **payload}


def list_proposals(directory: Path | None = None) -> list[dict[str, Any]]:
    out_dir = Path(directory) if directory is not None else PROPOSAL_DIR
    if not out_dir.is_dir():
        return []
    rows = []
    for path in sorted(out_dir.glob('*.proposal.json'), reverse=True):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            data['filename'] = path.name
            rows.append(data)
        except (OSError, ValueError):
            continue
    return rows


def studio_catalog() -> dict[str, Any]:
    """Full catalog payload for the Gameplay Studio page."""
    import arena_engines as eng
    import arena_keywords as kw
    import arena_signatures as sg
    from data import pokedex

    vocab = export_vocab()
    dex = pokedex()
    specs = export_all_signatures(vocab)
    entries = []
    for final in sorted(sg.SIGNATURES):
        sid = f'sig:{final}'
        spec = specs[sid]
        rec = dex.species_record(final)
        card = sg.build_card(final)
        eng_tags = eng.tags(final, rec.get('types', ()))
        entries.append({
            'id': sid,
            'final': final,
            'owner_name': rec.get('name_zh') or str(final),
            'cost': kw.route_cost(final),
            'types': list(rec.get('types', ())),
            'keyword': spec['keyword'],
            'keyword_name': kw.KEYWORDS[spec['keyword']]['name'],
            'axis': kw.KEYWORDS[spec['keyword']]['axis'],
            'axis_color': kw.AXES[kw.KEYWORDS[spec['keyword']]['axis']]['color'],
            'sprite': f'/demo/sprite/{final}.png',
            'partners': card['partners'][:4] if card else [],
            'engine_tags': eng_tags,
            'tokens': derive_tokens(spec, vocab),
            'spec': spec,
        })

    return {
        'ok': True,
        'count': len(entries),
        'entries': entries,
        'fx_recipes': load_fx_recipe_ids(),
    }


def _main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description='PokeTactics Gameplay Studio vocab & spec exporter')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p_vocab = sub.add_parser('export-vocab', help='Export effect-vocab.v1 JSON')
    p_vocab.add_argument('--out', help='Write to file path instead of stdout')
    p_specs = sub.add_parser('export-specs', help='Export all 73 exclusive mechanics as effect-spec.v1 JSON')
    p_specs.add_argument('--out', help='Write to file path instead of stdout')
    p_val = sub.add_parser('validate', help='Validate an effect-spec JSON file against closed vocab')
    p_val.add_argument('file', help='Path to effect-spec JSON file')
    args = ap.parse_args(argv)

    if args.cmd == 'export-vocab':
        text = json.dumps(export_vocab(), ensure_ascii=False, indent=2) + '\n'
        if args.out:
            Path(args.out).write_text(text, encoding='utf-8')
        else:
            print(text, end='')
        return 0
    if args.cmd == 'export-specs':
        text = json.dumps(export_all_signatures(), ensure_ascii=False, indent=2) + '\n'
        if args.out:
            Path(args.out).write_text(text, encoding='utf-8')
        else:
            print(text, end='')
        return 0
    if args.cmd == 'validate':
        doc = json.loads(Path(args.file).read_text(encoding='utf-8'))
        res = validate_spec(doc)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res['valid'] else 1
    return 1


if __name__ == '__main__':
    raise SystemExit(_main())
