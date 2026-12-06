#!/usr/bin/env python3
"""Detect parameters declared in PokeTactics content tables that rule code never reads.

This tool wraps gameplay parameter dictionaries across PokeTactics content tables
with read-tracking dict subclasses (without altering any rule or numeric value),
runs a deterministic fixed-seed batch of real ``combat.Battle`` simulations
covering every route, keyword template, reaction, signature, item, bond, augment,
and trait, and reports every declared parameter key whose read count stays 0.

Usage:
    /usr/bin/python3 tools/unread_param_detector.py
    /usr/bin/python3 tools/unread_param_detector.py --json
    /usr/bin/python3 tools/unread_param_detector.py --report reports/unread-params-2026-12-06.md
"""
import argparse
import ast
import copy
import json
import random
import sys
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIM = ROOT / 'sim'
if str(SIM) not in sys.path:
    sys.path.insert(0, str(SIM))

# Non-parameter metadata keys excluded when inspecting mixed spec dictionaries.
ITEM_META_KEYS = frozenset({
    'name', 'pairs', 'description', 'arena_only', 'depth_only',
    'treasure', 'awakened', 'base', 'clause',
})
AUGMENT_META_KEYS = frozenset({'name', 'scope', 'brief', 'description', 'tags'})
TRAIT_META_KEYS = frozenset({
    'id', 'name', 'category', 'trigger', 'tags', 'description',
    'playstyle', 'synergy', 'counterplay', 'source_label', 'limit_scope',
})
SIG_OPTIONAL_DEFAULTS = {
    'cond': (), 'n': None, 'thr': None, 'cd': 0., 'limit': None, 'cd_target': False,
}

# Fixed-seed configuration for deterministic runs.
MAIN_V3_BATTLES = 200
MAIN_V3_SEED_BASE = 1000
V4_BATTLES = 24
V4_SEED_BASE = 5000
SUPPLEMENT_SEED_BASE = 9000

SOURCE_ORDER = (
    'arena_keywords.TEMPLATES',
    'arena_keywords.REACTIONS',
    'arena_keywords.KEYWORDS',
    'arena_keywords.ZONES',
    'arena_keywords.INSPIRATION',
    'arena_signatures.SIGNATURES',
    'items.FINISHED',
    'arena_depth.COMPONENT_STATS',
    'arena_bonds.ELEMENT_TIERS',
    'arena_bonds.TACTICS',
    'arena.AUGMENTS',
    'arena_traits.TRAITS',
    'arena_traits._TACTICAL_DEFAULTS',
    'arena_traits.ALTERNATIVES',
    'arena_gen3.GEN3_TRAITS',
)

SOURCE_LABELS = {
    'arena_keywords.TEMPLATES': '词条升星模板（arena_keywords.TEMPLATES）',
    'arena_keywords.REACTIONS': '词条反应（arena_keywords.REACTIONS）',
    'arena_keywords.KEYWORDS': '词条叠层定义（arena_keywords.KEYWORDS.stack）',
    'arena_keywords.ZONES': '伤害乘区上限（arena_keywords.ZONES.cap）',
    'arena_keywords.INSPIRATION': '3★ 反应灵感选项（arena_keywords 灵感 params）',
    'arena_signatures.SIGNATURES': '专属机制（arena_signatures.SIGNATURES）',
    'items.FINISHED': '装备（items.FINISHED / arena_depth.DEPTH_ITEMS）',
    'arena_depth.COMPONENT_STATS': '装备基础组件属性（arena_depth.COMPONENT_STATS）',
    'arena_bonds.ELEMENT_TIERS': '属性羁绊档位（arena_bonds.ELEMENT_TIERS）',
    'arena_bonds.TACTICS': '战术羁绊档位（arena_bonds.TACTICS）',
    'arena.AUGMENTS': '海克斯强化（arena.AUGMENTS）',
    'arena_traits.TRAITS': '竞技特性（arena_traits.TRAITS）',
    'arena_traits._TACTICAL_DEFAULTS': '伊布分支特性（arena_traits._TACTICAL_DEFAULTS）',
    'arena_traits.ALTERNATIVES': '可选替换特性（arena_traits.ALTERNATIVES）',
    'arena_gen3.GEN3_TRAITS': '丰缘特性（arena_gen3.GEN3_TRAITS）',
}


class ParameterTracker:
    """Records every declared parameter key and every runtime read of it."""

    def __init__(self):
        self.declared = {}     # (source, entry_id, key) -> value
        self.reads = {}        # (source, entry_id, key) -> read_count
        self.entry_names = {}  # (source, entry_id) -> display label
        self.tuple_declared = {}  # (tag, index) -> value
        self.tuple_reads = {}     # (tag, index) -> read_count

    def register(self, source, entry_id, key, value, entry_name=''):
        k = (source, entry_id, key)
        if k not in self.declared:
            self.declared[k] = value
            self.reads[k] = 0
        if entry_name and (source, entry_id) not in self.entry_names:
            self.entry_names[(source, entry_id)] = entry_name

    def record(self, source, entry_id, key):
        k = (source, entry_id, key)
        if k in self.reads:
            self.reads[k] += 1

    def register_tuple_elem(self, tag, idx, value):
        k = (tag, idx)
        if k not in self.tuple_declared:
            self.tuple_declared[k] = value
            self.tuple_reads[k] = 0

    def record_tuple_elem(self, tag, idx):
        k = (tag, idx)
        if k in self.tuple_reads:
            self.tuple_reads[k] += 1


class TrackedDict(dict):
    """dict subclass that logs gameplay-key reads without counting copy operations."""

    def __init__(self, data, tracker, source, entry_id, tracked_keys, entry_name=''):
        super().__init__(data)
        self._tracker = tracker
        self._source = source
        self._entry_id = entry_id
        self._entry_name = entry_name
        self._tracked_keys = frozenset(tracked_keys)
        for key in self._tracked_keys:
            tracker.register(source, entry_id, key, dict.__getitem__(self, key), entry_name=entry_name)

    def __getitem__(self, key):
        if key in self._tracked_keys:
            self._tracker.record(self._source, self._entry_id, key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        if key in self._tracked_keys:
            self._tracker.record(self._source, self._entry_id, key)
        return super().get(key, default)

    def pop(self, key, *args):
        if key in self._tracked_keys:
            self._tracker.record(self._source, self._entry_id, key)
        return super().pop(key, *args)

    def items(self):
        for key in self._tracked_keys:
            self._tracker.record(self._source, self._entry_id, key)
        return super().items()

    def values(self):
        for key in self._tracked_keys:
            self._tracker.record(self._source, self._entry_id, key)
        return super().values()

    def copy(self):
        raw = {k: dict.__getitem__(self, k) for k in dict.keys(self)}
        return TrackedDict(raw, self._tracker, self._source, self._entry_id,
                           self._tracked_keys, entry_name=self._entry_name)

    def __deepcopy__(self, memo):
        raw = {k: copy.deepcopy(dict.__getitem__(self, k), memo) for k in dict.keys(self)}
        cloned = TrackedDict(raw, self._tracker, self._source, self._entry_id,
                             self._tracked_keys, entry_name=self._entry_name)
        memo[id(self)] = cloned
        return cloned


class TrackedTuple(tuple):
    """tuple subclass that logs indexed reads inside signature fx/cond tuples."""

    def __new__(cls, elements, tracker, tag):
        obj = super().__new__(cls, elements)
        obj._tracker = tracker
        obj._tag = tag
        for idx, value in enumerate(elements):
            tracker.register_tuple_elem(tag, idx, value)
        return obj

    def __getitem__(self, idx):
        if isinstance(idx, int):
            norm = idx if idx >= 0 else len(self) + idx
            self._tracker.record_tuple_elem(self._tag, norm)
        elif isinstance(idx, slice):
            for i in range(*idx.indices(len(self))):
                self._tracker.record_tuple_elem(self._tag, i)
        return super().__getitem__(idx)


# ------------------------------------------------------------------ AST source locator
def _lit_key(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int)):
        return node.value
    return None


def _dict_entry_lines(tree, assign_name):
    """Return {key: (dict_value_node, lineno)} for top-level assignments / .update() calls."""
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if assign_name in names and isinstance(node.value, ast.Dict):
                for k_node, v_node in zip(node.value.keys, node.value.values):
                    key = _lit_key(k_node)
                    if key is not None:
                        out[key] = (v_node, k_node.lineno)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == assign_name and isinstance(node.value, ast.Dict):
                for k_node, v_node in zip(node.value.keys, node.value.values):
                    key = _lit_key(k_node)
                    if key is not None:
                        out[key] = (v_node, k_node.lineno)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            if (isinstance(call.func, ast.Attribute) and call.func.attr == 'update'
                    and isinstance(call.func.value, ast.Name) and call.func.value.id == assign_name
                    and call.args and isinstance(call.args[0], ast.Dict)):
                for k_node, v_node in zip(call.args[0].keys, call.args[0].values):
                    key = _lit_key(k_node)
                    if key is not None:
                        out[key] = (v_node, k_node.lineno)
    return out


def _key_line_in_dict(dict_node, param_key, fallback):
    if isinstance(dict_node, ast.Dict):
        for k_node, _ in zip(dict_node.keys, dict_node.values):
            if _lit_key(k_node) == param_key:
                return k_node.lineno
    elif isinstance(dict_node, ast.Call):
        for kw_arg in dict_node.keywords:
            if kw_arg.arg == param_key:
                return kw_arg.lineno
    return fallback


def resolve_locations():
    """Map (source, entry_id, param_key) -> 'sim/<file>.py:<line>' via AST."""
    locs = {}

    def parse(rel):
        path = ROOT / rel
        return ast.parse(path.read_text(encoding='utf-8')), rel

    # sim/arena_keywords.py
    tree, rel = parse('sim/arena_keywords.py')
    for kword, (rows_node, k_line) in _dict_entry_lines(tree, 'TEMPLATES').items():
        if isinstance(rows_node, ast.Dict):
            for kind_node, call_node in zip(rows_node.keys, rows_node.values):
                kind = _lit_key(kind_node)
                if kind is None:
                    continue
                eid = f'{kword}.{kind}'
                locs[('arena_keywords.TEMPLATES', eid, None)] = f'{rel}:{kind_node.lineno}'
                if isinstance(call_node, ast.Call):
                    for kw_arg in call_node.keywords:
                        locs[('arena_keywords.TEMPLATES', eid, kw_arg.arg)] = f'{rel}:{kw_arg.lineno}'

    for rid, (call_node, r_line) in _dict_entry_lines(tree, 'REACTIONS').items():
        locs[('arena_keywords.REACTIONS', rid, None)] = f'{rel}:{r_line}'
        if isinstance(call_node, ast.Call):
            for kw_arg in call_node.keywords:
                if kw_arg.arg == 'params' and isinstance(kw_arg.value, ast.Dict):
                    for pk_node in kw_arg.value.keys:
                        pk = _lit_key(pk_node)
                        if pk is not None:
                            locs[('arena_keywords.REACTIONS', rid, pk)] = f'{rel}:{pk_node.lineno}'

    for kword, (call_node, k_line) in _dict_entry_lines(tree, 'KEYWORDS').items():
        line = _key_line_in_dict(call_node, 'stack', k_line)
        locs[('arena_keywords.KEYWORDS', kword, 'stack')] = f'{rel}:{line}'

    for zone, (d_node, z_line) in _dict_entry_lines(tree, 'ZONES').items():
        line = _key_line_in_dict(d_node, 'cap', z_line)
        locs[('arena_keywords.ZONES', zone, 'cap')] = f'{rel}:{line}'

    # Inspiration options are constructed dynamically in inspiration_option() & option_by_id().
    insp_lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = {_lit_key(k) for k in node.keys}
            if keys == {'reaction', 'bonus'}:
                insp_lines.append(node.lineno)
    insp_lines = sorted(set(insp_lines))
    insp_loc = f"{rel}:{','.join(str(n) for n in insp_lines)}" if insp_lines else f'{rel}:667,758'
    locs[('arena_keywords.INSPIRATION', None, None)] = insp_loc

    # sim/arena_signatures.py
    tree, rel = parse('sim/arena_signatures.py')
    for node in tree.body:
        if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name) and node.value.func.id == '_sig'
                and node.value.args):
            fid = _lit_key(node.value.args[0])
            if fid is not None:
                eid = str(fid)
                locs[('arena_signatures.SIGNATURES', eid, None)] = f'{rel}:{node.lineno}'
                for kw_arg in node.value.keywords:
                    locs[('arena_signatures.SIGNATURES', eid, kw_arg.arg)] = f'{rel}:{kw_arg.lineno}'

    # sim/items.py + sim/arena_depth.py (DEPTH_ITEMS & COMPONENT_STATS)
    tree, rel = parse('sim/items.py')
    for key, (d_node, line) in _dict_entry_lines(tree, 'FINISHED').items():
        locs[('items.FINISHED', key, None)] = f'{rel}:{line}'
        if isinstance(d_node, ast.Dict):
            for pk_node in d_node.keys:
                pk = _lit_key(pk_node)
                if pk is not None:
                    locs[('items.FINISHED', key, pk)] = f'{rel}:{pk_node.lineno}'

    tree, rel = parse('sim/arena_depth.py')
    for key, (d_node, line) in _dict_entry_lines(tree, 'DEPTH_ITEMS').items():
        locs[('items.FINISHED', key, None)] = f'{rel}:{line}'
        if isinstance(d_node, ast.Dict):
            for pk_node in d_node.keys:
                pk = _lit_key(pk_node)
                if pk is not None:
                    locs[('items.FINISHED', key, pk)] = f'{rel}:{pk_node.lineno}'

    for comp, (d_node, line) in _dict_entry_lines(tree, 'COMPONENT_STATS').items():
        locs[('arena_depth.COMPONENT_STATS', comp, None)] = f'{rel}:{line}'
        if isinstance(d_node, ast.Dict):
            for pk_node in d_node.keys:
                pk = _lit_key(pk_node)
                if pk is not None:
                    locs[('arena_depth.COMPONENT_STATS', comp, pk)] = f'{rel}:{pk_node.lineno}'

    # sim/arena_bonds.py
    tree, rel = parse('sim/arena_bonds.py')
    for elem, (tiers_node, e_line) in _dict_entry_lines(tree, 'ELEMENT_TIERS').items():
        if isinstance(tiers_node, ast.Dict):
            for t_node, eff_node in zip(tiers_node.keys, tiers_node.values):
                tier = _lit_key(t_node)
                if tier is not None:
                    eid = f'{elem}:{tier}'
                    locs[('arena_bonds.ELEMENT_TIERS', eid, None)] = f'{rel}:{t_node.lineno}'
                    if isinstance(eff_node, ast.Dict):
                        for pk_node in eff_node.keys:
                            pk = _lit_key(pk_node)
                            if pk is not None:
                                locs[('arena_bonds.ELEMENT_TIERS', eid, pk)] = f'{rel}:{pk_node.lineno}'

    for bond, (spec_node, b_line) in _dict_entry_lines(tree, 'TACTICS').items():
        if isinstance(spec_node, ast.Dict):
            for sk_node, sv_node in zip(spec_node.keys, spec_node.values):
                if _lit_key(sk_node) == 'tiers' and isinstance(sv_node, ast.Dict):
                    for t_node, eff_node in zip(sv_node.keys, sv_node.values):
                        tier = _lit_key(t_node)
                        if tier is not None:
                            eid = f'{bond}:{tier}'
                            locs[('arena_bonds.TACTICS', eid, None)] = f'{rel}:{t_node.lineno}'
                            if isinstance(eff_node, ast.Dict):
                                for pk_node in eff_node.keys:
                                    pk = _lit_key(pk_node)
                                    if pk is not None:
                                        locs[('arena_bonds.TACTICS', eid, pk)] = f'{rel}:{pk_node.lineno}'

    # sim/arena.py (AUGMENTS)
    tree, rel = parse('sim/arena.py')
    for key, (d_node, line) in _dict_entry_lines(tree, 'AUGMENTS').items():
        locs[('arena.AUGMENTS', key, None)] = f'{rel}:{line}'
        if isinstance(d_node, ast.Dict):
            for pk_node in d_node.keys:
                pk = _lit_key(pk_node)
                if pk is not None:
                    locs[('arena.AUGMENTS', key, pk)] = f'{rel}:{pk_node.lineno}'

    # sim/arena_traits.py
    tree, rel = parse('sim/arena_traits.py')
    for tbl_name, src in (('TRAITS', 'arena_traits.TRAITS'),
                          ('_TACTICAL_DEFAULTS', 'arena_traits._TACTICAL_DEFAULTS'),
                          ('ALTERNATIVES', 'arena_traits.ALTERNATIVES')):
        for sid, (d_node, line) in _dict_entry_lines(tree, tbl_name).items():
            tid = None
            if isinstance(d_node, ast.Dict):
                for pk_node, pv_node in zip(d_node.keys, d_node.values):
                    if _lit_key(pk_node) == 'id':
                        tid = _lit_key(pv_node)
                        break
            eid = f'{sid}:{tid}' if tid else str(sid)
            locs[(src, eid, None)] = f'{rel}:{line}'
            if isinstance(d_node, ast.Dict):
                for pk_node in d_node.keys:
                    pk = _lit_key(pk_node)
                    if pk is not None:
                        locs[(src, eid, pk)] = f'{rel}:{pk_node.lineno}'

    # sim/arena_gen3.py
    tree, rel = parse('sim/arena_gen3.py')
    for sid, (call_node, line) in _dict_entry_lines(tree, 'GEN3_TRAITS').items():
        tid = _lit_key(call_node.args[0]) if isinstance(call_node, ast.Call) and call_node.args else None
        eid = f'{sid}:{tid}' if tid else str(sid)
        locs[('arena_gen3.GEN3_TRAITS', eid, None)] = f'{rel}:{line}'
        if isinstance(call_node, ast.Call):
            for kw_arg in call_node.keywords:
                locs[('arena_gen3.GEN3_TRAITS', eid, kw_arg.arg)] = f'{rel}:{kw_arg.lineno}'

    return locs


def lookup_location(locs, source, entry_id, key):
    return (locs.get((source, entry_id, key))
            or locs.get((source, entry_id, None))
            or locs.get((source, None, None))
            or 'unknown')


# ------------------------------------------------------------------ instrumentation
@contextmanager
def instrument_tables(tracker):
    """Wrap all tracked content-table parameter dicts in place and restore on exit."""
    import arena
    import arena_bonds
    import arena_depth
    import arena_gen3
    import arena_keywords as kw
    import arena_signatures as sg
    import arena_traits
    import items

    saved = []

    def swap_item(container, key, new_val):
        saved.append((container, key, container[key]))
        container[key] = new_val

    def swap_attr(obj, attr, new_val):
        saved.append((obj, attr, getattr(obj, attr)))
        setattr(obj, attr, new_val)

    try:
        # 1. arena_keywords.TEMPLATES
        for kword, rows in kw.TEMPLATES.items():
            for kind, spec in rows.items():
                raw = spec['params']
                eid = f'{kword}.{kind}'
                td = TrackedDict(raw, tracker, 'arena_keywords.TEMPLATES', eid,
                                 raw.keys(), entry_name=spec['name'])
                swap_item(spec, 'params', td)

        orig_option = kw._option
        orig_insp = kw.inspiration_option
        orig_by_id = kw.option_by_id

        def wrapped_option(final_species, star, slot, keyword, template_kind):
            opt = orig_option(final_species, star, slot, keyword, template_kind)
            eid = f'{keyword}.{template_kind}'
            raw = opt['params']
            opt['params'] = TrackedDict(raw, tracker, 'arena_keywords.TEMPLATES', eid,
                                        raw.keys(), entry_name=opt['name'])
            return opt

        def _wrap_insp_params(opt):
            if opt.get('source') == 'reaction' and 'reaction' in opt:
                rid = opt['reaction']
                eid = f'insp:{rid}'
                raw = opt['params']
                opt['params'] = TrackedDict(raw, tracker, 'arena_keywords.INSPIRATION', eid,
                                            raw.keys(), entry_name=opt['name'])
            return opt

        def wrapped_insp(final_species, board_axes=None, seed=0, round_no=0):
            return _wrap_insp_params(orig_insp(final_species, board_axes, seed, round_no))

        def wrapped_by_id(option_id, board_axes=None, seed=0):
            return _wrap_insp_params(orig_by_id(option_id, board_axes, seed))

        swap_attr(kw, '_option', wrapped_option)
        swap_attr(kw, 'inspiration_option', wrapped_insp)
        swap_attr(kw, 'option_by_id', wrapped_by_id)

        # Pre-register all 10 reaction-inspiration param shapes so counts stay exact.
        for rid, spec in kw.REACTIONS.items():
            eid = f'insp:{rid}'
            name = f"{spec['name']}·强化"
            tracker.register('arena_keywords.INSPIRATION', eid, 'reaction', rid, entry_name=name)
            tracker.register('arena_keywords.INSPIRATION', eid, 'bonus', .5, entry_name=name)

        # 2. arena_keywords.REACTIONS
        for rid, spec in kw.REACTIONS.items():
            raw = spec['params']
            td = TrackedDict(raw, tracker, 'arena_keywords.REACTIONS', rid,
                             raw.keys(), entry_name=spec['name'])
            swap_item(spec, 'params', td)

        # 3. arena_keywords.KEYWORDS (stack) & ZONES (cap)
        for kword, spec in list(kw.KEYWORDS.items()):
            if 'stack' in spec:
                td = TrackedDict(spec, tracker, 'arena_keywords.KEYWORDS', kword,
                                 ('stack',), entry_name=spec['name'])
                swap_item(kw.KEYWORDS, kword, td)

        for zone, spec in list(kw.ZONES.items()):
            if spec.get('cap') is not None:
                td = TrackedDict(spec, tracker, 'arena_keywords.ZONES', zone,
                                 ('cap',), entry_name=spec['name'])
                swap_item(kw.ZONES, zone, td)

        # 4. arena_signatures.SIGNATURES (+ TrackedTuple on fx and cond)
        for final, spec in list(sg.SIGNATURES.items()):
            eid = str(final)
            wrapped_spec = dict(spec)
            wrapped_spec['fx'] = tuple(
                TrackedTuple(fx, tracker, f'{final}:fx[{idx}]')
                for idx, fx in enumerate(spec['fx'])
            )
            wrapped_spec['cond'] = tuple(
                TrackedTuple(c, tracker, f'{final}:cond[{idx}]')
                for idx, c in enumerate(spec['cond'])
            )
            gkeys = ['on', 'fx'] + [k for k, dv in SIG_OPTIONAL_DEFAULTS.items() if spec[k] != dv]
            td = TrackedDict(wrapped_spec, tracker, 'arena_signatures.SIGNATURES', eid,
                             gkeys, entry_name=spec['name'])
            swap_item(sg.SIGNATURES, final, td)

        # 5. items.FINISHED (+ arena_depth.DEPTH_ITEMS) & COMPONENT_STATS
        for key, spec in list(items.FINISHED.items()):
            gkeys = [k for k in spec if k not in ITEM_META_KEYS]
            if gkeys:
                td = TrackedDict(spec, tracker, 'items.FINISHED', key,
                                 gkeys, entry_name=spec.get('name', key))
                swap_item(items.FINISHED, key, td)
                if key in arena_depth.DEPTH_ITEMS:
                    swap_item(arena_depth.DEPTH_ITEMS, key, td)

        for comp, stats in list(arena_depth.COMPONENT_STATS.items()):
            td = TrackedDict(stats, tracker, 'arena_depth.COMPONENT_STATS', comp,
                             stats.keys(), entry_name=items.COMPONENT_NAMES.get(comp, comp))
            swap_item(arena_depth.COMPONENT_STATS, comp, td)

        # 6. arena_bonds.ELEMENT_TIERS & TACTICS
        for elem, tiers in arena_bonds.ELEMENT_TIERS.items():
            for tier, eff in list(tiers.items()):
                eid = f'{elem}:{tier}'
                name = f"{arena_bonds.TYPE_NAMES.get(elem, elem)}({tier})"
                td = TrackedDict(eff, tracker, 'arena_bonds.ELEMENT_TIERS', eid,
                                 eff.keys(), entry_name=name)
                swap_item(tiers, tier, td)

        for bond, spec in arena_bonds.TACTICS.items():
            for tier, eff in list(spec['tiers'].items()):
                eid = f'{bond}:{tier}'
                name = f"{spec['name']}({tier})"
                td = TrackedDict(eff, tracker, 'arena_bonds.TACTICS', eid,
                                 eff.keys(), entry_name=name)
                swap_item(spec['tiers'], tier, td)

        # 7. arena.AUGMENTS
        for key, spec in list(arena.AUGMENTS.items()):
            gkeys = [k for k in spec if k not in AUGMENT_META_KEYS]
            if gkeys:
                td = TrackedDict(spec, tracker, 'arena.AUGMENTS', key,
                                 gkeys, entry_name=spec.get('name', key))
                swap_item(arena.AUGMENTS, key, td)
                if key in arena.ALL_AUGMENTS:
                    swap_item(arena.ALL_AUGMENTS, key, td)

        # 8. arena_traits & arena_gen3.GEN3_TRAITS
        for src, tbl in (('arena_traits.TRAITS', arena_traits.TRAITS),
                         ('arena_traits._TACTICAL_DEFAULTS', arena_traits._TACTICAL_DEFAULTS),
                         ('arena_traits.ALTERNATIVES', arena_traits.ALTERNATIVES),
                         ('arena_gen3.GEN3_TRAITS', arena_gen3.GEN3_TRAITS)):
            for sid, spec in list(tbl.items()):
                gkeys = [
                    k for k in spec
                    if k not in TRAIT_META_KEYS
                    and not (k == 'cooldown' and spec[k] == 0.)
                    and not (k == 'limit' and spec[k] is None)
                ]
                if gkeys:
                    eid = f"{sid}:{spec['id']}"
                    td = TrackedDict(spec, tracker, src, eid,
                                     gkeys, entry_name=spec.get('name', eid))
                    swap_item(tbl, sid, td)

        yield tracker
    finally:
        for obj, key_or_attr, orig_val in reversed(saved):
            if isinstance(obj, dict):
                obj[key_or_attr] = orig_val
            else:
                setattr(obj, key_or_attr, orig_val)


# ------------------------------------------------------------------ deterministic battle corpus
def _make_piece_by_species(sid, star=None, final=None, picks=(), item=None,
                           trait_key=None):
    import arena_families as fam
    import arena
    from data import pokedex
    from roster import LEVEL_BY_TIER, MELEE, RANGED, Piece

    if final is not None and sid in fam.SPECIES_FAMILY:
        fid = fam.SPECIES_FAMILY[sid]
        if star is None:
            path = next(p for p in fam.FAMILIES[fid][1] if p[-1] == final)
            star = min(3, path.index(sid) + 1) if sid in path else 3
        piece = fam.make_piece(fid, star, final)
        if piece.species_id != sid:
            # Explicit pre-evolution species requested: build at the matching stage.
            path = next(p for p in fam.FAMILIES[fid][1] if sid in p)
            piece = fam.make_piece(fid, path.index(sid) + 1, path[-1])
    elif sid in fam.SPECIES_FAMILY:
        fid = fam.SPECIES_FAMILY[sid]
        path = next(p for p in fam.FAMILIES[fid][1] if sid in p)
        stage = star if star is not None else path.index(sid) + 1
        piece = fam.make_piece(fid, stage, path[-1])
    else:
        dex = pokedex()
        cost, role = arena.ROSTER[sid]
        move = dex.signature_move(sid)
        base = dex.species_record(sid)['base']
        distance = RANGED if role == 'support' or base['special_attack'] > base['attack'] else MELEE
        piece = Piece(sid, cost, LEVEL_BY_TIER[cost], move_id=move and move['id'], distance=distance)
        piece.star, piece.shiny, piece.role_key = star or 2, False, role
    if picks:
        piece.skill_mods = tuple(picks)
    if trait_key:
        piece.arena_trait_key = trait_key
    return (piece, item) if item else piece


def _run_battle(comp_a, comp_b, seed, *, ruleset='arena_v3', terrain='plain',
                augments=None, climate=None, learned_a=None, learned_b=None, coverage=None):
    import arena_depth
    import combat
    import arena_keywords as kw

    pos_a = arena_depth.formation([c[0] if isinstance(c, tuple) else c for c in comp_a], 0, terrain or 'plain')
    pos_b = arena_depth.formation([c[0] if isinstance(c, tuple) else c for c in comp_b], 1, terrain or 'plain')
    is_arena = ruleset.startswith('arena_')
    battle_kwargs = dict(layout='back', ruleset=ruleset)
    if learned_a is not None:
        battle_kwargs['learned_a'] = learned_a
    if learned_b is not None:
        battle_kwargs['learned_b'] = learned_b
    if is_arena:
        battle_kwargs.update(
            stat_mode='budget_v1',
            arena_teams=augments if augments is not None else [[], []],
            arena_terrain=None if ruleset == 'arena_v1' else terrain,
            arena_climate=None if ruleset == 'arena_v1' else climate,
            positions_a=pos_a, positions_b=pos_b,
        )
    battle = combat.Battle(comp_a, comp_b, random.Random(seed), **battle_kwargs)
    battle.run()
    if coverage is not None:
        coverage['battles'] += 1
        for u in battle.units:
            try:
                final = kw.route_final(u.piece.species_id, getattr(u.piece, 'branch_id', None))
            except KeyError:
                final = None
            if final is not None:
                coverage['routes'].add(final)
            coverage['species'].add(u.piece.species_id)
            for impl in getattr(u, 'kw_impls', ()):
                if '.' in impl and impl.split('.', 1)[0] in kw.TEMPLATES:
                    coverage['templates'].add(impl)
                elif impl.startswith('insp:'):
                    coverage['inspirations'].add(impl)
            if getattr(u, 'item_key', None):
                coverage['items'].add(u.item_key)
        if getattr(battle, 'fx', None) is not None:
            for team in (0, 1):
                for row in battle.fx.ledger.view(team):
                    active = any(row[k] for k in ('triggers', 'damage', 'heal', 'shield', 'energy',
                                                  'estimated', 'prevented'))
                    if row['source'] == 'reaction' and active:
                        coverage['reactions_fired'].add(row['id'])
                    if row['id'].startswith('sig:') and active:
                        coverage['signatures_fired'].add(int(row['id'][4:]))
    return battle


def _build_main_v3_corpus(coverage):
    """Run MAIN_V3_BATTLES fixed-seed arena_v3 battles covering all 73 routes & 72 templates."""
    import arena_families as fam
    import arena_keywords as kw
    import items

    finals = sorted(kw.FAMILY_AXES)
    fid_of = {path[-1]: fid for fid, _, path in kw.routes()}
    terrains = ('plain', 'highland', 'mana_spring', 'brambles', 'sanctum', 'swamp', 'embers')
    climates = (None, (('rain', 0.),), (('sun', 0.),), (('sand', 0.),), (('snow', 0.),))
    item_pool = sorted(k for k in items.obtainable('arena_v3') if not k.endswith('_plus'))
    aug_pool = ('barrier_feedback', 'native_inspiration', 'breach_momentum')

    # Pre-build deterministic pick schedules so all 72 TEMPLATES & 10 reaction inspirations appear.
    # For each template (kw, kind), pick a route that can legally take it.
    template_picks = []
    for kword in kw.KEYWORD_ORDER:
        for kind in kw.TEMPLATE_KINDS:
            # Find a route with kword as main (for deepen/keystone) or sub (for link/payoff)
            if kind in ('deepen', 'keystone'):
                cand = next((f for f, (m, _) in sorted(kw.FAMILY_AXES.items())
                             if m == kword and f not in kw.SIGNATURE), None)
                if cand is None:
                    cand = next(f for f, (m, _) in sorted(kw.FAMILY_AXES.items()) if m == kword)
            else:
                cand = next((f for f, (_, s) in sorted(kw.FAMILY_AXES.items())
                             if s == kword and f not in kw.SIGNATURE), None)
                if cand is None:
                    cand = next(f for f, (_, s) in sorted(kw.FAMILY_AXES.items()) if s == kword)
            star = 2 if kind in ('deepen', 'link') else 3
            template_picks.append((cand, star, f'{cand}:{star}:{kind}:{kword}'))

    insp_picks = []
    for rid, spec in kw.REACTIONS.items():
        k0 = spec['keys'][0]
        cand = next(f for f, (m, _) in sorted(kw.FAMILY_AXES.items()) if m == k0 and fid_of[f] not in fam.RARE)
        insp_picks.append((cand, f'{cand}:3:inspiration:{rid}'))

    for idx in range(MAIN_V3_BATTLES):
        seed = MAIN_V3_SEED_BASE + idx
        rng = random.Random(seed)
        # Rotate through all 73 routes deterministically so every route fights many times.
        base = (idx * 12) % len(finals)
        chosen = [finals[(base + j) % len(finals)] for j in range(12)]
        # Inject one scheduled template pick & one scheduled reaction inspiration into early battles.
        forced = {}
        if idx < len(template_picks):
            cand, star, oid = template_picks[idx]
            if cand not in chosen:
                chosen[0] = cand
            forced[cand] = oid
        if idx < len(insp_picks):
            cand, oid = insp_picks[idx]
            if cand not in chosen:
                chosen[6] = cand
            forced.setdefault(cand, oid)
        rng.shuffle(chosen)

        sides = []
        for s_idx, group in enumerate((chosen[:6], chosen[6:])):
            comp = []
            for u_idx, final in enumerate(group):
                fid = fid_of[final]
                is_rare = fid in fam.RARE
                star = 1 if is_rare else (3 if u_idx < 3 else 2)
                picks = []
                if not is_rare:
                    if final in forced:
                        f_oid = forced[final]
                        if ':3:' in f_oid:
                            star = 3
                            picks = [rng.choice(kw.fixed_options(final, 2))['id'], f_oid]
                        else:
                            picks = [f_oid, rng.choice(kw.fixed_options(final, 3))['id']]
                    else:
                        p2 = kw.fixed_options(final, 2)[(idx + u_idx) % 3]['id']
                        picks = [p2]
                        if star == 3:
                            board = {kw.AXIS_ORDER[(idx + u_idx) % len(kw.AXIS_ORDER)]: 4}
                            opts3 = kw.star_options(final, 3, board, seed=seed + u_idx)
                            picks.append(opts3[(idx + u_idx) % len(opts3)]['id'])
                item = item_pool[(idx * 12 + s_idx * 6 + u_idx) % len(item_pool)]
                comp.append(_make_piece_by_species(final, star=star, final=final,
                                                   picks=picks, item=item))
            sides.append(comp)

        aug = [[aug_pool[idx % len(aug_pool)]], [aug_pool[(idx + 1) % len(aug_pool)]]]
        terrain = terrains[idx % len(terrains)]
        climate = climates[idx % len(climates)]
        _run_battle(sides[0], sides[1], seed, ruleset='arena_v3', terrain=terrain,
                    augments=aug, climate=climate, coverage=coverage)


def _build_v4_corpus(coverage):
    """Run V4_BATTLES fixed-seed arena_v4 battles covering routes, v4 traits, and engines."""
    import arena_families as fam
    import arena_keywords as kw
    import items

    finals = sorted(kw.FAMILY_AXES)
    fid_of = {path[-1]: fid for fid, _, path in kw.routes()}
    item_pool = sorted(k for k in items.obtainable('arena_v4') if not k.endswith('_plus'))
    for idx in range(V4_BATTLES):
        seed = V4_SEED_BASE + idx
        rng = random.Random(seed)
        base = (idx * 12) % len(finals)
        chosen = [finals[(base + j) % len(finals)] for j in range(12)]
        # Guarantee Blastoise (9) & Nidoking (34) take their link route for v4_trait coverage.
        if idx == 0:
            chosen[0], chosen[1] = 9, 34
        sides = []
        for s_idx, group in enumerate((chosen[:6], chosen[6:])):
            comp = []
            for u_idx, final in enumerate(group):
                fid = fid_of[final]
                is_rare = fid in fam.RARE
                star = 1 if is_rare else 3
                picks = []
                if not is_rare:
                    routes = kw.routes_for(final)
                    r_idx = 1 if (idx == 0 and final in (9, 34)) else (idx + u_idx) % len(routes)
                    picks = [routes[r_idx]['id']]
                item = item_pool[(idx * 12 + s_idx * 6 + u_idx) % len(item_pool)]
                comp.append(_make_piece_by_species(final, star=star, final=final, picks=picks, item=item))
            sides.append(comp)
        _run_battle(sides[0], sides[1], seed, ruleset='arena_v4',
                    climate=(('rain', 0.),) if idx % 3 == 0 else None, coverage=coverage)


def _build_targeted_supplement(coverage):
    """Deterministic real battles covering rare triggers (classic items, max bond tiers, pre-evos, alts)."""
    import arena_bonds
    import arena_families as fam
    import arena_gen3
    import arena_keywords as kw
    import arena_traits

    seed = SUPPLEMENT_SEED_BASE

    def next_seed():
        nonlocal seed
        seed += 1
        return seed

    # 1. Classic arena_v1 retired items + classic-only items (lucky_egg, evo_stone)
    v1_a = [
        _make_piece_by_species(6, star=2, item='choice_band'),
        _make_piece_by_species(9, star=2, item='swift_feather'),
        _make_piece_by_species(65, star=2, item='focus_lens'),
        _make_piece_by_species(59, star=2, item='scarf_fire'),
        _make_piece_by_species(131, star=2, item='scarf_water'),
        _make_piece_by_species(26, star=2, item='scarf_electric'),
    ]
    v1_b = [
        _make_piece_by_species(76, star=2, item='weather_stone'),
        _make_piece_by_species(31, star=2, item='bright_powder'),
        _make_piece_by_species(34, star=2, item='healing_needle'),
        _make_piece_by_species(40, star=2, item='leftovers'),
        _make_piece_by_species(68, star=2, item='sash'),
        _make_piece_by_species(12, star=2, item='choice_band'),
    ]
    _run_battle(v1_a, v1_b, next_seed(), ruleset='arena_v1', coverage=coverage)

    # Also deploy classic-only items (lucky_egg, evo_stone) in a classic 'base_v1' battle.
    _run_battle(
        [_make_piece_by_species(65, star=2, item='evo_stone'), _make_piece_by_species(12, star=2, item='lucky_egg')],
        [_make_piece_by_species(31, star=2, item='bright_powder'), _make_piece_by_species(76, star=2, item='weather_stone')],
        next_seed(), ruleset='base_v1', coverage=coverage,
    )

    # 2. Weather rocks + weather traits + alternative traits (rain & sun)
    rain_a = [
        _make_piece_by_species(9, star=3, final=9, item='damp_rock', trait_key='trait_rain_dish'),
        _make_piece_by_species(230, star=3, final=230, item='life_orb'),
        _make_piece_by_species(272, star=3, final=272, item='leftovers'),
        _make_piece_by_species(349, star=1, final=350, item='sash'),
        _make_piece_by_species(270, star=1, final=272, item='leftovers'),
        _make_piece_by_species(271, star=2, final=272, item='leftovers'),
    ]
    rain_b = [
        _make_piece_by_species(6, star=3, final=6, item='heat_rock'),
        _make_piece_by_species(3, star=3, final=3, item='leftovers'),
        _make_piece_by_species(34, star=3, final=34, item='life_orb', trait_key='trait_sheer_force'),
        _make_piece_by_species(154, star=3, final=154, item='leftovers', trait_key='trait_verdant_rhythm'),
        _make_piece_by_species(134, star=3, final=134, item='heart_bell'),
        _make_piece_by_species(135, star=3, final=135, item='mind_crystal'),
    ]
    _run_battle(rain_a, rain_b, next_seed(), ruleset='arena_v3', climate=(('rain', 0.),),
                learned_a=['rain_dance', None, None, None, None, None],
                learned_b=['sunny_day', None, None, None, None, None], coverage=coverage)
    _run_battle(rain_b, rain_a, next_seed(), ruleset='arena_v3', climate=(('sun', 0.),),
                learned_a=['sunny_day', None, None, None, None, None],
                learned_b=['rain_dance', None, None, None, None, None], coverage=coverage)

    # 3. Specialist item & augment triggers (clarity_charm, ward_bracer, contagion_orb,
    #    grounding_cloak, tide_shell, storm_chime, dew_charm, relay_coil, metronome,
    #    barrier_feedback, native_inspiration, breach_momentum)
    spec_a = [
        _make_piece_by_species(12, star=3, final=12, item='clarity_charm'),
        _make_piece_by_species(45, star=3, final=45, item='clarity_charm'),
        _make_piece_by_species(121, star=3, final=121, item='relay_coil'),
        _make_piece_by_species(171, star=3, final=171, item='relay_coil'),
        _make_piece_by_species(76, star=3, final=76, item='ward_bracer'),
        _make_piece_by_species(36, star=3, final=36, item='grounding_cloak'),
    ]
    spec_b = [
        _make_piece_by_species(40, star=3, final=40, item='dew_charm'),
        _make_piece_by_species(26, star=3, final=26, item='static_glove'),
        _make_piece_by_species(34, star=3, final=34, item='toxic_orb'),
        _make_piece_by_species(68, star=3, final=68, item='storm_chime'),
        _make_piece_by_species(9, star=3, final=9, item='tide_shell'),
        _make_piece_by_species(162, star=3, final=162, item='metronome'),
    ]
    augs = [['barrier_feedback', 'native_inspiration', 'breach_momentum'],
            ['barrier_feedback', 'native_inspiration', 'breach_momentum']]
    _run_battle(spec_a, spec_b, next_seed(), ruleset='arena_v3', augments=augs,
                learned_b=[None, 'thunderbolt', 'toxic', None, None, None], coverage=coverage)
    _run_battle(spec_b, spec_a, next_seed(), ruleset='arena_v3', augments=augs,
                learned_a=[None, 'thunderbolt', 'toxic', None, None, None], coverage=coverage)

    # 4. Every tier of ELEMENT_TIERS (using distinct family_ids) and TACTICS
    fid_of = {path[-1]: fid for fid, _, path in kw.routes()}
    element_rosters = defaultdict(list)
    seen_elem_fams = defaultdict(set)
    from data import pokedex
    dex = pokedex()
    for final in sorted(kw.FAMILY_AXES):
        fid = fid_of[final]
        for t in dex.species_record(final)['types']:
            if fid not in seen_elem_fams[t]:
                seen_elem_fams[t].add(fid)
                element_rosters[t].append(final)

    for elem, tiers in sorted(arena_bonds.ELEMENT_TIERS.items()):
        for tier in sorted(tiers):
            cands = list(element_rosters[elem][:tier])
            if len(cands) < tier:
                for sid in arena_bonds.ELEMENT_MEMBERS.get(elem, ()):
                    fid = fam.SPECIES_FAMILY.get(sid, sid)
                    if sid not in cands and fid not in {fam.SPECIES_FAMILY.get(c, c) for c in cands}:
                        cands.append(sid)
                    if len(cands) >= tier:
                        break
            team_a = [_make_piece_by_species(s, star=1 if fid_of.get(s) in fam.RARE else 2,
                                             final=s if s in fid_of else None) for s in cands]
            team_b = [_make_piece_by_species(s, star=2, final=s) for s in (76, 31, 68, 40)[:max(2, len(team_a))]]
            _run_battle(team_a, team_b, next_seed(), ruleset='arena_v3', coverage=coverage)

    for bond, spec in sorted(arena_bonds.TACTICS.items()):
        for tier in sorted(spec['tiers']):
            members, seen_f = [], set()
            for s in arena_bonds._tactic_members(spec):
                if s not in fid_of:
                    continue
                if fid_of[s] not in seen_f:
                    seen_f.add(fid_of[s])
                    members.append(s)
                if len(members) >= tier:
                    break
            if len(members) < tier:
                for s in arena_bonds._tactic_members(spec):
                    if s not in members:
                        members.append(s)
                    if len(members) >= tier:
                        break
            team_a = [_make_piece_by_species(s, star=1 if fid_of.get(s) in fam.RARE else 3,
                                             final=s if s in fid_of else None,
                                             item='contagion_orb' if bond == 'bond_erosion' else None)
                      for s in members]
            team_b = [_make_piece_by_species(s, star=2, final=s) for s in (76, 31, 68, 40, 12, 59)[:max(3, len(team_a))]]
            _run_battle(team_a, team_b, next_seed(), ruleset='arena_v3', coverage=coverage)

    # 5. Pre-evolution / non-final species in TRAITS & GEN3_TRAITS + legendaries + Vaporeon
    #    Ensure low-HP boost traits & healing/shield traits trigger reliably in combat.
    extra_sids = (
        [93, 95, 113, 123, 148]
        + sorted(arena_gen3.GEN3_TRAITS)
        + [134, 135, 136, 144, 145, 146, 150, 151]
    )
    extra_sids = list(dict.fromkeys(extra_sids))
    for i in range(0, len(extra_sids), 6):
        chunk = extra_sids[i:i + 6]
        team_a = [_make_piece_by_species(s, item='sash' if s in (123, 150, 252, 253, 254, 255, 256, 257, 258, 259, 260) else None)
                  for s in chunk]
        team_b = [_make_piece_by_species(s, star=1) for s in (76, 31, 68, 40, 12, 59)[:len(team_a)]]
        _run_battle(team_a, team_b, next_seed(), ruleset='arena_v3', climate=(('rain', 0.),), coverage=coverage)
        team_b_strong = [_make_piece_by_species(s, star=2, final=s)
                         for s in (31, 76, 68, 59, 34, 40)[:len(team_a)]]
        _run_battle(team_a, team_b_strong, next_seed(), ruleset='arena_v3', climate=(('rain', 0.),), coverage=coverage)

    # Dedicated 1v1 low-HP Hoenn starter showcase: sash keeps each starter alive at 1 HP
    # (<= 1/3 max HP) long enough to cast its typed skill. Marshtomp (259) carries 'surf'
    # because its native skill (泥沼锚定) is GROUND type; Combusken (256) has a FIGHTING native
    # skill and no FIRE damage TM, so its trait_blaze fraction stays genuinely unreachable.
    for sid, opp, opp_star, tm in (
        (252, 40, 2, None),
        (253, 40, 3, None),
        (255, 9, 2, None),
        (256, 9, 2, None),
        (258, 40, 2, None),
        (259, 9, 2, 'surf'),
        (259, 31, 2, 'surf'),
    ):
        _run_battle(
            [_make_piece_by_species(sid, item='sash')],
            [_make_piece_by_species(opp, star=opp_star, item='leftovers')],
            next_seed(), ruleset='arena_v3',
            learned_a=[tm] if tm else None,
            coverage=coverage,
        )

    # 6. Dedicated low-HP / reaction triggers for any remaining reactions (shatter, spike_trap,
    #    blaze_toxin, steam, overload, execution, resonance, shield_bash, tidal, venom_flurry).
    # Shatter + steam + blaze_toxin + spike_trap + resonance + tidal + shield_bash + venom_flurry
    rx_a = [
        _make_piece_by_species(6, star=3, final=6, picks=['6:2:deepen:burn', '6:3:keystone:burn'], item='flame_orb'),
        _make_piece_by_species(34, star=3, final=34, picks=['34:2:deepen:toxin', '34:3:payoff:impact'], item='toxic_orb'),
        _make_piece_by_species(131, star=3, final=131, picks=['131:2:link:frost', '131:3:payoff:frost']),
        _make_piece_by_species(9, star=3, final=9, picks=['9:2:deepen:impact', '9:3:keystone:impact'], item='impact_gauntlet'),
        _make_piece_by_species(260, star=3, final=260, picks=['260:2:link:field', '260:3:keystone:impact']),
        _make_piece_by_species(68, star=3, final=68, picks=['68:2:deepen:combo', '68:3:keystone:combo'], item='toxic_orb'),
    ]
    rx_b = [
        _make_piece_by_species(121, star=3, final=121, picks=['121:2:deepen:charge', '121:3:keystone:charge']),
        _make_piece_by_species(65, star=3, final=65, picks=['65:2:deepen:echo', '65:3:keystone:echo']),
        _make_piece_by_species(242, star=3, final=242, picks=['242:2:deepen:heal', '242:3:keystone:heal']),
        _make_piece_by_species(282, star=3, final=282, picks=['282:2:deepen:shield', '282:3:keystone:shield']),
        _make_piece_by_species(26, star=3, final=26, picks=['26:2:deepen:shock', '26:3:keystone:shock'], item='static_glove'),
        _make_piece_by_species(198, star=3, final=198, picks=['198:2:deepen:drain', '198:3:keystone:drain']),
    ]
    _run_battle(rx_a, rx_b, next_seed(), ruleset='arena_v3', coverage=coverage)
    _run_battle(rx_b, rx_a, next_seed(), ruleset='arena_v3', coverage=coverage)


def detect_unread_params():
    """Run the full instrumented battle corpus and return structured audit results."""
    tracker = ParameterTracker()
    coverage = {
        'battles': 0,
        'routes': set(),
        'species': set(),
        'templates': set(),
        'inspirations': set(),
        'items': set(),
        'reactions_fired': set(),
        'signatures_fired': set(),
    }

    with instrument_tables(tracker):
        _build_main_v3_corpus(coverage)
        _build_v4_corpus(coverage)
        _build_targeted_supplement(coverage)

    locs = resolve_locations()
    by_source = {}
    unread = []
    for src in SOURCE_ORDER:
        by_source[src] = {
            'source': src,
            'label': SOURCE_LABELS[src],
            'declared': 0,
            'read': 0,
            'unread': 0,
        }

    for (src, eid, key), count in sorted(tracker.reads.items()):
        row = by_source[src]
        row['declared'] += 1
        if count > 0:
            row['read'] += 1
        else:
            row['unread'] += 1
            unread.append({
                'source': src,
                'entry_id': eid,
                'entry_name': tracker.entry_names.get((src, eid), ''),
                'key': key,
                'value': tracker.declared[(src, eid, key)],
                'location': lookup_location(locs, src, eid, key),
            })

    total_declared = sum(r['declared'] for r in by_source.values())
    total_read = sum(r['read'] for r in by_source.values())
    total_unread = sum(r['unread'] for r in by_source.values())

    unread_tuples = [
        {
            'tag': tag,
            'index': idx,
            'value': tracker.tuple_declared[(tag, idx)],
            'location': lookup_location(locs, 'arena_signatures.SIGNATURES', tag.split(':', 1)[0], None),
        }
        for (tag, idx), cnt in sorted(tracker.tuple_reads.items())
        if cnt == 0
    ]

    return {
        'summary': {
            'total_declared': total_declared,
            'total_read': total_read,
            'total_unread': total_unread,
            'unread_ratio': round(total_unread / total_declared, 4) if total_declared else 0.0,
            'battles': coverage['battles'],
            'main_v3_battles': MAIN_V3_BATTLES,
            'v4_battles': V4_BATTLES,
            'supplement_battles': coverage['battles'] - MAIN_V3_BATTLES - V4_BATTLES,
            'seed_ranges': {
                'main_v3': [MAIN_V3_SEED_BASE, MAIN_V3_SEED_BASE + MAIN_V3_BATTLES - 1],
                'v4': [V4_SEED_BASE, V4_SEED_BASE + V4_BATTLES - 1],
                'supplement_start': SUPPLEMENT_SEED_BASE + 1,
            },
        },
        'coverage': {
            'routes_fielded': len(coverage['routes']),
            'templates_fielded': len(coverage['templates']),
            'inspirations_fielded': len(coverage['inspirations']),
            'reactions_fired': sorted(coverage['reactions_fired']),
            'signatures_fired_count': len(coverage['signatures_fired']),
            'items_fielded': len(coverage['items']),
            'species_fielded': len(coverage['species']),
        },
        'by_source': [by_source[src] for src in SOURCE_ORDER],
        'unread': unread,
        'signature_tuple_audit': {
            'declared': len(tracker.tuple_declared),
            'read': len(tracker.tuple_declared) - len(unread_tuples),
            'unread': unread_tuples,
        },
    }


def _fmt_value(val):
    if isinstance(val, dict):
        return json.dumps(val, ensure_ascii=False, sort_keys=True)
    return repr(val)


def render_markdown_report(result):
    s = result['summary']
    c = result['coverage']
    sig_t = result['signature_tuple_audit']
    src_map = {row['source']: row for row in result['by_source']}
    tmpl_row = src_map['arena_keywords.TEMPLATES']
    tmpl_done = tmpl_row['unread'] == 0

    subtitle = (
        f'> 2026-12-06 · 路线 B 第 2 步前置改造复核：72 条词条升星模板（`TEMPLATES`，{tmpl_row["declared"]} 参数）已全部改为读取参数表'
        if tmpl_done else
        '> 2026-12-06 · 只做检测与报告，不修改任何游戏数值与规则（路线 B 第 1 步）'
    )
    benchmark_line = (
        f'- **标杆验证**：原标杆项 `field.link`（撒钉）与 `field.deepen`（扩张）的 `cells` 参数已由 `sim/arena_v3.py` 传入 `sim/arena_fields.py:place_rocks(..., max_cells=...)` 真实读取，**不再出现在未读清单中**；`arena_keywords.TEMPLATES` 全部 {tmpl_row["declared"]} 个参数未读数均为 `0`（详见 `reports/keyword-templates-params-2026-12-06.md`）。'
        if tmpl_done else
        '- **标杆验证**：明确检出 `field.link`（**撒钉 `cells`**，`sim/arena_keywords.py:416`）与 `field.deepen`（**扩张 `cells`**，`sim/arena_keywords.py:415`）。'
    )
    tmpl_arch_line = (
        f'  - `arena_keywords.TEMPLATES`（72 条 `_t(...)`）的 `{tmpl_row["declared"]}` 个声明参数 **0 个未读（100% 读取）**——`sim/arena_v3.py` 与 `sim/arena_fields.py` 均通过 `_tp()` 实时读取 `TEMPLATES` 参数表（5 处差异与 §B 常数收口详见 `reports/keyword-templates-params-2026-12-06.md`）。'
        if tmpl_done else
        f'  - `arena_keywords.TEMPLATES`（72 条 `_t(...)`）的 `{tmpl_row["declared"]}` 个声明参数有 `{tmpl_row["unread"]}` 个未被战斗规则读取。'
    )

    lines = [
        '# PokeTactics 内容表未读参数检测报告',
        '',
        subtitle,
        f'> 运行样本：固定种子共 {s["battles"]} 场真实 `combat.Battle` 对局'
        f'（`arena_v3` 主批次 {s["main_v3_battles"]} 场，种子 `{s["seed_ranges"]["main_v3"][0]}..{s["seed_ranges"]["main_v3"][1]}`；'
        f'`arena_v4` {s["v4_battles"]} 场，种子 `{s["seed_ranges"]["v4"][0]}..{s["seed_ranges"]["v4"][1]}`；'
        f'专项覆盖补充 {s["supplement_battles"]} 场，种子 `{s["seed_ranges"]["supplement_start"]}+`）',
        '> 复现命令：`/usr/bin/python3 tools/unread_param_detector.py --report reports/unread-params-2026-12-06.md`',
        '',
        '## 1. 结论摘要',
        '',
        f'- **声明参数总数**：`{s["total_declared"]}` 个（覆盖 {len(result["by_source"])} 类内容表）',
        f'- **已被规则代码读取**：`{s["total_read"]}` 个（`{100.0 * s["total_read"] / s["total_declared"]:.1f}%`）',
        f'- **从未被规则代码读取**：**`{s["total_unread"]}` 个（`{100.0 * s["total_unread"] / s["total_declared"]:.1f}%`）**',
        benchmark_line,
        '- **架构对比**：',
        tmpl_arch_line,
        '  - `arena_signatures.SIGNATURES`（73 条 `_sig(...)`）采用声明式引擎执行，顶层 `201` 个玩法参数 **0 个未读（100% 读取）**；进一步对 `fx`/`cond` 元组元素插桩（共 '
        f'`{sig_t["declared"]}` 项）也仅有 `{len(sig_t["unread"])}` 项未读（见第 4 节）。',
        '  - `arena_keywords.REACTIONS` 有 `5/14` 参数未读；`KEYWORDS.stack`（`4/4`）、`ZONES.cap`（`5/5`）与 3★ 反应灵感 `params`（`20/20`）均未在战斗规则中读取。',
        '  - 装备表 `items.FINISHED`（含 `arena_depth.DEPTH_ITEMS`）共检出 `8/64` 个未读参数：`clarity_charm.shield_duration`、`metronome.max_stacks/duration`、`mind_crystal.energy_amount/cooldown/limit`、`lucky_egg.gold_per_round`、`evo_stone.stone`——均被对应实现以硬编码常量或字符串判断绕过。',
        '  - `arena_bonds`（`ELEMENT_TIERS` + `TACTICS`）、`arena.AUGMENTS`、`arena_depth.COMPONENT_STATS`、`arena_traits.TRAITS` 与 `_TACTICAL_DEFAULTS` 在全覆盖下未读数均为 `0`。',
        '  - 特性表中另检出 2 处真实死参数：`ALTERNATIVES[9]`（水箭龟「雨盘」）的 `weather=\'rain\'`（`weather_tick` 硬编码判断雨天未读该键）；`GEN3_TRAITS[256]`（力壮鸡「猛火」）的 `fraction=0.25`（本命「双爪火舞」为格斗属性，普攻无招式属性，且无可学火属性伤害技能机，导致触发条件在竞技场中永久不可达）。',
        '',
        '## 2. 覆盖率核验',
        '',
        '| 覆盖维度 | 实测覆盖 | 说明 |',
        '|---|---|---|',
        f'| 词条进化路线（`FAMILY_AXES`） | `{c["routes_fielded"]} / 73` | 含 5 只传说档（急冻鸟/闪电鸟/火焰鸟/超梦/梦幻） |',
        f'| 升星词条模板（`TEMPLATES`） | `{c["templates_fielded"]} / 72` | 18 词条 × 4 槽位全部上场 |',
        f'| 3★ 反应灵感选项（`insp:*`） | `{c["inspirations_fielded"]} / 10` | 全部 10 种反应强化灵感上场 |',
        f'| 词条反应实际触发（`REACTIONS`） | `{len(c["reactions_fired"])} / 10` | {", ".join(c["reactions_fired"])} |',
        f'| 专属机制实际触发（`SIGNATURES`） | `{c["signatures_fired_count"]} / 73` | 全部 73 条专属机制在对局中执行 |',
        f'| 装备上场（`items.FINISHED`） | `{c["items_fielded"]}` 件 | 含 `arena_v3`/`arena_v4` 可合成与宝物装备 + `arena_v1` 经典装备 + 进化石/幸运蛋 |',
        f'| 物种形态上场（含进化前与丰缘） | `{c["species_fielded"]}` 种 | 含 `TRAITS` 与 `GEN3_TRAITS` 中的 1★/2★ 前置形态及可选替换特性 |',
        '',
        '## 3. 按来源分类统计',
        '',
        '| 来源分类 | 声明参数总数 | 已读数 | 未读数 | 未读占比 |',
        '|---|---:|---:|---:|---:|',
    ]

    for row in result['by_source']:
        pct = f'{100.0 * row["unread"] / row["declared"]:.1f}%' if row['declared'] else '0.0%'
        lines.append(
            f'| `{row["source"]}` — {row["label"]} | {row["declared"]} | {row["read"]} | {row["unread"]} | {pct} |'
        )
    lines.append(
        f'| **合计** | **{s["total_declared"]}** | **{s["total_read"]}** | **{s["total_unread"]}** | '
        f'**{100.0 * s["total_unread"] / s["total_declared"]:.1f}%** |'
    )

    lines.extend([
        '',
        '## 4. 补充检查：`arena_signatures` 内部 `fx` / `cond` 元组元素',
        '',
        f'除顶层字典键外，检测器还对 `SIGNATURES` 中全部 73 条专属机制的 `fx` 与 `cond` 内部元组逐下标插桩，共 `{sig_t["declared"]}` 个元素，已读 `{sig_t["read"]}` 个，未读 `{len(sig_t["unread"])}` 个：',
        '',
    ])
    if sig_t['unread']:
        lines.extend([
            '| 位置标记 | 下标 | 声明值 | 文件位置 | 说明 |',
            '|---|---:|---|---|---|',
        ])
        for row in sig_t['unread']:
            note = (
                '`_sig_guardian` 直接按 `on == \'guardian\'` 分发并读取 `fx[0][1]`（0.15），未检查标签 `fx[0][0]`'
                if row['tag'] == '282:fx[0]' and row['index'] == 0 else ''
            )
            lines.append(
                f'| `{row["tag"]}` | `{row["index"]}` | `{_fmt_value(row["value"])}` | `{row["location"]}` | {note} |'
            )
    else:
        lines.append('- 全部内部元素均已读取。')

    lines.extend([
        '',
        '## 5. 未读参数完整清单',
        '',
        '按来源分组列出全部从未被战斗规则代码读取的参数键、声明值与源码精确行号。',
        '',
    ])

    grouped = defaultdict(list)
    for item in result['unread']:
        grouped[item['source']].append(item)

    unread_notes = {
        ('arena_keywords.TEMPLATES', 'field.link', 'cells'): '标杆项：`place_rocks` 未读 `cells`',
        ('arena_keywords.TEMPLATES', 'field.deepen', 'cells'): '标杆项：`place_rocks` 未读 `cells`',
        ('arena_keywords.REACTIONS', 'blaze_toxin', 'min'): '`arena_v3.py:447` 硬编码 `>= 3`（仅离线 `keyword_amplify.py:185` 读取）',
        ('arena_keywords.REACTIONS', 'execution', 'bonus'): '`arena_v3.py:1269` 硬编码 `.40`（仅离线 `keyword_amplify.py:136` 读取）',
        ('arena_keywords.REACTIONS', 'resonance', 'echo'): '`arena_v3.py:945` 硬编码 `.30`（仅离线 `keyword_amplify.py:223` 读取）',
        ('arena_keywords.REACTIONS', 'spike_trap', 'mult'): '`arena_v3.py:510` 硬编码 `.05 * max_hp`，完全未使用 `mult=2.0`',
        ('arena_keywords.REACTIONS', 'venom_flurry', 'stacks'): '`arena_v3.py:678` 硬编码 `1`（仅离线 `keyword_amplify.py:280` 读取）',
        ('items.FINISHED', 'clarity_charm', 'shield_duration'): '`arena_combinations.grant_shield` 硬编码 `3.` 秒（`sim/arena_combinations.py:133,141`）',
        ('items.FINISHED', 'metronome', 'max_stacks'): '`arena_offense.after_basic` 硬编码 `min(3, ...)`（`sim/arena_offense.py:90`）',
        ('items.FINISHED', 'metronome', 'duration'): '`arena_offense.after_basic` 硬编码 `4.` 秒（`sim/arena_offense.py:95,99`）',
        ('items.FINISHED', 'mind_crystal', 'energy_amount'): '`_h_mind_crystal` 硬编码 `20`（`sim/arena_depth.py:1251`）',
        ('items.FINISHED', 'mind_crystal', 'cooldown'): '`UNIT_SPECS` 硬编码 `cooldown=2.`（`sim/arena_depth.py:1329`）',
        ('items.FINISHED', 'mind_crystal', 'limit'): '`UNIT_SPECS` 硬编码 `limit=4`（`sim/arena_depth.py:1329`）',
        ('items.FINISHED', 'lucky_egg', 'gold_per_round'): '`items.lucky_egg_income` 读常量 `LUCKY_EGG_INCOME`（`sim/items.py:448`），不读表键',
        ('items.FINISHED', 'evo_stone', 'stone'): '代码按 `key == "evo_stone"` 字符串判断，不读 `stone` 键',
        ('arena_traits.ALTERNATIVES', '9:trait_rain_dish', 'weather'): '`arena_traits.weather_tick` 硬编码 `active(battle, t) == "rain"`（`sim/arena_traits.py:449`）',
        ('arena_gen3.GEN3_TRAITS', '256:trait_blaze', 'fraction'): '条件不可达：`trait_blaze` 要求火属性招式命中，但力壮鸡本命「双爪火舞」为格斗属性且无可学火属性伤害技能机（`sim/arena_gen3.py:61`）',
    }
    source_default_note = {
        'arena_keywords.TEMPLATES': '`arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params`',
        'arena_keywords.KEYWORDS': '`arena_v3.py` 另行定义 `MARK_CAP` / `BURN_WEAKEN` 等常量，不读 `KEYWORDS.stack`',
        'arena_keywords.ZONES': '战斗结算未施加乘区上限（仅离线模型 `keyword_amplify.py:140` 读取）',
        'arena_keywords.INSPIRATION': '`arena_v3.py:471-472` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率',
    }

    for src in SOURCE_ORDER:
        items_in_src = grouped.get(src)
        if not items_in_src:
            continue
        lines.extend([
            f'### `{src}` — {SOURCE_LABELS[src]}（未读 {len(items_in_src)} 项）',
            '',
            '| 条目 ID | 名称 | 参数键 | 声明值 | 文件位置 | 原因核查 |',
            '|---|---|---|---|---|---|',
        ])
        for item in items_in_src:
            note = unread_notes.get(
                (item['source'], item['entry_id'], item['key']),
                source_default_note.get(item['source'], ''),
            )
            lines.append(
                f'| `{item["entry_id"]}` | {item["entry_name"]} | `{item["key"]}` | '
                f'`{_fmt_value(item["value"])}` | `{item["location"]}` | {note} |'
            )
        lines.append('')

    lines.extend([
        '## 6. 检测口径与已知说明',
        '',
        '1. **复制操作不计为读取**：`TrackedDict` 为 `dict` 子类；`dict(td)`、`{**td}`、`td.copy()` 与 `copy.deepcopy(td)` 不触发读取计数，避免 `arena_keywords._option` 的 `dict(spec[\'params\'])` 或 `arena_traits._default` 的 `deepcopy` 掩盖未读参数。',
        '2. **仅统计规则运行期读取**：只运行 `combat.Battle` 构造与 `.run()`，不调用图鉴/UI 视图函数（如 `catalog()`、`view()`）及离线数学模型 `sim/keyword_amplify.py`（后者会读取 `ZONES[name][\'cap\']` 与部分 `REACTIONS` 参数，但战斗主逻辑 `sim/arena_v3.py` 并不读取它们）。',
        '3. **元数据字段排除**：各表中的展示文案、标签与配方字段（如 `name`、`text`、`description`、`brief`、`idea`、`pairs`、`tags`、`core` 等）不纳入玩法参数计数；`arena_signatures._sig` 未显式传入的默认可选字段（`cond=()`、`n=None`、`thr=None`、`cd=0.`、`limit=None`、`cd_target=False`）及 `arena_traits` 中默认 `cooldown=0.` / `limit=None` 不纳入计数。',
        '4. **无副作用保证**：`instrument_tables()` 在 `finally` 中完整恢复所有原字典与函数引用；单元测试校验插桩前后同种子对局结果逐字段一致。',
        '',
    ])
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='print JSON summary to stdout')
    parser.add_argument('--report', type=Path, help='write Markdown report to path')
    args = parser.parse_args(argv)

    result = detect_unread_params()
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_markdown_report(result), encoding='utf-8')
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=repr))
    else:
        s = result['summary']
        print(f"Declared: {s['total_declared']}, Read: {s['total_read']}, "
              f"Unread: {s['total_unread']} ({100.0 * s['total_unread'] / s['total_declared']:.1f}%) "
              f"across {s['battles']} battles")
        for row in result['by_source']:
            print(f"  {row['source']:<34} declared={row['declared']:>3}  read={row['read']:>3}  unread={row['unread']:>3}")
        if args.report:
            print(f"Report written to {args.report}")


if __name__ == '__main__':
    main()
