#!/usr/bin/env python3
"""Web 可玩完整 Demo：1 玩家 + 7 bot 的整局宝可梦自走棋（会话引擎 + /demo 页面）。

架构（防漂移，与验收后台同源）：
- **只读复用 sim**：economy / shop / items / bots / combo / synergy / status /
  weather / rng / combat.Battle / roster / match 的常量与规则
  （PVE_WAVES、weather_for_round、Match._pair_up 无重复对手配对）。
  Battle 显式接收玩家格点，BattleAnimation 接收权威 battle 和 HUD 快照；
  子类只负责接入外部 battle 子流与逐帧输出。
- 会话 = 内存 dict（uuid 键）+ 全局锁；玩家席位（seat 0）+ 7 bot
  （人格混合 L1×3 + L2×3 + L3×1，LINEUP[7]，开局一次 pers 子流发牌）。
- 回合循环：准备阶段（玩家操作，不限时）→ end_prep 服务端结算 →
  玩家战斗用 BattleAnimation 渲染成帧（存 .build/demo/<sid>/r<n>/，
  羁绊/状态/天气/齐射全开）→ bot 对 bot 秒算只留结果行 → 掉血/淘汰/
  下一轮（天气按 weather_for_round）→ 终局排名页。
- 与 sim/match.py 的差异（适配层裁定，均为简化/单机可用性让路）：
  · 商店 4 格 / 备战 6 格：2026-09-14 平衡 pass 起 sim 常量已对齐
    （docs/10 设备裁定），bot 与玩家同规则（此前 bot 5 格/9 格的不对等
    已消除，见 reports/matchbalance-2026-09-14.md）；
  · 玩家战斗的解算与渲染同源（DemoBattleAnimation 内部那次 Battle 就是
    权威结果），帧 = 战报；bot 战斗与 match 完全同轨；
  · 幽灵战/野怪战与 match 一样使用当轮天气；
  · 渲染器 HUD 使用开战时快照，Web HUD 使用战后结算状态。

动作 API（GET /api/demo/action?cmd=...&sid=...）：new(seed) / state / buy(i) /
sell(loc) / refresh / levelup / move(from,to)（棋盘↔备战互移，含交换）/
craft(item) / equip(item,loc) / unequip(loc) / lock / end_prep / next / finish。
金币/人口/容量校验全部服务端，错误返回中文原因（ok=false，HTTP 恒 200）。

自动试玩（2026-09-15）：「▶ 自动试玩」按钮——客户端按决策优先级
（合成→装备→上场→买棋→升级→刷新→卖冗余→开战）驱动完整一局到终局
排名，战斗动画照常逐场播放（倍速随播放器档位）。近战前排/远程后排
的摆位与角标语义一致；后台标签自动暂停；全部走公开动作 API，
对局可事后复盘（与 E2E 同轨）。
"""

import copy
import fcntl
import io
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(ROOT), str(ROOT / "sim"), str(ROOT / "tools" / "mockups")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import economy  # noqa: E402
import items as items_mod  # noqa: E402
import techniques as techniques_mod  # noqa: E402
import tactics as tactics_mod  # noqa: E402
import abilities as abilities_mod  # noqa: E402
import arena as arena_mod  # noqa: E402
import arena_research  # noqa: E402
import arena_depth  # noqa: E402
import arena_session  # noqa: E402
import arena_families as families_mod
import arena_skills  # noqa: E402
import metagame as metagame_mod  # noqa: E402
import pacing
import rng as rng_mod  # noqa: E402
import shop as shop_mod  # noqa: E402
from data import pokedex  # noqa: E402
import synergy as syn_mod  # noqa: E402
import weather as weather_mod  # noqa: E402
from bots import LINEUP, Bot, assign_personalities  # noqa: E402
from combat import Battle  # noqa: E402
from match import (PVE_GOLD, PVE_WAVES, Match as _Match,  # noqa: E402
                   weather_for_round)
from shop import (build_templates, make_piece, sell_value,  # noqa: E402
                  try_combine)
from expedition import status as expedition_status, sync_profile  # noqa: E402

REPORT_EFFECT_KEYS = ('effect_version', 'combinations', 'enemy_combinations', 'fields', 'enemy_fields')

MAX_ROUNDS = 31          # 与 sim/match 相同的轮数上限（超限按 HP 排名收官）
BENCH_CAP = 6            # 我方备战行 6 格（docs/10 §1.1 C-sym）
SHOP_SLOTS_UI = 4        # 商店 4 格（docs/10 §1.2 裁定）
GRID_COLS = 6            # C-sym 6 列
FPS_DT = 0.05            # 战斗帧步长（20fps，与演出时间轴一致）
from presentation_modes import WEB_BATTLE_REVISION, make_renderer

# 我方战场 2 行的填充序（combat layout="back" 对 team0 自 combat 行 3 起密排）：
# 列表头 = 后排（grid 行 1）→ 列表尾 = 前排（grid 行 0，贴中线）
_GRID_ORDER = [(1, c) for c in range(GRID_COLS)] + [(0, c) for c in range(GRID_COLS)]

TYPE_ZH = {"NORMAL": "一般", "FIRE": "火", "WATER": "水", "GRASS": "草",
           "ELECTRIC": "电", "ICE": "冰", "FIGHTING": "格斗", "POISON": "毒",
           "GROUND": "地面", "FLYING": "飞行", "PSYCHIC": "超能", "BUG": "虫",
           "ROCK": "岩", "GHOST": "幽灵", "DRAGON": "龙", "STEEL": "钢",
           "DARK": "恶"}

WEATHER_NOTE = {None: "天气平静", "sun": "火/草系招式 +20%，水系 -20%",
                "rain": "水系招式 +20%，火系 -20%",
                "sand": "岩/地/钢系招式 +15%", "hail": "冰系招式 +25%"}

PVE_LABELS = ["大葱鸭群", "暴走肯泰罗", "肯泰罗+化石翼龙", "双化石翼龙",
              "化石翼龙军团", "化石翼龙大军"]

ITEM_KEY_ZH = {"heal": "每秒回血", "sash": "致命伤保留1HP", "atk": "攻/特攻",
               "speed": "攻速", "dodge": "闪避", "ult_dmg": "大招伤害",
               "type_dmg": "系别增伤", "dr": "减伤", "gold_per_round": "每轮金币",
               "stone": "通信进化"}

SESSIONS: dict = {}
_LOCK = threading.RLock()
MAX_SESSIONS = 8         # 每会话落帧 ~20MB，超限淘汰最旧会话并清目录


class DemoError(Exception):
    """玩家操作被拒（前端 toast 中文原因）。"""


# ---------------------------------------------------------------- 素材（懒加载）
_ASSETS = None


def _assets():
    """Front/Palettes/Font16 全局单例（读 PokeWalk 二进制，进程内复用）。"""
    global _ASSETS
    if _ASSETS is None:
        with _LOCK:
            if _ASSETS is None:
                from decoders import Font16, Front, Palettes
                _ASSETS = (Front(), Palettes(), Font16())
    return _ASSETS


_SPRITES: dict = {}


def sprite_png(species_id: int, shiny=False):
    """/demo/sprite/<id>.png：40/48/56px 源图直接出 PNG（Web 端 CSS 缩放）。"""
    key = (species_id, bool(shiny))
    if key in _SPRITES:
        return _SPRITES[key]
    from data import pokedex
    if not (1 <= species_id <= 65535) or not pokedex().has_species(species_id):
        return None
    front, pal, _ = _assets()
    buf = io.BytesIO()
    front.image(species_id, pal, shiny=bool(shiny)).save(buf, "PNG")
    _SPRITES[key] = buf.getvalue()
    return _SPRITES[key]


# ---------------------------------------------------------------- 渲染包装
DEFER_RENDER = False     # 验收服务器置 True：帧改后台流式渲染，end_prep 只解算
_RENDER_THREADS = []     # 后台渲染线程登记（防 GC；测试可 join 等落帧完成）
_RENDER_LOCK = threading.Lock()
_RENDER_PARAMS = {}        # (sid, round) -> 渲染中断后重建 render_job 的参数快照
_RENDER_RESTARTS = set()   # (sid, round) 已自动重启过一次；再崩判定 dead，防确定性崩溃死循环
_RENDER_ACTIVE = {}        # (sid, round) -> 正在运行/排队的渲染线程
_RENDER_LAZY = set()       # (sid, round) 浏览器脚本渲染：PNG 帧仅在首次被请求时才开渲
_RENDER_PARAMS_LIMIT = 8
_RENDER_HEARTBEAT_STALE_S = 30
_RENDER_CONCURRENCY = 2
_RENDER_SEMAPHORE = threading.BoundedSemaphore(_RENDER_CONCURRENCY)


@contextmanager
def _render_store_guard(*, blocking=True):
    """Serialize ownership claims and deletion across threads and local servers."""
    if not _RENDER_LOCK.acquire(blocking=blocking):
        yield False
        return
    try:
        lock_path = ROOT / '.build' / '.render-cache.lock'
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open('a') as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            except BlockingIOError:
                yield False
                return
            try:
                yield True
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
    finally:
        _RENDER_LOCK.release()


def _write_heartbeat(out_dir: Path, *, frames: int, total=None, queued=False) -> None:
    """Atomically publish render progress for status polling."""
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"pid": os.getpid(), "updated": time.time(),
                          "done": frames, "n": frames, "frames": frames,
                          "total": total, "queued": queued},
                         ensure_ascii=False)
    temporary = out_dir / "rendering.json.tmp"
    temporary.write_text(payload)
    os.replace(temporary, out_dir / "rendering.json")


def _write_render_error(out_dir: Path, error: str) -> None:
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "rendering.json").unlink(missing_ok=True)
        temporary = out_dir / "render_error.json.tmp"
        temporary.write_text(json.dumps(
            {"error": error, "at": time.time()}, ensure_ascii=False))
        os.replace(temporary, out_dir / "render_error.json")
    except OSError:
        pass


def _run_render_job(job, out_dir=None, key=None) -> None:
    """Run one frame job with queueing, bounded CPU use and failure accounting."""
    try:
        if key is None:
            job()
            return
        _write_heartbeat(out_dir, frames=0, total=None, queued=True)
        if not _RENDER_SEMAPHORE.acquire(timeout=_RENDER_HEARTBEAT_STALE_S):
            _write_render_error(out_dir, "render queue timeout")
            return
        try:
            job()
        finally:
            _RENDER_SEMAPHORE.release()
    except BaseException as exc:  # noqa: BLE001 —— worker 必须留下终态标记
        import traceback
        traceback.print_exc()
        if out_dir is not None:
            _write_render_error(out_dir, traceback.format_exc())
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
    finally:
        if key is not None:
            with _RENDER_LOCK:
                if _RENDER_ACTIVE.get(key) is threading.current_thread():
                    _RENDER_ACTIVE.pop(key, None)


def _battle_animation(comp_a, comp_b, rng, weather_name, positions_a=None,
                      hud_snapshot=None, **battle_options):
    """权威解算一场玩家战斗并包装为 BattleAnimation（不画帧）。

    Pillow 帧渲染与浏览器战斗脚本（battle_script.py）共用这一份解算。
    """
    from render_battle_gif import BattleAnimation

    class _Anim(BattleAnimation):
        """适配包装：layout=back + 外部 battle 子流；渲染器 R1 新接口
        （battle= 注入 + playback_clock 等回放态）由父类构造统一初始化。"""

        def __init__(self, a, b, battle_rng, front, pal, font):
            battle = Battle(a, b, battle_rng, layout="back",
                            weather_name=weather_name, positions_a=positions_a,
                            **battle_options)
            self.sim_result = battle.run()
            self.statistics = battle.statistics()
            self.research_battle = battle
            super().__init__(a, b, 0, front, pal, font,
                             weather_name=weather_name, battle=battle,
                             hud_snapshot=hud_snapshot)

    front, pal, font = _assets()
    return _Anim(comp_a, comp_b, rng, front, pal, font)


def _write_battle_script(anim, out_dir: Path, meta=None) -> None:
    """浏览器渲染脚本与帧目录同址（.build/demo/<sid>/r<轮>/script.json）。

    只是同一场解算的另一种导出；写入失败不影响战果与 PNG 帧。
    """
    if not getattr(anim, 'is_arena', False):
        return
    try:
        import battle_script
        script = battle_script.build_script(
            anim, source={'kind': 'session', 'round': (meta or {}).get('round')},
            log_formatter=_fmt_event, playback_meta=meta)
        battle_script.write_script(out_dir / battle_script.SCRIPT_FILE, script)
    except Exception:  # noqa: BLE001 —— 脚本缺失时播放端回退 PNG 帧
        import traceback
        traceback.print_exc()


def _prepare_battle_frames(comp_a, comp_b, rng, weather_name, out_dir: Path,
                           positions_a=None, hud_snapshot=None, **battle_options):
    """玩家战斗：DemoBattleAnimation（layout=back + 外部子流）权威解算。

    返回 (meta, render_job)：meta 立即可用（胜者/统计/事件流/队伍遥测）；
    render_job() 逐帧落盘并在最后写 meta.json（= 完整帧集的发布标记）。
    竞技战斗同时写出浏览器渲染脚本 script.json（同一次解算）。
    """
    anim = _battle_animation(comp_a, comp_b, rng, weather_name, positions_a,
                             hud_snapshot, **battle_options)
    renderer = make_renderer(anim, 'arena' if anim.is_arena else 'classic')
    res = anim.sim_result
    t_end = max(e[0] for e in anim.events)
    winner = res["winner"]
    duration = anim.presentation_duration
    # 队伍遥测与 frame_playback 同源同映射：只步进演示视图，不画帧。
    team_frames = []
    n, T = 0, 0.0
    while T <= duration + 1e-9:
        view = renderer.step_view(T)
        team_frames.append({
            'alive': [sum(u.die_t is None for u in view.units.values() if u.u.team == team)
                      for team in (0, 1)],
            'hp': [sum(u.hp for u in view.units.values() if u.u.team == team)
                   for team in (0, 1)],
        })
        n += 1
        T += FPS_DT
    meta = {"n": n, "dt": FPS_DT,
            "width": renderer.width,
            "height": renderer.height,
            "presentation": renderer.revision,
            "render_revision": renderer.revision,
            "team_frames": team_frames,
            "combatants": [{'idx': u.idx, 'team': u.team, 'sid': u.piece.species_id,
                            'name': u.piece.name, 'star': getattr(u.piece, 'star', 1),
                            'role': getattr(u.piece, 'role_key', 'attack'),
                            'range': u.piece.distance, 'max_hp': u.max_hp,
                            'item': getattr(u, 'item_key', None),
                            'item_name': (items_mod.FINISHED[u.item_key]['name']
                                          if getattr(u, 'item_key', None) in items_mod.FINISHED
                                          else None),
                            'technique': getattr(u, 'technique', None) or None,
                            'technique_name': (_move_zh(u.technique)
                                               if getattr(u, 'technique', None) else None)}
                           for u in anim.by_idx.values()],
            "battle_rows": anim.battle_rows, "winner": winner, "event_version": 3 if anim.is_arena else 2,
            "hud": hud_snapshot,
            "deployments": [list(e) for e in anim.events if e[1] == "deploy"],
            "survivors": res["survivors"], "duration": round(duration, 1),
            "statistics": anim.statistics,
            "simulation_duration": round(t_end, 1), "clock": "presentation-v1",
            "events": [{"t": round(renderer.playback_time(e[0]), 2), "text": _fmt_event(anim, e)}
                       for e in anim.presentation_events if e[1] != 'unit_state'
                       and not (anim.is_arena and e[1] == 'attack' and anim._terrain_attack(e))
                       and (e[1] != 'skill_effect' or anim.is_arena and e[5] in
                            ('guard', 'energy_drain', 'energy', 'cleanse', 'knockback', 'pull',
                             'shield', 'absorb', 'expire', 'taunt', 'thorns', 'thorn_hit'))]}
    if anim.is_arena:
        import arena_research
        teams = {unit.idx: unit.team for unit in anim.by_idx.values()}
        meta.update(_battle_effects(anim.events, teams))
        meta['research'] = arena_research.review(anim.research_battle, 0)
        meta['research_teams'] = [arena_research.review(anim.research_battle, team)
                                  for team in (0, 1)]
        meta['loadout_highlights'] = _loadout_highlights(anim, teams)
        if getattr(anim.research_battle, 'depth', False):
            meta['_depth_bonds'] = [arena_depth.contributed_rules(anim.research_battle, team)
                                    for team in (0, 1)]
            meta['ledger'] = _ledger_view(anim.research_battle)
            meta['terrain'] = arena_depth.terrain_view(anim.research_battle.arena_terrain)
        _write_battle_script(anim, out_dir, meta)

    def render_job() -> float:
        t0 = time.time()
        out_dir.mkdir(parents=True, exist_ok=True)
        # Keep ownership visible while replacing stale frames; another preview
        # process must not mistake this active directory for abandoned output.
        for old in out_dir.iterdir():
            if old.is_file() and old.name not in ('rendering.json', 'script.json'):
                old.unlink(missing_ok=True)
        heartbeat = out_dir / "rendering.json"

        def beat(done):
            # 心跳：状态端点据此展示进度并区分「还在渲染」与「渲染线程已死」。
            _write_heartbeat(out_dir, frames=done, total=n)

        beat(0)
        T = 0.0
        for i in range(n):
            frame = renderer.frame_playback(T)
            # 先写临时文件再原子替换，杜绝播放端读到半截 PNG。
            tmp = out_dir / f"{i}.png.tmp"
            frame.convert("RGB").save(tmp, "PNG", compress_level=1)
            os.replace(tmp, out_dir / f"{i}.png")
            if i % 16 == 15:
                beat(i + 1)
            T += FPS_DT
        render_s = round(time.time() - t0, 1)
        (out_dir / "meta.json").write_text(json.dumps(
            {**meta, "render_s": render_s}, ensure_ascii=False))
        heartbeat.unlink(missing_ok=True)
        return render_s
    return meta, render_job


def _render_alive(directory: Path) -> bool:
    """渲染线程存活判定：心跳文件新鲜且写入进程仍在。"""
    try:
        info = json.loads((directory / "rendering.json").read_text())
    except (OSError, ValueError):
        return False
    try:
        updated = float(info.get("updated", 0))
    except (TypeError, ValueError):
        return False
    if time.time() - updated > _RENDER_HEARTBEAT_STALE_S:
        return False
    pid = info.get("pid")
    if type(pid) is not int or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _start_render_job(job, out_dir: Path, key, name: str) -> None:
    """Register and launch one worker; the map closes the no-heartbeat startup race."""
    with _render_store_guard():
        active = _RENDER_ACTIVE.get(key)
        if active is not None and active.is_alive():
            return
        # Publish ownership before registration/start. Another local preview
        # process can otherwise prune the directory in the startup gap.
        _write_heartbeat(out_dir, frames=0,
                         total=_RENDER_PARAMS.get(key, {}).get('total'),
                         queued=True)
        worker = threading.Thread(target=_run_render_job,
                                  args=(job, out_dir, key), name=name, daemon=True)
        _RENDER_ACTIVE[key] = worker
        _RENDER_THREADS[:] = [t for t in _RENDER_THREADS if t.is_alive()]
        _RENDER_THREADS.append(worker)
        # Registration and start share the lock: a concurrent status probe can
        # never observe an unstarted-but-registered thread as rebuildable.
        worker.start()


def _render_error_text(directory: Path) -> str | None:
    try:
        row = json.loads((directory / "render_error.json").read_text())
    except (OSError, ValueError):
        return None
    value = row.get("error") or row.get("reason")
    return value if isinstance(value, str) and value else "render failed"


def render_job_status(sid: str, round_no: int) -> dict:
    """Machine-readable render state used by playback and missing-frame retries."""
    directory = ROOT / ".build" / "demo" / str(sid) / f"r{round_no}"
    status = ensure_render_job(sid, round_no)
    frames = total = updated_at = None
    queued = False
    try:
        heartbeat = json.loads((directory / "rendering.json").read_text())
        frames = heartbeat.get("frames", heartbeat.get("n"))
        total = heartbeat.get("total")
        updated_at = heartbeat.get("updated")
        queued = bool(heartbeat.get("queued"))
    except (OSError, ValueError, TypeError):
        pass
    if total is None:
        with _RENDER_LOCK:
            total = _RENDER_PARAMS.get((str(sid), int(round_no)), {}).get("total")
    try:
        if status == "ready":
            meta = json.loads((directory / "meta.json").read_text())
            total = int(meta["n"])
            frames = total
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"ok": True, "status": status, "frames": frames, "total": total,
            "updated_at": updated_at, "queued": queued,
            "error": _render_error_text(directory) if status == "dead" else None}


def ensure_render_job(sid, round_no) -> str:
    """帧端点兜底：'ready' 帧集已发布 / 'rendering' 渲染中 / 'dead' 无法恢复。

    首次显式崩溃与心跳丢失一样，只要仍持有渲染参数就重建一次；重建后再
    崩溃或停滞直接判 dead，不能无限重建，也不能永远宣称 rendering。
    """
    directory = ROOT / ".build" / "demo" / str(sid) / f"r{round_no}"
    if (directory / "meta.json").is_file():
        return "ready"
    key = (str(sid), int(round_no))
    if key in _RENDER_LAZY:
        # 浏览器渲染局默认不跑 Pillow；有人请求 PNG 帧（?renderer=png）时才
        # 首次开渲。这不是崩溃重建，不消耗唯一一次重启额度。
        with _render_store_guard():
            params = _RENDER_PARAMS.get(key)
            lazy_start = key in _RENDER_LAZY and params is not None
            _RENDER_LAZY.discard(key)
            if lazy_start:
                _write_heartbeat(directory, frames=0, total=params.get('total'), queued=True)
        if lazy_start:
            try:
                _, job = _prepare_battle_frames(
                    params["comp_a"], params["comp_b"],
                    rng_mod.derive(params["seed"], int(round_no), "battle", params["battle_i"]),
                    params["weather_name"], params["out_dir"],
                    positions_a=params["positions_a"], hud_snapshot=params["hud_snapshot"],
                    **params["battle_options"])
            except Exception:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                _write_render_error(directory, traceback.format_exc())
                return "dead"
            _start_render_job(job, params["out_dir"], key, f"battle-render-{sid}-r{round_no}")
            return "rendering"
    with _render_store_guard():
        params = _RENDER_PARAMS.get(key)
        already = key in _RENDER_RESTARTS
        active = _RENDER_ACTIVE.get(key)
        error = _render_error_text(directory)
        if error is None and _render_alive(directory):
            return "rendering"
        if active is not None and active.is_alive():
            if error is None:
                try:
                    heartbeat = json.loads((directory / "rendering.json").read_text())
                    updated = float(heartbeat.get("updated", 0))
                except (OSError, ValueError, TypeError):
                    # The ownership heartbeat is written before registration.
                    return "rendering"
                if bool(heartbeat.get("queued")) and time.time() - updated <= _RENDER_HEARTBEAT_STALE_S:
                    return "rendering"
                # A finished/restarted worker must not receive another rebuild.
                return "dead"
            # The worker is unwinding after writing its terminal marker. Let the
            # next status call retry rather than recording a second restart now.
            return "rendering"
        if error is not None:
            if params is None or already:
                return "dead"
            # First explicit crash consumes the sole retry and clears the marker
            # before a fresh ownership heartbeat is published.
            try:
                (directory / "render_error.json").unlink()
            except OSError:
                return "dead"
            _RENDER_RESTARTS.add(key)
        elif params is not None and not already:
            _RENDER_RESTARTS.add(key)
        if params is not None and not already:
            # Claim the rebuild before releasing the lock for simulation setup.
            # Concurrent status requests then see pending work, not a dead retry.
            _write_heartbeat(directory, frames=0, total=params.get('total'), queued=True)
    if params is None:
        return "dead"
    if already:
        return "dead"
    try:
        _, job = _prepare_battle_frames(
            params["comp_a"], params["comp_b"],
            rng_mod.derive(params["seed"], int(round_no), "battle", params["battle_i"]),
            params["weather_name"], params["out_dir"],
            positions_a=params["positions_a"], hud_snapshot=params["hud_snapshot"],
            **params["battle_options"])
    except Exception:  # noqa: BLE001 —— 重建失败同样落到战果兜底
        import traceback
        traceback.print_exc()
        _write_render_error(directory, traceback.format_exc())
        return "dead"
    _start_render_job(job, params["out_dir"], key,
                      f"battle-render-retry-{sid}-r{round_no}")
    return "rendering"

def _render_battle_frames(comp_a, comp_b, rng, weather_name, out_dir: Path,
                          positions_a=None, hud_snapshot=None, **battle_options):
    """同步渲染（测试/离线工具）：权威解算 + 全帧落盘一次完成。

    解算与渲染同源：内部那次 Battle 就是本场的权威结果（胜者/存活数），
    帧目录 .build/demo/<sid>/r<轮>/，返回 meta（帧数/事件流/结果）。
    """
    meta, job = _prepare_battle_frames(comp_a, comp_b, rng, weather_name, out_dir,
                                       positions_a=positions_a, hud_snapshot=hud_snapshot,
                                       **battle_options)
    meta["render_s"] = job()
    return meta



def _passive_item_estimate(key, unit, stats_row, alive_time):
    """纯被动乘区装的贡献估算卡（无事件可精确计数，标注「估算」）。

    乘区装与星级/海克斯乘法叠加，用携带者本场总伤反推乘区带来的增量；
    剩饭按存活时长折算理论回复。数据来自结算统计，不回放、不改模拟。
    """
    mults = {'choice_band': .35, 'scarf_fire': .30, 'scarf_water': .30,
             'scarf_electric': .30, 'life_orb': .20, 'focus_lens': .25,
             'swift_feather': .25}
    if key in mults:
        dealt = (stats_row or {}).get('damage_dealt', 0)
        if dealt <= 0:
            return None
        extra = round(dealt * (1 - 1 / (1 + mults[key])))
        return (f'估算多打 {extra} 伤害'
                + ('（含每动作 5% 反噬）' if key == 'life_orb' else ''))
    if key == 'leftovers':
        healed = round(max(0.0, alive_time) * 0.015 * unit.max_hp)
        return f'估算回复 {healed} 生命（存活 {alive_time:.0f} 秒）' if healed > 0 else None
    return None


def _loadout_highlights(anim, teams):
    """装备与技能机高光：只聚合已发生的事件，不改任何模拟数值。

    披带救命与技能机施放来自 sash / cast 事件；触发型成装复用
    combination_view.battle_summary 的口径；纯被动装备没有事件，
    补一张效果说明卡，让结算区能直接读到每件装备做了什么。
    """
    highlights = []
    sash_counts = {}
    technique_stats = {}
    for e in anim.events:
        if e[1] == 'sash':
            sash_counts[e[2]] = sash_counts.get(e[2], 0) + 1
        elif e[1] == 'cast':
            caster = anim.by_idx[e[2]]
            if e[4] != getattr(caster, 'technique', None):
                continue
            entry = technique_stats.setdefault(e[2], {'times': set(), 'damage': 0, 'move': e[4]})
            entry['times'].add(e[0])
            if e[6]:
                entry['damage'] += anim._display_damage(e, e[6])
    for idx in sorted(sash_counts):
        unit = anim.by_idx[idx]
        highlights.append({'kind': 'sash', 'team': unit.team, 'unit': unit.piece.name,
                           'name': '气势披带',
                           'text': f'致命伤保留 1 HP（{sash_counts[idx]} 次）'})
    for idx in sorted(technique_stats):
        unit = anim.by_idx[idx]
        entry = technique_stats[idx]
        parts = [f"{len(entry['times'])} 次施放"]
        if entry['damage']:
            parts.append(f"共 {entry['damage']} 伤害")
        highlights.append({'kind': 'technique', 'team': unit.team, 'unit': unit.piece.name,
                           'name': f"{_move_zh(entry['move'])}（技能机）",
                           'text': ' · '.join(parts)})
    from combination_view import battle_summary, NAMES
    stat_mode = 'budget_v1'
    dynamic_items = set()
    for row in battle_summary(anim.events, teams, team=0)['by_key']:
        if row['id'] not in items_mod.FINISHED:
            continue
        parts = [f"{row['triggers']} 次触发"] if row['triggers'] else []
        for field, label in (('damage', '额外伤害'), ('healing', '治疗'), ('energy', '回能'),
                             ('shield', '护盾'), ('absorbed', '护盾吸收'), ('mitigated', '减伤')):
            if row[field]:
                parts.append(f"{label} +{row[field]}")
        if row['cleanses']:
            parts.append(f"净化 {row['cleanses']} 次")
        if not parts:
            continue
        dynamic_items.add(row['id'])
        highlights.append({'kind': 'item', 'team': 0, 'unit': '', 'name': row['name'],
                           'text': ' · '.join(parts)})
    if sash_counts:
        dynamic_items.add('sash')
    stats_by_idx = {row['idx']: row for row in (anim.statistics or {}).get('units', [])}
    duration = max((e[0] for e in anim.events), default=0.0)
    death_at = {}
    for e in anim.events:
        if e[1] == 'unit_state' and e[3] == 0 and e[2] not in death_at:
            death_at[e[2]] = e[0]
    for unit in sorted(anim.by_idx.values(), key=lambda u: (u.team, u.idx)):
        key = getattr(unit, 'item_key', None)
        if not key or key in dynamic_items or key not in items_mod.FINISHED:
            continue
        alive_time = duration if unit.alive else death_at.get(unit.idx, 0.0)
        text = _passive_item_estimate(key, unit, stats_by_idx.get(unit.idx), alive_time)
        highlights.append({'kind': 'item', 'team': unit.team, 'unit': unit.piece.name,
                           'name': items_mod.FINISHED[key]['name'],
                           'text': text or _item_effect(key, stat_mode)})
    return highlights



_LEDGER_SOURCES = {'augment': '海克斯', 'bond': '羁绊断点', 'item': '装备', 'resonance': '装备共鸣',
                   'weather': '天气',
                   'skill_mod': '技能强化',
                   'terrain': '地形', 'edition': '规则', 'depth': '规则',
                   'keyword': '升星词条', 'mark': '词条层数', 'reaction': '反应', 'axis': '流派',
                   'engine': '构筑引擎'}
_ENGINE_LEDGER = {'wall_place': '立岩墙', 'wall_pinned': '贴墙增伤', 'engine_collision_wall': '撞墙', 'engine_collision_edge': '撞边界',
                  'engine_collision_unit': '撞击', 'rain_make': '下雨', 'sun_make': '放晴',
                  'rain_shock': '雨天感电 +1', 'sun_burn': '晴天灼烧 +1'}


def _ledger_name(source, key):
    if source == 'engine':
        return _ENGINE_LEDGER.get(key, key)
    if source in ('keyword', 'mark', 'reaction', 'axis'):
        import arena_v3
        return arena_v3.ledger_name(source, key)
    if source == 'augment':
        return arena_mod.ALL_AUGMENTS.get(key, {}).get('name', key)
    if source == 'bond':
        rule = next((r for r in arena_depth.BOND_RULES.values() if r[1] == key), None)
        return rule[2] if rule else key
    if source == 'skill_mod':
        return arena_depth.MODS.get(key, {}).get('name', key)
    if source == 'weather':
        import arena_climate
        return arena_climate.CLIMATES.get(key, {}).get('name', key)
    if source == 'terrain':
        return arena_depth.TERRAINS.get(key.replace('terrain_', ''), {}).get('name', key)
    if source == 'augment' and key not in arena_mod.ALL_AUGMENTS:
        return key
    if source == 'edition':
        return {'support_aura': '辅助庇护（邻格辅助减伤 6%）',
                'cover': '前排掩护（远程受远程伤害 -12%）'}.get(key, key)
    if source in ('item', 'resonance'):
        if key == 'component_damage':
            return '组件属性（木炭）'
        import arena_item_synergy
        return items_mod.FINISHED.get(key, {}).get('name') or arena_item_synergy.NAMES.get(key, key)
    return key


def _ledger_view(battle):
    """Per-team benefit ledger of every arena_v2 rule that acted in this battle."""
    rows = []
    for team in (0, 1):
        for row in battle.fx.ledger.view(team):
            if not any(row[k] for k in ('triggers', 'damage', 'heal', 'shield', 'energy',
                                        'prevented', 'estimated', 'idle', 'passive')):
                continue
            rows.append({**row, 'team': team, 'name': _ledger_name(row['source'], row['id']),
                         'source_name': _LEDGER_SOURCES.get(row['source'], row['source'])})
    return rows


def _battle_effects(events, teams):
    """Both perspectives from the same committed combat, including real zeroes."""
    from combination_view import battle_summary, field_summary, technique_summary
    return {'effect_version': 1,
            'combinations': battle_summary(events, teams, team=0),
            'enemy_combinations': battle_summary(events, teams, team=1),
            'fields': field_summary(events, teams, team=0),
            'enemy_fields': field_summary(events, teams, team=1),
            'techniques': technique_summary(events, teams, team=0),
            'enemy_techniques': technique_summary(events, teams, team=1)}

_MOVES_ZH = None


def _move_zh(name: str) -> str:
    """事件流 cast 存英文名（契约不变），显示层翻译（与验收台同法）。"""
    global _MOVES_ZH
    if _MOVES_ZH is None:
        from data import pokedex
        _MOVES_ZH = {m["name"]: (m.get("name_zh") or {'cross_chop': '十字劈'}.get(m['name'], m['name']))
                     for m in pokedex().moves.values()}
        # The frozen legacy catalog owns stable event names. Family adaptations
        # can reuse a hook id, so later species only add unseen translations.
        _MOVES_ZH.update({'arena_' + s['id']: s['name'] for s in arena_skills.catalog()})
        for skill in arena_skills.catalog(include_families=True):
            _MOVES_ZH.setdefault('arena_' + skill['id'], skill['name'])
        _MOVES_ZH.update({'roar': '吼叫', 'rapid_spin': '高速旋转'})
        _MOVES_ZH.update({t['id']: t['name'] for t in arena_mod.technique_catalog()})
    return _MOVES_ZH.get(name, name)


def _weather_back(anim, t):
    battle = getattr(anim, 'research_battle', None) or getattr(anim, 'battle', None)
    if battle is not None and getattr(battle, 'arena_climate', None):
        import arena_climate
        key = arena_climate.climate_at(battle, t + 1e-6)
        return '天气覆盖结束，恢复为' + arena_climate.CLIMATES[key or 'calm']['name']
    return '天气到期，恢复平静'


def _fmt_event(anim, e: tuple) -> str:
    t, kind = e[0], e[1]
    def hit_text(requested):
        actual = anim._display_damage(e, requested) if getattr(anim, 'is_arena', False) else requested
        if requested > 0 and actual == 0:
            return '护盾全额吸收'
        text = f'<b>-{actual}</b>'
        return text + (f'（护盾吸收 {requested - actual}）' if actual < requested else '')

    def name(i):
        unit = anim.by_idx[i]
        side = ('我方·' if unit.team == 0 else '敌方·') if getattr(anim, 'is_arena', False) else ''
        return side + unit.piece.name
    if kind == "deploy":
        return f"<b>{name(e[2])}</b> 落位 {e[3]}"
    if kind == "move":
        return f"{name(e[2])} 移动到 {e[3]}"
    if kind == "attack":
        return f"{name(e[2])} 普攻 {name(e[3])} {hit_text(e[4])}"
    if kind == "miss":
        return f"{name(e[2])} 攻击 {name(e[3])} 未命中（亮粉闪避）"
    if kind == "sash":
        return f"<b>{name(e[2])} 气势披带发动</b>（保留 1 HP）"
    if kind == "cast":
        tm_tag = '（技能机）' if e[4] == getattr(anim.by_idx[e[2]], 'technique', None) else ''
        if getattr(anim, 'is_arena', False) and e[4] == 'roar':
            return f"<b>{name(e[2])} 施放 {_move_zh(e[4])}{tm_tag}</b> → {name(e[3])}"
        if (getattr(anim, 'is_arena', False) and e[4].startswith('arena_') and e[6] == 0
                and (anim.by_idx[e[2]].team == anim.by_idx[e[3]].team
                     or any(raw[1] == 'field_effect' and raw[2] == e[2]
                            and raw[5] == 'place' and raw[6].get('cast_index') ==
                            anim.timeline.source_index_by_event.get(id(e))
                            for raw in anim.events))):
            return f"<b>{name(e[2])} 施放 {_move_zh(e[4])}{tm_tag}</b> → {name(e[3])}"
        eff = {0.5: "效果不佳", 2.0: "效果拔群", 4.0: "效果绝群"}.get(e[5], f"x{e[5]}")
        immune = getattr(anim, 'is_arena', False) and e[5] == 0
        tail = (" 属性免疫" if immune else " 未命中") if e[6] == 0 else \
            f" {hit_text(e[6])}{(' ' + eff) if e[5] != 1 else ''}"
        return f"<b>{name(e[2])} 的 {_move_zh(e[4])}{tm_tag}</b> → {name(e[3])}{tail}"
    if kind == "die":
        return f"<b>{name(e[2])} 倒下</b>"
    if kind == "combo":
        return f"<b>⚡ {e[4]}（{TYPE_ZH.get(e[3], e[3])}系齐射）</b>"
    if kind == "regen":
        return f"{name(e[2])} 回复 +{e[3]}"
    if kind == 'skill_effect':
        effect, info = e[5], e[6]
        if effect == 'guard':
            text = f"减伤 {info['reduction']:.0%}，持续 {info['duration']:g} 秒"
        elif effect == 'shield':
            text = f"护盾 {info['shield']}，持续 {info['duration']:g} 秒"
        elif effect == 'absorb':
            text = f"护盾吸收 {info['amount']}，剩余 {info['shield']}"
        elif effect == 'expire':
            text = '护盾到期'
        elif effect == 'taunt':
            text = f"嘲讽，持续 {info['duration']:g} 秒"
        elif effect == 'thorns':
            text = f"毒刺反击姿态，持续 {info['duration']:g} 秒"
        elif effect == 'thorn_hit':
            text = '毒刺反击'
        elif effect == 'energy_drain':
            text = f"能量 -{info['stolen']}" + (f"，施法者 +{info['gained']}" if info['gained'] else '')
        elif effect == 'energy':
            text = f"能量 +{info['amount']}"
        elif effect == 'cleanse':
            text = '净化异常状态'
        elif effect == 'knockback':
            text = '击退一格'
        elif effect == 'pull':
            text = '拉回友军一格'
        else:
            return ''
        move_name = info.get('move_name', 'arena_' + e[4])
        return f"<b>{name(e[2])} · {_move_zh(move_name)}</b> → {name(e[3])}（{text}）"
    if kind == 'arena_heal':
        return f"<b>{name(e[2])} · 团队回复</b> → {name(e[3])}（+{e[4]} 生命）"
    if kind == 'combo_effect':
        from combination_view import NAMES
        effect, info = e[5], e[6]
        amount = info.get('amount', 0)
        if effect == 'energy':
            text = f"能量 +{amount}"
        elif effect == 'shield':
            text = f"护盾 +{amount}，持续 {info.get('duration', 3):g} 秒"
        elif effect == 'heal':
            text = f"实际回复 +{amount} 生命"
        elif effect == 'cleanse':
            kind_name = {'sleep': '睡眠', 'para': '麻痹', 'freeze': '冰冻', 'poison': '中毒', 'burn': '灼伤'}.get(info.get('cleansed_status') or info.get('status_kind'), '异常')
            text = f"实际净化{kind_name}"
        elif effect == 'status':
            kind_name = {'para': '麻痹', 'poison': '中毒'}.get(info.get('status_kind'), '异常')
            text = f"实际施加{kind_name}" if info.get('applied') else f"{kind_name}未生效"
        elif effect in ('guard', 'absorb_damage'):
            text = f"本次实际避免生命损失 {amount}；不算治疗或护盾"
            if info.get('avoided_shield_absorption', 0):
                text += f"，另保留护盾 {info['avoided_shield_absorption']}"
        elif effect == 'wet':
            text = f"湿润 {info.get('duration', 4):g} 秒；另一位同队电/草主命中可消费，同一湿润只消费一次"
        elif effect == 'weather_request':
            label = {'rain': '雨天', 'sun': '晴天'}.get(info.get('new_weather'), '天气')
            text = f"申请{label} {info.get('duration', 12):g} 秒；随后一拍生效，双方共享"
        elif effect == 'weather':
            label = {'rain': '雨天', 'sun': '晴天', None: '平静'}.get(info.get('new_weather'), '平静')
            text = ('同一拍晴雨相抵，转为平静' if info.get('reason') == 'simultaneous_rain_sun' else
                    label + '已存在，不续时' if info.get('reason') == 'same_weather_no_refresh' else
                    f"{label}延长，还剩 {info.get('duration', 0):g} 秒" if info.get('reason') == 'same_weather_extended' else
                    f"全场变为{label}，持续 {info.get('duration', 0):g} 秒；双方共享")
        elif effect == 'damage' and (info.get('recoil') or info.get('damage_scope') == 'self_cost'):
            text = f"反噬自损 {amount} 生命，绕过护盾；不计入对抗输出或抗伤"
        elif effect == 'accuracy':
            text = ('雨中打雷跳过命中与亮粉闪避判定，地面免疫仍生效' if info.get('guaranteed') else
                    '打雷未命中' if info.get('technique') == 'thunder' and info.get('hit') is False else
                    '打雷命中判定通过' if info.get('technique') == 'thunder' else
                    '修正一次原本会被亮粉闪避的命中；只记录命中，不额外生成攻击')
        elif effect == 'weaken':
            text = f"物理攻击伤害降低 {info.get('fraction', 0):.0%}，持续 {info.get('duration', 0):g} 秒"
        elif effect == 'empowered_hit':
            text = f"强化贡献已计入本次命中：额外生命损失 {info.get('extra_damage', amount)}"
            if info.get('absorbed', 0):
                text += f"，额外护盾吸收 {info['absorbed']}"
        elif effect == 'absorb':
            text = f"护盾吸收 {amount} 伤害"
        elif effect == 'expire' and e[4] in ('element_wet', 'arena_weather', 'trait_chlorophyll', 'trait_swift_swim'):
            text = ('湿润结束' if e[4] == 'element_wet' else _weather_back(anim, e[0]) if e[4] == 'arena_weather' else '天气加速结束')
        elif effect == 'tempo' and e[4] in ('trait_chlorophyll', 'trait_swift_swim'):
            text = f"天气行动速度 +{info.get('fraction', .25):.0%}；对应天气结束后撤销"
        elif effect == 'expire':
            text = (('连击' if e[4] == 'bond_combo' else '节拍') + '清层：'
                    + ('普攻转火' if info.get('reason') == 'retarget' else '4秒无有效普攻')
                    if e[4] in ('metronome', 'bond_combo') else '3秒直接攻击鼓舞结束'
                    if e[4] in ('native_inspiration', 'bond_inspiration') else '特性效果结束' if e[4].startswith('trait_') else '护盾到期')
        elif effect == 'spread':
            kind_name = {'poison': '中毒', 'burn': '灼伤'}.get(info.get('status_kind'), '异常')
            text = (f"{name(info.get('origin_idx', e[2]))}累计3次真实跳伤后传播{kind_name}，"
                    f"持续 {info.get('duration', 0):g} 秒；传播异常不再传播")
        elif effect == 'tempo':
            label = '连击' if e[4] == 'bond_combo' else '节拍'
            text = (f"{label} {info.get('stacks', 0)} 层，攻速 +{info.get('fraction', 0):.0%}，"
                    f"{'有效生命普攻增层' if info.get('gained') else '满层普攻续期'}；普攻转火或4秒断档清层")
            if e[4] == 'metronome' and info.get('base_fraction', 0):
                text += (f"（连击羁绊 +{info['base_fraction']:.0%}，"
                         f"节拍器 +{info.get('item_fraction', 0):.0%}）")
        elif effect == 'offense_buff' and info.get('damage_scope') == 'physical':
            text = f"物理攻击伤害 +{info.get('fraction', 0):.0%}，主要异常解除后结束；不强化特攻、DOT或地形"
        elif effect == 'offense_buff':
            trigger = ('本命有效援护后，' if e[4] == 'bond_inspiration' else
                       f"本命实际回能 {info.get('native_energy_amount', 0)} 后，")
            text = (trigger +
                    f"直接攻击伤害 +{info.get('fraction', .25):.0%}，持续 {info.get('duration', 3):g} 秒；"
                    '不强化毒/灼伤或岩钉')
        elif effect == 'charge':
            bonus = info.get('fraction', 1.)
            boost = '伤害翻倍' if bonus == 1. else f'伤害 +{bonus:.0%}'
            text = f"反击蓄力 {info.get('duration', 4):g} 秒，下次有效普攻{boost}"
        elif effect == 'empowered_basic':
            extra = info.get('extra_damage', amount)
            text = f"强化贡献已计入本次普攻：额外生命损失 {extra}"
            if info.get('absorbed', 0):
                text += f"，额外护盾吸收 {info['absorbed']}"
        elif effect == 'vulnerability':
            text = (f"易伤：受到攻击伤害 +{info.get('fraction', .12):.0%}，"
                    f"持续 {info.get('duration', 4):g} 秒")
        else:
            return ''
        source_kind = '特性 · ' if e[4].startswith('trait_') else ''
        return f"<b>{name(e[2])} · {source_kind}{NAMES.get(e[4], '联动')}</b> → {name(e[3])}（{text}）"
    if kind == 'field_effect':
        key, effect, info = e[4], e[5], e[6]
        if key == 'rock_wall':
            if effect == 'place':
                return f"<b>{name(e[2])}</b> 在 {name(e[3])} 身后立起岩墙（持续 {info.get('duration', 8):g} 秒，双方都能利用）"
            reason = {'broken': '岩墙被撞碎', 'replaced': '旧岩墙被新岩墙替换'}.get(info.get('reason'), '岩墙到期')
            return f"<b>{name(e[2])}</b>（{reason}）"
        if key == 'rock_spikes':
            if effect == 'place':
                text = f"铺设岩钉 {len(info.get('cells', []))} 格，持续 6 秒"
            elif effect == 'enter':
                text = f"岩钉入格：生命 -{info.get('actual', 0)}"
                if info.get('absorbed'):
                    text += f"，护盾吸收 {info['absorbed']}"
            elif effect == 'avoid':
                reason = {'heavy_boots': '厚底靴免疫', 'cooldown': '入格冷却保护',
                          'field_limit': '本场区域次数已满', 'battle_limit': '本战入格次数已满'}
                text = '岩钉：' + reason.get(info.get('reason'), '未触发')
            elif effect == 'clear':
                text = f"清除敌方岩钉 {info.get('cleared_count', len(info.get('cells', [])))} 格"
            else:
                text = '岩钉到期'
        else:
            label = {'root': '定身', 'vulnerability': '易伤'}.get(key, key)
            text = label + ('解除' if effect == 'expire' else
                           f" {info.get('duration', 1.5 if key == 'root' else 4):g} 秒")
        return f"<b>{name(e[2])}</b> → {name(e[3])}（{text}）"
    if kind == "partner_effect":
        label = {"shell_guard": "并肩坚壳", "bloom": "共生花园",
                 "wing_rally": "振翼鼓舞", "relay": "接力电流",
                 "share_lunch": "分享便当", "cut": "居合斩",
                 "surf": "冲浪", "rest": "睡觉"}.get(e[5], "搭档特性")
        info = e[6]
        effect = (f"伤害 {info['damage']}" if "damage" in info else
                  f"回复 {info['amount']}" if "amount" in info else
                  f"能量 +{info['energy']}" if "energy" in info else
                  f"减伤 {info.get('reduction', 0):.0%}，持续 {info.get('duration', 0):g} 秒")
        return f"<b>{name(e[2])} · {label}</b> → {name(e[3])}（{effect}）"
    if kind == 'tactical_effect':
        effect, info = e[4], e[5]
        weather_label = lambda value: weather_mod.WEATHERS[value]['label'] if value else '平静天气'
        if effect == 'guard':
            return f"<b>{name(e[2])} · 护卫</b> 替 {name(e[3])} 承受本次突进主命中（本场次数已用完）"
        if effect == 'healing_block':
            return f"<b>{name(e[2])} · 封疗针</b>：{name(e[3])} 的治疗减少60%，持续8秒（本场已用）"
        if effect == 'healing_prevented':
            return f"{name(e[3])} 因封疗少恢复 {info['amount']} 生命，实际恢复 {info['healed']}"
        if effect == 'weather_request':
            if info.get('source_kind') == 'ability':
                return f"<b>{name(e[2])} · 入场特性</b> 申请 {weather_label(info['new_weather'])}（入场统一裁定）"
            return f"{name(e[2])} 申请 {weather_label(info['new_weather'])}（下一战斗步统一裁定）"
        if effect == 'weather_start':
            return f"<b>全场天气：{weather_label(info['old_weather'])} → {weather_label(info['new_weather'])}</b>（双方共享）"
        if effect == 'weather_conflict':
            return f"<b>晴雨同时发动，相互抵消</b>；恢复 {weather_label(info['base_weather'])}（双方次数消耗）"
        if effect == 'weather_end':
            return f"天气效果结束，恢复本轮基础天气：{weather_label(info['base_weather'])}"
        return '战术效果：' + effect
    if kind == "status":
        zh = {"burn": "灼伤", "poison": "中毒", "para": "麻痹", "paralysis": "麻痹",
              "freeze": "冰冻", "sleep": "睡眠", "flinch": "畏缩",
              "reflect": "反射壁", "lightscreen": "光墙",
              "swords": "剑舞"}.get(e[3], e[3])
        act = {"apply": "发作", "tick": "跳伤", "expire": "解除"}.get(e[4], e[4])
        tail = (f" {hit_text(e[5])}" if getattr(anim, 'is_arena', False) else f" -{e[5]}") \
            if len(e) > 5 and e[5] else ""
        return f"<b>{name(e[2])}</b> {zh}·{act}{tail}"
    if kind == "end":
        return f"— 战斗结束 {'（你胜）' if e[2] == 0 else '（对方胜）' if e[2] == 1 else '（平局）'}"
    if kind == "effect":
        payload = e[5] if len(e) > 5 and isinstance(e[5], dict) else {}
        label = payload.get('label', e[4])
        owner = name(e[2]) if e[2] in anim.by_idx else ('我方' if payload.get('team') == 0 else '敌方')
        value = payload.get('value') or 0
        unit_text = {'damage': '伤害', 'heal': '治疗', 'shield': '护盾', 'energy': '能量'}.get(
            payload.get('kind'), '')
        return (f"<b>{owner} · {label}</b>"
                + (f" → {name(e[3])}" if e[3] in anim.by_idx and e[3] != e[2] else '')
                + (f"（{unit_text} {value}）" if value and unit_text else ''))
    return f"— {kind}"


# ---------------------------------------------------------------- 玩家席位
class PlayerSeat:
    """人类席位：与 Bot 鸭子类型兼容（hp/gold/level/board/bench/shop/inventory），
    供 sim 的幸运蛋计数、掉落权重、copycat 侦察与配对复用。"""

    seat = 0

    def __init__(self, pool, templates) -> None:
        self.name = "你"
        self.gold = economy.START_GOLD
        self.hp = economy.START_HP
        self.level, self.xp = 1, 0
        self.streak = 0
        self.grid = {}                      # (row, col) -> OwnedPiece
        self.grid_rows = 2
        self.bench = []
        self.shop = shop_mod.Shop(pool, templates)
        self.pool = pool
        self.templates = templates
        self.inventory = items_mod.Inventory()
        self.stone_used = False
        self.item_drops = 0
        self.alive = True
        self.rank = None
        self.last_damage = 0
        self.combines = 0
        self.refresh_j = 0                  # 当轮手动刷新序（shop 子流 j≥1）
        self.shop_locked = False

    @property
    def board(self) -> list:
        """上场列表（次序即 Battle 阵型：头=后排）。"""
        return [self.grid[(r, c)] for r in reversed(range(self.grid_rows))
                for c in range(GRID_COLS) if (r, c) in self.grid]

    def all_pieces(self) -> list:
        return self.board + self.bench

    def count_species(self, species_id: int) -> int:
        return sum(1 for o in self.all_pieces()
                   if o.piece.species_id == species_id)

    def pop(self) -> int:
        if getattr(self.inventory, 'ruleset', None) == arena_session.RULESET:
            return arena_session.population(self)
        return economy.pop_of(self.level)

    def battle_comp(self) -> list:
        if getattr(self.inventory, 'ruleset', None) in arena_mod.RULESETS:
            return arena_mod.battle_comp(self.board)
        return [o.piece if o.item is None else (o.piece, o.item)
                for o in self.board]

    def battle_positions(self) -> list:
        """与 battle_comp 同序；UI (row, col) → 战斗 (col, row)。"""
        return [(c, r + self.grid_rows) for r in reversed(range(self.grid_rows))
                for c in range(GRID_COLS) if (r, c) in self.grid]

    def counter_vs(self, opp_board) -> None:  # 人类无自动对位（占位，配对代码统一调用）
        return None


# ---------------------------------------------------------------- 会话
class Session:
    def __init__(self, seed: int, ruleset=tactics_mod.BASE_RULESET, arena_pool='species_v1') -> None:
        self.ruleset = tactics_mod.validate_ruleset(ruleset)
        self.is_arena = tactics_mod.is_arena(self.ruleset)
        self.is_depth = tactics_mod.is_depth(self.ruleset)
        self.arena_draft = None
        if arena_pool not in (*families_mod.VERSIONS, families_mod.LEGACY_VERSION):
            raise ValueError('未知竞技卡池版本')
        self.arena_pool = arena_pool if self.is_arena else families_mod.LEGACY_VERSION
        self.is_family = self.is_arena and self.arena_pool in families_mod.VERSIONS
        self.bench_capacity = 8 if self.is_arena else BENCH_CAP
        self.shop_slots = 5 if self.is_arena else SHOP_SLOTS_UI
        self.sid = uuid.uuid4().hex[:12]
        self.seed = seed
        self.templates = (families_mod.build_templates(self.arena_pool) if self.is_family else
                          arena_mod.build_templates() if self.is_arena else build_templates())
        self.pool = shop_mod.SharedPool(self.templates)
        if self.is_arena:
            self.pool.arena = True
            self.pool.remaining = families_mod.pool_caps(self.arena_pool) if self.is_family else arena_mod.pool_caps()
            self.pool.family_version = self.arena_pool if self.is_family else None
        self.player = PlayerSeat(self.pool, self.templates)
        self.grid_rows = 3 if self.is_arena else 2
        self.player.grid_rows = self.grid_rows
        pers = assign_personalities(7, rng_mod.derive(self.seed, 0, "pers"))
        self.bots = [Bot(i + 1, LINEUP[7][i], pers[i], self.pool, self.templates)
                     for i in range(7)]
        self.round_no = 0
        self.phase = "prep"
        self.log: list = []
        self.last_battle = None
        self.battle_history = []
        self.scouting_history = ({'version': 1, 'from_round': 1, 'seats': [[] for _ in range(8)]}
                                 if self.is_arena else None)
        self.pairs = None
        self.ghost_seat = None
        self.ghost_src = None
        self.opp_view = None
        self.opponent_comp = None
        self.opponent_learned = None
        self.opponent_tactics = None
        self.opponent_formation = None
        self.tactical = [{'guard': None, 'weather': None} for _ in range(8)]
        self.rewards = []
        self.next_unit_id = 1
        self.player_frames_total = 0
        self.player_battles = 0
        self.final_team = None
        self.eliminated_round = None
        # 败因溯源（docs/11 §5.4，仅竞技）：seat -> {对手席位: {'name','damage'}}；
        # PvE 用席位键 -1；last_defeat 记每个席位最近一次掉血的来源与当轮主羁绊。
        self.damage_taken_by = {}
        self.last_defeat = {}
        self.run_id = uuid.uuid4().hex
        self.expedition = None
        self.discoveries = {"seen": [], "fielded": [], "won": []}
        self.arena_augments_pending = []
        self.arena_loot = []
        self.arena_loot_start = 1
        self.arena_component_choices = []
        self.arena_component_choice_start = 1
        # Arena out-of-match growth: unlocks snapshot at run start (profile reads
        # never leak mid-run), cumulative per-run counters for challenge sync,
        # and challenge ids first completed during this run for the result page.
        self.arena_unlocks = {'augments': [], 'traits': []}
        self.arena_run = {'kills': 0, 'bonds': [], 'combos': 0, 'streak': 0}
        self.arena_research = arena_research.initial_state()
        self.arena_new_challenges = []
        for seat in self.seats:
            seat.inventory.ruleset = self.ruleset
            seat.inventory.techniques = dict.fromkeys(techniques_mod.ids_for(self.ruleset), 0)
            if self.is_arena:
                seat.shop.slots = [None] * self.shop_slots
                seat.shop.slot_count = self.shop_slots
                seat.bench_capacity = self.bench_capacity
                arena_mod.init_seat(seat)

    def battle_options(self, a=None, b=None):
        learned = {key: [o.technique for o in seat.board]
                   for key, seat in (("learned_a", a), ("learned_b", b)) if seat is not None}
        learned = {k: v for k, v in learned.items() if any(v)}
        if self.is_arena:
            return {**learned, **arena_mod.battle_options(self, a, b)}
        if tactics_mod.enabled(self.ruleset):
            learned.update(ruleset=self.ruleset,
                           tactics_a=self.battle_tactics(a), tactics_b=self.battle_tactics(b))
        if self.expedition is None:
            return learned
        # Every fight in this run, including bot/ghost/PVE, uses the same budget.
        return {**learned, "stat_mode": "budget_v1", "team_options": [
            {k: self.expedition[k] for k in ("partner", "technique")}
            if seat is self.player else None for seat in (a, b)]}

    def ensure_unit_ids(self):
        for seat in self.seats:
            for owned in seat.all_pieces():
                if owned.uid is None:
                    owned.uid = f"u{self.next_unit_id:08d}"
                    self.next_unit_id += 1

    def locate_uid(self, uid):
        self.ensure_unit_ids()
        for pos, owned in self.player.grid.items():
            if owned.uid == uid:
                return owned, f"g{pos[0]},{pos[1]}"
        for i, owned in enumerate(self.player.bench):
            if owned.uid == uid:
                return owned, f"b{i}"
        raise DemoError("棋子已移动、合成或卖出，请重新选择")

    def teach_bots(self):
        for seat in self.bots:
            if tactics_mod.enabled(self.ruleset):
                self._claim_bot_rewards(seat)
            for technique in techniques_mod.ids_for(self.ruleset):
                for owned in seat.board:
                    if seat.inventory.techniques[technique] <= 0:
                        break
                    if owned.technique is None and techniques_mod.compatible_species(
                            owned.piece.species_id, technique, ruleset=self.ruleset):
                        owned.technique = technique
                        seat.inventory.techniques[technique] -= 1
            if tactics_mod.enabled(self.ruleset):
                self._configure_bot_tactics(seat)

    def _positions(self, seat):
        if seat is self.player:
            return seat.battle_positions()
        return [(i % GRID_COLS, 3 - i // GRID_COLS) for i in range(len(seat.board))]

    def validate_tactical(self, seat, config):
        if not isinstance(config, dict) or set(config) != {'guard', 'weather'}:
            raise DemoError('战术配置字段无效')
        if not tactics_mod.enabled(self.ruleset) and any(config.values()):
            raise DemoError('当前规则不支持战术配置')
        board = {o.uid: (i, o) for i, o in enumerate(seat.board)}
        positions = self._positions(seat)
        for kind, keys in (('guard', {'uid', 'target_uid'}), ('weather', {'uid'})):
            entry = config[kind]
            if entry is None:
                continue
            if not isinstance(entry, dict) or set(entry) != keys or any(
                    not isinstance(value, str) or value not in board for value in entry.values()):
                raise DemoError('战术棋子必须仍在场上，请重新选择')
            index, unit = board[entry['uid']]
            if kind == 'weather':
                if unit.technique not in ('sunny_day', 'rain_dance'):
                    raise DemoError('天气手需要先学习晴天或求雨')
            else:
                if unit.technique != 'guard':
                    raise DemoError('护卫需要先学习护卫技能机')
                target_index = board[entry['target_uid']][0]
                a, b = positions[index], positions[target_index]
                if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
                    raise DemoError('护卫与受保护队友需要四向相邻，请调整站位后重选')
        return config

    def refresh_tactics(self):
        """Disable stale selections; never silently choose another player target."""
        if not tactics_mod.enabled(self.ruleset):
            return []
        self.ensure_unit_ids()
        messages = []
        for seat in self.seats:
            config = self.tactical[seat.seat]
            for kind in ('guard', 'weather'):
                if config[kind] is None:
                    continue
                probe = {'guard': None, 'weather': None, kind: config[kind]}
                try:
                    self.validate_tactical(seat, probe)
                except DemoError:
                    config[kind] = None
                    if seat is self.player:
                        note = ('护卫' if kind == 'guard' else '天气手') + '配置已失效并关闭，请重新选择'
                        self._say(note)
                        messages.append(note)
        return messages

    def battle_tactics(self, seat):
        if seat is None:
            return None
        config = self.validate_tactical(seat, self.tactical[seat.seat])
        lookup = {o.uid: i for i, o in enumerate(seat.board)}
        return {'guard': ({'source': lookup[config['guard']['uid']],
                           'target': lookup[config['guard']['target_uid']]}
                          if config['guard'] else None),
                'weather': ({'source': lookup[config['weather']['uid']]}
                            if config['weather'] else None)}

    def _configure_bot_tactics(self, seat):
        self.ensure_unit_ids()
        config = {'guard': None, 'weather': None}
        positions = self._positions(seat)
        for i, owned in enumerate(seat.board):
            if owned.technique == 'guard' and config['guard'] is None:
                adjacent = [o for j, o in enumerate(seat.board) if i != j and
                            abs(positions[i][0] - positions[j][0]) +
                            abs(positions[i][1] - positions[j][1]) == 1]
                if adjacent:
                    target = max(adjacent, key=lambda o: (o.piece.tier, o.piece.species_id))
                    config['guard'] = {'uid': owned.uid, 'target_uid': target.uid}
            if owned.technique in ('sunny_day', 'rain_dance') and config['weather'] is None:
                config['weather'] = {'uid': owned.uid}
        self.tactical[seat.seat] = config

    def _grant_technique_choice(self, seat, round_no):
        reward_id = f'{self.run_id}:r{round_no}:s{seat.seat}:technique'
        if any(row['id'] == reward_id for row in self.rewards):
            return
        rng = rng_mod.derive(self.seed, round_no, 'pve', 4096 + seat.seat)
        candidates = list(techniques_mod.ids_for(self.ruleset))
        # A universal guard is a real choice, consuming the same one-machine
        # grant as the original expedition; no free extra demonstration item.
        options = ['guard']
        compatible = [key for key in candidates if key != 'guard' and any(
            techniques_mod.compatible_species(o.piece.species_id, key, ruleset=self.ruleset) for o in seat.all_pieces())]
        options.append(rng.choice(compatible or ['rest']))
        options.append(rng.choice([key for key in candidates if key not in options]))
        self.rewards.append({'id': reward_id, 'seat': seat.seat, 'round': round_no,
                             'kind': 'technique', 'status': 'pending',
                             'options': options, 'choice': None, 'closed_reason': None})

    def _claim_bot_rewards(self, seat):
        if not seat.alive:
            return
        for row in self.rewards:
            if row['seat'] != seat.seat or row['status'] != 'pending':
                continue
            def score(key):
                eligible = [o for o in seat.board if o.technique is None and
                            techniques_mod.compatible_species(o.piece.species_id, key, ruleset=self.ruleset)]
                if not eligible:
                    return (0, 0)
                if key in ('sunny_day', 'rain_dance'):
                    types = {'FIRE', 'GRASS'} if key == 'sunny_day' else {'WATER'}
                    return (1, 2 * sum(bool(types.intersection(o.piece.types)) for o in seat.board))
                if key == 'guard':
                    return (1, 3 if len(seat.board) > 1 else 1)
                # 通用评分：技能类别 × 携带者定位匹配度（与 bot 学习决策同一张表）。
                match = max(arena_mod._BOT_ROLE_MATCH.get(
                    techniques_mod.category_of(key) or '', {}).get(
                        getattr(o.piece, 'role_key', 'attack'), 0) for o in eligible)
                return (1, 1 + match)
            choice = max(row['options'], key=score)
            seat.inventory.techniques[choice] += 1
            row.update(status='claimed', choice=choice)

    def _close_terminal_rewards(self):
        for row in self.rewards:
            if row['status'] == 'pending' and (self.phase == 'over' or not self.seats[row['seat']].alive):
                row.update(status='closed', closed_reason='terminal' if self.phase == 'over' else 'eliminated')
        for row in self.arena_component_choices:
            if row['status'] == 'pending' and (self.phase == 'over' or not self.seats[row['seat']].alive):
                row.update(status='closed', closed_reason='run_finished' if self.phase == 'over' else 'eliminated')

    def observe(self, fielded=(), won=()):
        seen = {o.piece.species_id for o in self.player.all_pieces()}
        seen.update(s for s in self.player.shop.slots if s is not None)
        for entry in self.opponent_comp or []:
            seen.add((entry[0] if isinstance(entry, tuple) else entry).species_id)
        if self.round_no > 0 and self.round_no % 5 == 0 and self.player.alive:
            seen.update(PVE_WAVES[min(self.round_no // 5 - 1, len(PVE_WAVES) - 1)])
        for key, incoming in (("seen", seen | set(fielded) | set(won)),
                              ("fielded", set(fielded) | set(won)), ("won", won)):
            self.discoveries[key] = sorted(set(self.discoveries[key]) | set(incoming))

    def progress_snapshot(self):
        snapshot = {"run_id": self.run_id, **copy.deepcopy(self.discoveries),
                    "round": self.eliminated_round or self.round_no,
                    "finished": not self.player.alive or self.phase == "over",
                    "rank": self.player.rank}
        if self.is_arena:
            snapshot["arena"] = copy.deepcopy(self.arena_run)
        return snapshot

    # ---- 工具 ----
    @property
    def seats(self) -> list:
        return [self.player] + self.bots

    def _alive(self) -> list:
        return [e for e in self.seats if e.alive]

    def _say(self, line: str) -> None:
        self.log.append(f"R{self.round_no}｜{line}")
        if len(self.log) > 240:
            del self.log[:120]

    def combine_player(self) -> list:
        """玩家 3 合 1（复用 shop.try_combine；格位按对象身份回填）。"""
        p = self.player
        if self.is_arena:
            self.ensure_unit_ids()
        pos_map = {id(o): pos for pos, o in p.grid.items()}
        uid_pos = {o.uid: pos for pos, o in p.grid.items() if o.uid is not None}
        board_list = list(p.board)
        logs = try_combine(board_list, p.bench, self.pool, self.templates,
                           p.inventory, respect_locks=tactics_mod.evolution_choices_enabled(self.ruleset))
        if logs:
            p.combines += len(logs)
            p.grid = {pos_map[id(o)]: o for o in board_list if id(o) in pos_map}
            if self.is_arena:
                # A merge that consumed a deployed copy takes that copy's cell back,
                # instead of dropping the upgraded unit onto the bench.
                for owned in list(p.bench):
                    pos = uid_pos.get(owned.uid)
                    if pos is not None and pos not in p.grid and len(p.grid) < p.pop():
                        p.bench.remove(owned)
                        p.grid[pos] = owned
        return logs

    def locate(self, loc: str):
        """'b<i>' 备战格 / 'g<r>,<c>' 战场格 -> (OwnedPiece, 容器, 键)。"""
        p = self.player
        try:
            if loc.startswith("b"):
                i = int(loc[1:])
                if not (0 <= i < len(p.bench)):
                    raise DemoError("备战格里没有棋子")
                return p.bench[i], "bench", i
            m = loc[1:].split(",")
            r, c = int(m[0]), int(m[1])
            if not (0 <= r < self.grid_rows and 0 <= c < GRID_COLS):
                raise DemoError("格子坐标越界")
            if (r, c) not in p.grid:
                raise DemoError("这个格子是空的")
            return p.grid[(r, c)], "grid", (r, c)
        except (IndexError, ValueError):
            raise DemoError(f"无法识别的位置 {loc!r}")

    # ---- 回合推进 ----
    def _loss_damage(self, round_no, survivors):
        return pacing.loss_damage(self.ruleset, round_no, survivors)

    def begin_round(self, r: int) -> None:
        self.round_no = r
        self.phase = "prep"
        self.last_battle = None
        self.opponent_comp = None
        self.opponent_learned = None
        self.opponent_tactics = None
        self.opponent_formation = None
        if pacing.enabled(self.ruleset) and r >= pacing.DEFAULT_NATURAL_END_POLICY.start_round:
            self._say(f'终局压力：败方本轮至少扣 {pacing.DEFAULT_NATURAL_END_POLICY.minimum_loss} 生命；胜方不掉血')
        for e in self._alive():
            extra = (arena_session.extra_interest(e, e.gold + economy.BASE_INCOME)
                     if self.is_depth else 0)
            e.gold += economy.round_income(e.gold, e.streak) + extra
            e.gold += items_mod.lucky_egg_income(e)
            e.level, e.xp = economy.gain_round_xp(e.level, e.xp)
        p = self.player
        p.refresh_j = 0
        if p.alive and not p.shop_locked:
            self._roll_player_shop(rng_mod.derive(
                self.seed, r, "shop", rng_mod.shop_counter(p.seat, 0)))
        for b in self.bots:
            if b.alive:
                b.shop.roll(rng_mod.derive(
                    self.seed, r, "shop", rng_mod.shop_counter(b.seat, 0)),
                    b.level)
        for b in self.bots:
            if b.alive:
                b.decide(r, self.seats,
                         rng_mod.derive(self.seed, r, "bots", b.seat))
        self.teach_bots()
        if self.is_arena:
            arena_mod.begin_round(self)
        if self.is_depth:
            arena_session.begin_round(self)
        # 配对：复用 match 规则（无重复对手优先 + 奇数打幽灵），
        # pair 子流每轮现派生，prep 期算好供 UI 展示对手快照（battle 时原样使用）
        self.pairs = None
        self.ghost_seat = self.ghost_src = None
        if r % 5 == 0:
            self.opp_view = self._pve_view(r)
        else:
            pair_rng = rng_mod.derive(self.seed, r, "pair")
            alive = self._alive()
            pairs, odd = _Match._pair_up(None, alive, pair_rng)
            ghost_src = None
            if odd is not None and len(alive) > 1:
                ghost_src = pair_rng.choice([e for e in alive if e is not odd])
            self.pairs, self.ghost_seat, self.ghost_src = pairs, odd, ghost_src
            if p.alive:
                self.opp_view = self._opponent_view()

    def _roll_player_shop(self, rng) -> None:
        # 2026-09-14 平衡 pass：sim SHOP_SLOTS 已对齐 4 格（docs/10 裁定），
        # bot 与玩家同规则，适配层不再裁第 5 格
        if self.is_depth:
            arena_session.sync_chase(self.player)   # arena_v3 追星 (docs/81)
        self.player.shop.roll(rng, self.player.level)

    def _enemy_rows(self, board: list, *, formation_key=None, entries=None, side_hint=0):
        """与 team1 的 back 部署一致：team0 坐标旋转 180°。"""
        rows = [[None] * GRID_COLS for _ in range(self.grid_rows)]
        if self.is_arena:
            src_entries = entries if entries is not None else board
            has_pieces = bool(src_entries) and all(
                isinstance(e, tuple) or hasattr(e, 'piece') or hasattr(e, 'species_id')
                for e in src_entries)
            terrain = (arena_depth.terrain_for_round(self.seed, self.round_no)
                       if self.is_depth and has_pieces else None)
            positions = arena_mod.positions_for(
                src_entries, 1, terrain, formation_key=formation_key, side_hint=side_hint)
            for entry, (col, row) in zip(board, positions):
                rows[row][col] = entry
            return rows
        for i, owned in enumerate(board[:2 * GRID_COLS]):
            rows[i // GRID_COLS][GRID_COLS - 1 - i % GRID_COLS] = owned
        return rows

    def _opponent_view(self):
        p = self.player
        src = None
        if self.ghost_seat is p and self.ghost_src is not None:
            src, name = self.ghost_src, f"幽灵（{self.ghost_src.name} 镜像）"
        else:
            for a, b in self.pairs or []:
                if a is p:
                    src, name = b, b.name
                elif b is p:
                    src, name = a, a.name
        if src is None:
            return None
        # 侦察快照即本轮承诺的对手布阵；玩家准备时不会再暗中换位（docs/31）。
        if isinstance(src, Bot):
            src.counter_vs(p.board)
            if tactics_mod.enabled(self.ruleset):
                self._configure_bot_tactics(src)
        self.opponent_comp = list(src.battle_comp())
        self.opponent_learned = [o.technique for o in src.board]
        if self.is_depth:
            terrain = arena_depth.terrain_for_round(self.seed, self.round_no)
            self.opponent_formation = arena_depth.choose_formation(
                src.board, opponent=p.board, terrain=terrain,
                opponent_augments=arena_session.augment_keys(p),
                opponent_order=arena_session.order_of(self, p),
                ruleset=self.ruleset)
        else:
            self.opponent_formation = None
        if tactics_mod.enabled(self.ruleset):
            self.opponent_tactics = copy.deepcopy(self.battle_tactics(src))
        def opponent_piece(owned):
            if self.is_arena:
                return _owned_view(owned, self.ruleset)
            # Classic opponent snapshots have never persisted an owned UID.
            return _piece_view(owned.piece, owned.item, self.ruleset)
        view = {"name": name, "hp": src.hp, "level": src.level,
                "rows": [[opponent_piece(o) if o else None for o in row]
                         for row in self._enemy_rows(src.board, formation_key=self.opponent_formation,
                                                     side_hint=self.round_no + src.seat)],
                "bench": [opponent_piece(o) for o in src.bench[:GRID_COLS]]}
        if self.opponent_formation is not None:
            view["formation"] = arena_depth.formation_view(self.opponent_formation)
        return view

    def _pve_view(self, r: int):
        waves = arena_mod.PVE_WAVES if self.is_arena else PVE_WAVES
        labels = arena_mod.PVE_LABELS if self.is_arena else PVE_LABELS
        wave_ids = waves[min(r // 5 - 1, len(waves) - 1)]
        label = labels[min(r // 5 - 1, len(labels) - 1)]
        pieces = [make_piece(sid, arena_mod.build_templates() if self.is_arena else self.templates)
                  for sid in wave_ids]
        if self.is_depth:
            pieces = arena_depth.streak_wave(arena_depth.scale_pve(pieces, r), self.player.streak)
        row = [_piece_view(piece, ruleset=self.ruleset) for piece in pieces]
        rows = self._enemy_rows(row)
        return {"name": f"野怪轮 · {label}", "hp": None, "level": None,
                "rows": rows, "bench": [], "pve": True}

    # ---- 战斗结算 ----
    def end_prep(self) -> None:
        if self.phase != "prep":
            raise DemoError("当前不是准备阶段（先看完战斗再进下一轮）")
        if self.is_arena and self.player.alive and self.arena_augments_pending:
            raise DemoError('请先选择本轮海克斯强化，再开始战斗')
        if self.player.alive and any(row['seat'] == 0 and row['status'] == 'pending' for row in self.rewards):
            raise DemoError('还有待领取技能机，请先领取或明确放弃本次奖励')
        if self.is_depth:
            note = arena_session.finish_draft(self)
            if note:
                self._say('选秀自动选择：' + note)
            arena_session.auto_mods(self.player, seed=self.seed)
        self.refresh_tactics()
        r = self.round_no
        self.observe(fielded=[o.piece.species_id for o in self.player.board])
        weather = None if self.is_arena else weather_for_round(r)
        if weather is not None:
            self._say(f"天气：{weather_mod.WEATHERS[weather]['label']}"
                      f"（{WEATHER_NOTE[weather]}）")
        if r % 5 == 0:
            events = self._resolve_pve(r, weather)
        else:
            events = self._resolve_pvp(r, weather)
        for seat, dmg, _note in events:
            if dmg > 0:
                seat.hp -= dmg
                seat.last_damage = dmg
        for e in [x for x in self.seats if x.alive and x.hp <= 0]:
            self._eliminate(e)
        self.phase = "battle"
        if len(self._alive()) <= 1 or r >= MAX_ROUNDS:
            self._finalize()
        self._close_terminal_rewards()

        # One committed report per player round. Playback and loading only read
        # this ledger; they must never resolve another battle or grant rewards.
        meta = self.last_battle
        if meta and meta.get('round') == r and not any(row['round'] == r for row in self.battle_history):
            self.battle_history.append({
                'round': r, 'winner': meta['winner'],
                'duration': meta.get('duration', 0), 'pve': meta.get('pve', False),
                'ghost': meta.get('ghost', False), 'opp_name': meta.get('opp_name', '对手'),
                'statistics': copy.deepcopy(meta.get('statistics')),
                **({key: copy.deepcopy(meta[key]) for key in REPORT_EFFECT_KEYS}
                   if meta.get('effect_version') == 1 else {}),
            })
            if self.is_arena:
                self._track_arena_progress(meta)
            # Prep-screen read-out only (docs/62): last_battle is cleared when the
            # next round starts, so keep our rule ledger rows in memory. Not saved.
            if self.is_depth and isinstance(meta.get('ledger'), list):
                self.last_rule_ledger = {'round': r, 'rows': copy.deepcopy(
                    [row for row in meta['ledger'] if row.get('team') == 0])}
                # arena_v3: reactions the player completed this run (UI only, not saved;
                # the page keeps a cross-run discovery list in localStorage).
                seen = set(getattr(self, 'kw_seen', ()))
                seen.update(row['id'] for row in meta['ledger']
                            if row.get('team') == 0 and row.get('source') == 'reaction' and row.get('triggers'))
                self.kw_seen = sorted(seen)

    def _track_arena_progress(self, meta):
        """Fold one committed player battle into the run's challenge counters."""
        run = self.arena_run
        statistics = meta.get('statistics') or {}
        run['kills'] += sum(row.get('kills', 0) for row in statistics.get('units') or []
                            if row.get('team') == 0)
        combinations = meta.get('combinations') if meta.get('effect_version') == 1 else None
        if isinstance(combinations, dict):
            run['combos'] = max(run['combos'], combinations.get('triggers', 0))
        import arena_bonds
        lit = {row['id'] for row in arena_bonds.preparation(
            [o.piece for o in self.player.board])['entries'] if row['tier']}
        run['bonds'] = sorted(set(run['bonds']) | lit)
        run['streak'] = max(run['streak'], max(0, self.player.streak))

    def _record_scouting_battle(self, r, a, b, result, *, pve=False, ghost=False,
                                source='battle', opp_name=None):
        """Record the existing result once. Ghost sources never become participants."""
        if not self.is_arena or result.get('statistics') is None or result.get('effect_version') != 1:
            return
        if self.scouting_history is None:
            self.scouting_history = {'version': 1, 'from_round': r, 'seats': [[] for _ in range(8)]}
        for seat, opponent, team in ((a, b, 0),) if pve or ghost else ((a, b, 0), (b, a, 1)):
            ledger = self.scouting_history['seats'][seat.seat]
            if any(row['round'] == r for row in ledger):
                continue
            winner = result['winner']
            report = {'round': r, 'winner': None if winner is None else winner ^ team,
                      'duration': result.get('duration', 0), 'pve': pve, 'ghost': ghost,
                      'opp_name': opp_name if pve else opponent.name,
                      'opp_seat': None if pve else opponent.seat, 'source': source,
                      'statistics': copy.deepcopy(result.get('statistics'))}
            if report['statistics'] is not None and team:
                stats = report['statistics']
                for row in stats['units']:
                    row['team'] ^= 1
                # Stable sequential idx keeps the existing statistics contract.
                stats['units'].sort(key=lambda row: (row['team'], row['idx']))
                for idx, row in enumerate(stats['units']):
                    row['idx'] = idx
                stats['totals'] = [{**row, 'team': row['team'] ^ 1}
                                   for row in reversed(stats['totals'])]
            if result.get('effect_version') == 1:
                report['effect_version'] = 1
                for ours, theirs in (('combinations', 'enemy_combinations'), ('fields', 'enemy_fields')):
                    report[ours] = copy.deepcopy(result[theirs if team else ours])
                    report[theirs] = copy.deepcopy(result[ours if team else theirs])
            ledger.append(report)
            del ledger[:-3]

    def _uncontested_result(self, a, b, comp_a, comp_b, winner):
        # Only zero counter initialization; no run, rewards or session RNG are replayed.
        battle = Battle(comp_a, comp_b, rng_mod.derive(self.seed, self.round_no, 'battle', 0),
                        layout='back', **self.battle_options(a, b))
        result = {'winner': winner, 'survivors': {0: len(comp_a), 1: len(comp_b)},
                  'duration': 0, 'statistics': battle.statistics()}
        if self.is_arena:
            result.update(_battle_effects([], {}))
        return result

    def _battle_research(self, battle, seats=(0, 1)):
        """Private per-seat evidence; underscore data never enters saved loot."""
        if not self.is_arena:
            return {}
        teams = {0: [], 1: []}
        for unit in battle.units:
            if unit.team in teams:
                teams[unit.team].append(unit)
        return {seat: arena_research.review(battle, team)
                for team, seat in enumerate(seats) if seat is not None}

    def _fight(self, r, battle_i, a, b, weather):
        """bot 对 bot：秒算，只留结果（与 match._pvp_round 同轨）。"""
        if tactics_mod.enabled(self.ruleset):
            for seat in (a, b):
                if isinstance(seat, Bot):
                    self._configure_bot_tactics(seat)
        battle = Battle(a.battle_comp(), b.battle_comp(),
                        rng_mod.derive(self.seed, r, "battle", battle_i),
                        layout="back", weather_name=weather,
                        **self.battle_options(a, b))
        result = battle.run()
        if self.is_arena:
            result['statistics'] = battle.statistics()
            result.update(_battle_effects(battle.events, {u.idx: u.team for u in battle.units}))
            result['_research_by_seat'] = self._battle_research(battle, (a.seat, b.seat))
            if self.is_depth:
                result['_bonds_by_seat'] = {a.seat: arena_depth.contributed_rules(battle, 0),
                                            b.seat: arena_depth.contributed_rules(battle, 1)}
        return result

    def _grant_arena_loot(self, seat, result, research=None, bonds=None):
        """Settle each real seat once; loading and playback never issue resources."""
        if not self.is_arena:
            return
        from arena_rewards import roll_rewards, grant_rewards, reward_view
        reward_id = f'{self.run_id}:r{self.round_no}:s{seat.seat}:loot'
        if any(row['id'] == reward_id for row in self.arena_loot):
            return
        if research is not None:
            arena_research.settle(self.arena_research, seat.seat, self.round_no, research)
        loot_rng = rng_mod.derive(self.seed, self.round_no, 'pve', 12000 + seat.seat)
        grants = (arena_session.roll_rewards(loot_rng, result, seat) if self.is_depth
                  else roll_rewards(loot_rng, result))
        grant_rewards(seat, grants)
        if self.is_depth:
            for line in arena_session.update_quests(self, seat, result, bonds or []):
                if seat is self.player:
                    self._say(line)
        self.arena_loot.append({'id': reward_id, 'round': self.round_no,
                               'seat': seat.seat, 'result': result, 'grants': grants})
        self._grant_arena_component_choice(seat)
        if seat is self.player:
            names = '、'.join(reward_view(grant)['name'] for grant in grants)
            self._say(f'回合奖励已入仓：{names}' + ('（每场1份；连败3场起额外补1个组件）' if self.is_depth
                                                  else '（胜利2份，失败或平局1份）'))

    def _grant_arena_component_choice(self, seat):
        from arena_rewards import (COMPONENT_CHOICE_ROUNDS, component_choice,
                                   bot_component_choice, claim_component)
        if (not self.is_arena or self.round_no not in COMPONENT_CHOICE_ROUNDS
                or self.round_no < self.arena_component_choice_start):
            return
        # Only committed real-seat loot proves participation in this settlement.
        if not any(row['round'] == self.round_no and row['seat'] == seat.seat
                   for row in self.arena_loot):
            return
        reward = component_choice(self.run_id, self.round_no, seat.seat)
        if any(row['id'] == reward['id'] for row in self.arena_component_choices):
            return
        if seat is not self.player:
            choice = bot_component_choice(
                seat, reward['options'],
                rng_mod.derive(self.seed, self.round_no, 'pve', 13000 + seat.seat))
            claim_component(seat, reward, choice)
        self.arena_component_choices.append(reward)
        if seat is self.player:
            self._say('获得阶段组件补给：下一准备阶段可从8种组件中任选1件，胜负均可领取')

    def _resolve_pvp(self, r, weather):
        events = []
        battle_i = 0
        p = self.player
        for a, b in self.pairs:
            dmg = {id(a): 0, id(b): 0}
            note = ""
            winner = None
            scout_result = None
            scout_source = 'battle'
            if a.battle_comp() and b.battle_comp():
                if p not in (a, b) and isinstance(a, Bot):
                    a.counter_vs(b.board)
                if p not in (a, b) and isinstance(b, Bot):
                    b.counter_vs(a.board)
                if p in (a, b):
                    # 玩家战斗：_fight_rendered 恒以玩家为 team0 —— 胜者
                    # 索引要换算回配对席位，再记 dmg/连胜
                    me, opp = (a, b) if a is p else (b, a)
                    meta = self._fight_rendered(r, battle_i, me, opp, weather)
                    scout_result = meta
                    w, surv = meta["winner"], meta["survivors"]
                    winner = (0 if a is p else 1) if w == 0 else (1 if a is p else 0) if w == 1 else None
                    if w == 0:
                        dmg[id(opp)] = self._loss_damage(r, surv[0])
                        note = f"你 胜（己方存活 {surv[0]}）"
                    elif w == 1:
                        dmg[id(me)] = self._loss_damage(r, surv[1])
                        note = f"{opp.name} 胜（存活 {surv[1]}）"
                    else:
                        dmg[id(me)] = self._loss_damage(r, surv[1])
                        dmg[id(opp)] = self._loss_damage(r, surv[0])
                        note = "平局双伤"
                    if w == 0:
                        self._streak_bounty(me, opp)
                    elif w == 1:
                        self._streak_bounty(opp, me)
                    self._streak(me, w == 0)
                    self._streak(opp, w == 1)
                    my = dmg[id(p)]
                    self._say(f"vs {opp.name}：{note}"
                              + (f"｜你 -{my}" if my else "｜你不掉血"))
                else:
                    res = self._fight(r, battle_i, a, b, weather)
                    scout_result = res
                    winner = res['winner']
                    if res["winner"] == 0:
                        dmg[id(b)] = self._loss_damage(r, res["survivors"][0])
                        note = f"{a.name} 胜（存活 {res['survivors'][0]}）"
                    elif res["winner"] == 1:
                        dmg[id(a)] = self._loss_damage(r, res["survivors"][1])
                        note = f"{b.name} 胜（存活 {res['survivors'][1]}）"
                    else:
                        dmg[id(a)] = self._loss_damage(r, res["survivors"][1])
                        dmg[id(b)] = self._loss_damage(r, res["survivors"][0])
                        note = "平局双伤"
                    if res["winner"] == 0:
                        self._streak_bounty(a, b)
                    elif res["winner"] == 1:
                        self._streak_bounty(b, a)
                    self._streak(a, res["winner"] == 0)
                    self._streak(b, res["winner"] == 1)
                    if note:
                        self._say(note)
                battle_i += 1
            else:
                if a.battle_comp():
                    winner = 0
                    dmg[id(b)] = self._loss_damage(r, len(a.battle_comp()))
                    self._streak(a, True), self._streak(b, False)
                    note = f"{a.name} 不战而胜"
                    if a is p:
                        self.observe(won=[o.piece.species_id for o in p.board])
                elif b.battle_comp():
                    winner = 1
                    dmg[id(a)] = self._loss_damage(r, len(b.battle_comp()))
                    self._streak(b, True), self._streak(a, False)
                    note = f"{b.name} 不战而胜"
                    if b is p:
                        self.observe(won=[o.piece.species_id for o in p.board])
                else:
                    note = "双方空场，无事发生"
                if p in (a, b):
                    opp = b if a is p else a
                    my = dmg[id(p)]
                    self._say(f"vs {opp.name}：{note}"
                              + (f"｜你 -{my}" if my else "｜你不掉血"))
                    player_winner = None if winner is None else (0 if (a if winner == 0 else b) is p else 1)
                    self._uncontested_battle(r, opp.name, p.battle_comp(), opp.battle_comp(),
                                             player_winner, note, opp=opp)
                    scout_result = self.last_battle
                elif self.is_arena:
                    scout_result = self._uncontested_result(a, b, a.battle_comp(), b.battle_comp(), winner)
                scout_source = 'uncontested'
            if scout_result is not None:
                # Rendered player fights always use player as team0.
                scout_a, scout_b = ((p, b if a is p else a) if p in (a, b) else (a, b))
                self._record_scouting_battle(r, scout_a, scout_b, scout_result, source=scout_source)
            research = (scout_result or {}).get('_research_by_seat', {}) if scout_result is not None else {}
            bonds = (scout_result or {}).get('_bonds_by_seat', {}) if scout_result is not None else {}
            self._grant_arena_loot(a, 'draw' if winner is None else 'win' if winner == 0 else 'loss',
                                   research.get(a.seat), bonds.get(a.seat))
            self._grant_arena_loot(b, 'draw' if winner is None else 'win' if winner == 1 else 'loss',
                                   research.get(b.seat), bonds.get(b.seat))
            for loser, opponent in ((a, b), (b, a)):
                self._record_defeat_damage(loser, opponent.seat, opponent.name,
                                           dmg[id(loser)], r,
                                           synergy=self._main_synergy_label(opponent))
            events.append((a, dmg[id(a)], note))
            events.append((b, dmg[id(b)], ""))
        if self.ghost_seat is not None:   # 奇数席打幽灵（败方照常掉血）
            odd = self.ghost_seat
            scout_source = 'battle'
            if odd is p and p.battle_comp():
                meta = self._fight_rendered(r, battle_i, p, self.ghost_src,
                                            weather, ghost=True)
                res = meta
            elif odd.battle_comp():
                if tactics_mod.enabled(self.ruleset):
                    for seat in (odd, self.ghost_src):
                        if isinstance(seat, Bot):
                            self._configure_bot_tactics(seat)
                ghost_positions = ([(GRID_COLS - 1 - c, self.grid_rows * 2 - 1 - row)
                                    for c, row in p.battle_positions()]
                                   if self.ghost_src is p else None)
                options = self.battle_options(odd, self.ghost_src)
                if ghost_positions is not None or not self.is_arena:
                    options['positions_b'] = ghost_positions
                battle = Battle(odd.battle_comp(), self.ghost_src.battle_comp(),
                                rng_mod.derive(self.seed, r, "battle", battle_i),
                                layout="back", weather_name=weather, **options)
                res = battle.run()
                if self.is_arena:
                    res['statistics'] = battle.statistics()
                    res.update(_battle_effects(battle.events, {u.idx: u.team for u in battle.units}))
                    res['_research_by_seat'] = self._battle_research(battle, (odd.seat, None))
                    if self.is_depth:
                        res['_bonds_by_seat'] = {odd.seat: arena_depth.contributed_rules(battle, 0)}
            else:   # 空场打幽灵：不战而败（保底掉血，Battle 空队会崩所以不走解算）
                res = {"winner": 1,
                       "survivors": {0: 0, 1: len(self.ghost_src.battle_comp())}}
                if odd is p:
                    self._uncontested_battle(r, self.ghost_src.name, [], self.ghost_src.battle_comp(),
                                             1, '空场，幽灵战不战而败', ghost=True, opp=self.ghost_src)
                    res = self.last_battle
                elif self.is_arena:
                    res = self._uncontested_result(odd, self.ghost_src, [], self.ghost_src.battle_comp(), 1)
                scout_source = 'uncontested'
            self._record_scouting_battle(r, odd, self.ghost_src, res, ghost=True, source=scout_source)
            dmg = 0
            if res["winner"] == 1 or self.is_arena and res['winner'] is None:
                dmg = self._loss_damage(r, res["survivors"][1])
                self._streak(odd, False)
            else:
                self._streak(odd, True)
            if odd is p:
                self._say(f"幽灵战（{self.ghost_src.name} 镜像）："
                          + (f"平局 -{dmg}" if self.is_arena and res['winner'] is None else f"败 -{dmg}" if dmg else "胜"))
            self._grant_arena_loot(odd, 'draw' if res['winner'] is None else 'win' if res['winner'] == 0 else 'loss',
                                   res.get('_research_by_seat', {}).get(odd.seat),
                                   res.get('_bonds_by_seat', {}).get(odd.seat))
            self._record_defeat_damage(odd, self.ghost_src.seat, self.ghost_src.name, dmg, r,
                                       synergy=self._main_synergy_label(self.ghost_src),
                                       defeat_name=f"幽灵（{self.ghost_src.name} 镜像）")
            events.append((odd, dmg, "幽灵战"))
        return events

    def _resolve_pve(self, r, weather):
        waves = arena_mod.PVE_WAVES if self.is_arena else PVE_WAVES
        labels = arena_mod.PVE_LABELS if self.is_arena else PVE_LABELS
        wave_name = f"野怪轮 · {labels[min(r // 5 - 1, len(labels) - 1)]}"
        wave_ids = waves[min(r // 5 - 1, len(waves) - 1)]
        wave = [make_piece(sid, arena_mod.build_templates() if self.is_arena else self.templates) for sid in wave_ids]
        if self.is_depth:
            wave = arena_depth.scale_pve(wave, r)
        base_wave = wave
        events = []
        battle_i = 0
        p = self.player
        alive = self._alive()
        for i, e in enumerate(alive):
            scout_source = 'battle'
            # arena_v2: a seat on a long win streak meets a tougher wild wave.
            wave = arena_depth.streak_wave(base_wave, e.streak) if self.is_depth else base_wave
            if e.battle_comp():
                if e is p:
                    meta = self._fight_rendered(r, battle_i, e, None, weather,
                                                wave=wave, pve=True)
                    res = meta
                else:
                    options = self.battle_options(e)
                    if self.is_arena:
                        options['positions_b'] = arena_mod.positions_for(wave, 1)
                    battle = Battle(e.battle_comp(), list(wave),
                                    rng_mod.derive(self.seed, r, "battle", battle_i),
                                    layout="back", weather_name=weather, **options)
                    res = battle.run()
                    if self.is_arena:
                        res['statistics'] = battle.statistics()
                        res.update(_battle_effects(battle.events, {u.idx: u.team for u in battle.units}))
                        res['_research_by_seat'] = self._battle_research(battle, (e.seat, None))
                        if self.is_depth:
                            res['_bonds_by_seat'] = {e.seat: arena_depth.contributed_rules(battle, 0)}
                battle_i += 1
                if res["winner"] == 0:
                    gold = rng_mod.derive(self.seed, r, "pve", i).randint(*PVE_GOLD)
                    e.gold += gold
                    if e is p:
                        self._say(f"野怪轮胜（+{gold} 金）")
                    if self.is_depth and arena_session.pve_bonus(self, e) and e is p:
                        self._say('寻宝者：野怪轮胜利额外获得 1 个组件')
                    treasure = arena_session.pve_treasure(self, e) if self.is_depth else None
                    if treasure and e is p:
                        self._say(f'野怪掉落宝物：{items_mod.FINISHED[treasure]["name"]}')
                else:
                    dmg = self._loss_damage(r, res["survivors"][1])
                    if e is p:
                        self._say(f"野怪轮败 -{dmg}（存活敌棋 "
                                  f"{res['survivors'][1]}）")
                    events.append((e, dmg, "野怪败"))
                    self._record_defeat_damage(e, -1, wave_name, dmg, r)
            else:
                res = {'winner': 1, 'survivors': {0: 0, 1: len(wave)}}
                dmg = self._loss_damage(r, len(wave))
                if e is p:
                    self._say(f"野怪轮不战而败 -{dmg}（场上没有棋子！）")
                    self._uncontested_battle(r, (self.opp_view or {}).get('name', '野怪'),
                                             [], wave, 1, '场上没有棋子，野怪轮不战而败', pve=True)
                    res = self.last_battle
                elif self.is_arena:
                    res = self._uncontested_result(e, None, [], wave, 1)
                scout_source = 'uncontested'
                events.append((e, dmg, "野怪空场"))
                self._record_defeat_damage(e, -1, wave_name, dmg, r)
            self._record_scouting_battle(r, e, None, res, pve=True, source=scout_source,
                                         opp_name=(self.opp_view or {}).get('name', '野怪'))
            self._grant_arena_loot(e, 'draw' if res['winner'] is None else 'win' if res['winner'] == 0 else 'loss',
                                   res.get('_research_by_seat', {}).get(e.seat),
                                   res.get('_bonds_by_seat', {}).get(e.seat))
        if self.is_arena:
            return events
        # S5 组件掉落：人头保底 + 血量加权加发（pve 子流掉落段，同 match）
        comps = sorted(items_mod.COMPONENT_ORDER)
        for i, e in enumerate(alive):
            rng_d = rng_mod.derive(self.seed, r, "pve",
                                   items_mod.PVE_DROP_COUNTER + i)
            e.inventory.add_component(rng_d.choice(comps))
            e.item_drops += 1
            if self.expedition is not None:
                if tactics_mod.enabled(self.ruleset):
                    self._grant_technique_choice(e, r)
                    if e is p:
                        self._say('获得一台待选技能机：下一准备阶段从三个固定选项中领取')
                else:
                    machine = rng_mod.derive(self.seed, r, "pve", 4096 + e.seat).choice(
                        techniques_mod.TECHNIQUE_IDS)
                    e.inventory.techniques[machine] += 1
                    if e is p:
                        self._say(f"技能机入仓：{techniques_mod.view(machine)['name']}；准备阶段可选择兼容棋子学习")
        weights = items_mod.drop_weights(alive)
        for j in range(items_mod.PVE_BONUS_DROPS):
            rng_d = rng_mod.derive(self.seed, r, "pve",
                                   items_mod.PVE_DROP_COUNTER + 256 + j)
            rec = rng_d.choices(alive, weights=weights)[0]
            rec.inventory.add_component(rng_d.choice(comps))
            rec.item_drops += 1
        got = {}
        for key, n in self.player.inventory.components.items():
            if n > 0:
                got[items_mod.COMPONENT_NAMES[key]] = got.get(
                    items_mod.COMPONENT_NAMES[key], 0) + n
        self._say("装备组件入仓：" + "、".join(
            f"{k}×{v}" for k, v in sorted(got.items()))
            if got else "野怪轮结束，等待下次掉落")
        return events

    def _uncontested_battle(self, r, opp_name, comp_a, comp_b, winner, headline,
                            pve=False, ghost=False, opp=None):
        """Record an empty-side round without running combat or rendering frames."""
        result = self._uncontested_result(self.player, opp, comp_a, comp_b, winner)
        self.last_battle = {
            'round': r, 'n': 0, 'events': [], 'duration': 0,
            'survivors': {0: len(comp_a), 1: len(comp_b)}, 'winner': winner,
            'opp_name': opp_name, 'headline': headline, 'pve': pve, 'ghost': ghost,
            'statistics': result['statistics'],
            **{key: result[key] for key in REPORT_EFFECT_KEYS if key in result},
        }

    def _fight_rendered(self, r, battle_i, me, opp, weather, ghost=False,
                        wave=None, pve=False):
        """玩家参与的战斗：渲染帧（=权威解算）。opp=None 时用野怪波次。"""
        comp_a = me.battle_comp()
        # 幽灵来源仍可能参加自己的另一场战斗，使用准备阶段已展示的拷贝。
        comp_b = (list(self.opponent_comp) if self.opponent_comp is not None else
                  opp.battle_comp()) if opp is not None else list(wave)
        rng = rng_mod.derive(self.seed, r, "battle", battle_i)
        out_dir = ROOT / ".build" / "demo" / self.sid / f"r{r}"
        t0 = time.time()
        battle_options = self.battle_options(me, opp)
        if self.is_arena:
            # Honor committed opponent formation frozen at snapshot generation (docs/31).
            battle_options['positions_b'] = arena_mod.positions_for(
                comp_b, 1, battle_options.get('arena_terrain') if opp is not None else None,
                formation_key=(self.opponent_formation if opp is not None else None),
                side_hint=(r + opp.seat if opp is not None else 0))
        if opp is not None and self.opponent_learned is not None:
            battle_options.pop("learned_b", None)
            if any(self.opponent_learned):
                battle_options["learned_b"] = list(self.opponent_learned)
        if opp is not None and tactics_mod.enabled(self.ruleset) and self.opponent_tactics is not None:
            battle_options['tactics_b'] = copy.deepcopy(self.opponent_tactics)
        if DEFER_RENDER:
            # 帧后台流式落盘：end_prep 只等权威解算，播放端边播边拉帧。
            player_positions = me.battle_positions()
            hud = {"hp": max(0, me.hp), "gold": me.gold,
                   "level": me.level, "round": r}
            meta, job = _prepare_battle_frames(
                comp_a, comp_b, rng, weather, out_dir,
                positions_a=player_positions,
                hud_snapshot=hud,
                **battle_options)
            meta["render_s"] = None   # 落帧完成后写入 meta.json
            with _RENDER_LOCK:
                # 参数快照供渲染中断后原地重建（阵容此后还会随对局变化）。
                while len(_RENDER_PARAMS) >= _RENDER_PARAMS_LIMIT:
                    _RENDER_PARAMS.pop(next(iter(_RENDER_PARAMS)))
                _RENDER_PARAMS[(str(self.sid), int(r))] = {
                    "comp_a": copy.deepcopy(comp_a), "comp_b": copy.deepcopy(comp_b),
                    "seed": self.seed, "battle_i": battle_i, "weather_name": weather,
                    "out_dir": out_dir, "positions_a": copy.deepcopy(player_positions),
                    "hud_snapshot": dict(hud),
                    "battle_options": copy.deepcopy(battle_options),
                    "total": meta["n"]}
                _RENDER_RESTARTS.discard((str(self.sid), int(r)))
                # 浏览器渲染（/play 默认）不预跑 Pillow 帧；PNG 回退或设备模式
                # 请求帧时由 ensure_render_job 首次开渲。
                lazy = self.is_arena and getattr(self, 'render_preference', None) == 'script'
                if lazy:
                    _RENDER_LAZY.add((str(self.sid), int(r)))
                else:
                    _RENDER_LAZY.discard((str(self.sid), int(r)))
            if not lazy:
                _start_render_job(job, out_dir, (str(self.sid), int(r)),
                                  f"battle-render-{self.sid}-r{r}")
        else:
            meta = _render_battle_frames(
                comp_a, comp_b, rng, weather, out_dir,
                positions_a=me.battle_positions(),
                hud_snapshot={"hp": max(0, me.hp), "gold": me.gold,
                              "level": me.level, "round": r},
                **battle_options)
            meta["render_s"] = round(time.time() - t0, 1)
        meta["round"] = r
        meta["pve"] = pve
        meta["ghost"] = ghost
        if self.is_arena:
            # 浏览器渲染脚本与帧目录同址；play.js 据此选择 JS 渲染器。
            meta["script"] = (out_dir / "script.json").is_file()
        meta["opp_name"] = (opp.name if opp is not None else
                            (self.opp_view or {}).get("name", "野怪"))
        winner = meta["winner"]
        if winner == 0:
            self.observe(won=[o.piece.species_id for o in me.board])
        meta["headline"] = ("你 获胜！" if winner == 0 else
                            "你 失败……" if winner == 1 else "平局")
        self.last_battle = meta
        if self.is_arena:
            teams = meta.get('research_teams') or [meta.get('research', {}), {}]
            research_by_seat = {me.seat: teams[0]}
            if opp is not None and not ghost and not pve:
                research_by_seat[opp.seat] = teams[1]
            meta['_research_by_seat'] = research_by_seat
            bonds = meta.get('_depth_bonds')
            if bonds:
                bonds_by_seat = {me.seat: bonds[0]}
                if opp is not None and not ghost and not pve:
                    bonds_by_seat[opp.seat] = bonds[1]
                meta['_bonds_by_seat'] = bonds_by_seat
        self.player_battles += 1
        self.player_frames_total += meta["n"]
        return meta

    def _streak_bounty(self, winner, loser):
        """arena_v2: ending a win streak of 3+ pays the winner (streak - 1) gold, at most 4."""
        if not self.is_depth or loser.streak < 3:
            return
        bonus = min(4, loser.streak - 1)
        winner.gold += bonus
        if winner is self.player:
            self._say(f'终结 {loser.name} 的 {loser.streak} 连胜：赏金 +{bonus} 金')

    @staticmethod
    def _streak(seat, won: bool) -> None:
        if won:
            seat.streak = seat.streak + 1 if seat.streak > 0 else 1
        else:
            seat.streak = seat.streak - 1 if seat.streak < 0 else -1

    def _main_synergy_label(self, seat):
        """当轮主羁绊 = 上场阵容最高计数属性（docs/11 §5.4，synergy/arena_bonds 现成计数）。"""
        rows = sorted(_synergy_view(self, seat), key=lambda row: (-row['n'], row['zh']))
        top = rows[0] if rows and rows[0]['n'] else None
        if top is None:
            return None
        circled = '①②③④⑤⑥⑦⑧⑨⑩'
        n = top['n']
        return f"{top['zh']}{circled[n - 1] if 1 <= n <= len(circled) else n}"

    def _record_defeat_damage(self, seat, key, name, damage, r, synergy=None, defeat_name=None):
        """PvP 掉血按对手席位累计（docs/11 §5.4）；同时记最近一次掉血来源。"""
        if not self.is_arena or damage <= 0:
            return
        ledger = self.damage_taken_by.setdefault(seat.seat, {})
        entry = ledger.setdefault(key, {'name': name, 'damage': 0})
        entry['name'] = name
        entry['damage'] += damage
        self.last_defeat[seat.seat] = {'round': r, 'name': defeat_name or name,
                                       'damage': damage, 'synergy': synergy}

    def _eliminate(self, seat) -> None:
        if isinstance(seat, PlayerSeat):
            self.final_team = [_owned_view(o, self.ruleset) for o in seat.board]
            self.eliminated_round = self.round_no
        seat.alive = False
        seat.rank = len(self._alive()) + 1
        for owned in seat.all_pieces():
            for sid in owned.sources:
                self.pool.put(sid)
        if isinstance(seat, PlayerSeat):
            seat.grid, seat.bench = {}, []
        else:
            seat.board, seat.bench = [], []
        seat.shop.return_all()
        if tactics_mod.enabled(self.ruleset):
            self.tactical[seat.seat] = {'guard': None, 'weather': None}
        self._close_terminal_rewards()
        self._say(f"{seat.name} 被淘汰（第 {seat.rank} 名）")

    def _finalize(self) -> None:
        self.phase = "over"
        self._close_terminal_rewards()
        alive = self._alive()
        if len(alive) == 1:
            alive[0].rank = 1
        else:
            for rank, e in enumerate(sorted(
                    alive, key=lambda x: (-x.hp, -x.level, x.seat)), 1):
                e.rank = rank
        order = sorted(self.seats, key=lambda e: (e.rank is None, e.rank))
        self._say("终局：" + " > ".join(
            f"{e.name}({e.rank})" for e in order[:3]))

    def next_round(self) -> None:
        if self.phase != "battle":
            raise DemoError("当前不在结算阶段")
        previous_round = self.round_no
        self.begin_round(self.round_no + 1)
        _prune_round_frames(self.sid, previous_round, keep_rounds=2)

    def finish_spectating(self) -> None:
        if self.player.alive and self.phase != "over":
            raise DemoError("仍在对局中，请先完成本轮战斗")
        for _ in range(MAX_ROUNDS + 1):
            if self.phase == "over":
                return
            if self.phase == "battle":
                self.next_round()
            if self.phase == "prep":
                self.end_prep()
        raise DemoError("观战轮数异常，请重新开局")


def _prune_round_frames(sid: str, current_round: int, keep_rounds: int = 2) -> None:
    """Keep only recent frame sets; committed battle summaries remain in saves."""
    if not re.fullmatch(r"[a-f0-9]{12}", sid or "") or type(current_round) is not int:
        return
    session_dir = ROOT / ".build" / "demo" / sid
    try:
        rounds = list(session_dir.iterdir())
    except OSError:
        return
    for directory in rounds:
        match = re.fullmatch(r"r(\d+)", directory.name)
        round_no = int(match.group(1)) if match else None
        if round_no is not None and round_no <= current_round - keep_rounds:
            _remove_inactive_render_path(directory, sid, round_no)


def _session_has_live_renderer(session_dir: Path) -> bool:
    """For cleanup, a live owner retains its directory even if progress stalls."""
    paths = ([session_dir / 'rendering.json'] if re.fullmatch(r'r\d+', session_dir.name)
             else session_dir.glob('r*/rendering.json'))
    for heartbeat_path in paths:
        try:
            row = json.loads(heartbeat_path.read_text())
            pid = row.get("pid")
        except (OSError, ValueError, TypeError):
            continue
        if type(pid) is not int or pid <= 0:
            continue
        try:
            os.kill(pid, 0)
        except OSError:
            continue
        return True
    return False


def _remove_inactive_render_path(directory: Path, sid: str, round_no=None) -> bool:
    # Cleanup is best-effort: contention must never delay a gameplay request.
    # The final check and delete share the same lock used to publish ownership.
    with _render_store_guard(blocking=False) as acquired:
        if not acquired:
            return False
        if any(owner == sid and (round_no is None or number == round_no)
               for owner, number in _RENDER_ACTIVE):
            return False
        if _session_has_live_renderer(directory):
            return False
        shutil.rmtree(directory, ignore_errors=True)
        return True


def _prune_render_store(max_sessions: int | None = None) -> None:
    """Bound historical frame directories; active workers are never removed."""
    limit = MAX_SESSIONS * 2 if max_sessions is None else max_sessions
    root = ROOT / ".build" / "demo"
    try:
        directories = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return
    def modified(path):
        try:
            return path.stat().st_mtime
        except OSError:
            return 0
    directories.sort(key=modified, reverse=True)
    for directory in directories[limit:]:
        _remove_inactive_render_path(directory, directory.name)


_HOUSEKEEPING_LOCK = threading.Lock()
_HOUSEKEEPING_STARTED = False


def start_render_housekeeping() -> None:
    """Run one bounded historical-frame cleanup after server startup."""
    global _HOUSEKEEPING_STARTED
    with _HOUSEKEEPING_LOCK:
        if _HOUSEKEEPING_STARTED:
            return
        _HOUSEKEEPING_STARTED = True
    worker = threading.Thread(target=_prune_render_store, name='battle-render-housekeeping',
                              daemon=True)
    worker.start()


# ---------------------------------------------------------------- 状态 JSON
def _hex(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def _piece_view(piece, item=None, ruleset=tactics_mod.BASE_RULESET):
    from data import pokedex
    from render_mockups import TYPE_COLORS
    dex = pokedex()
    from skills import resolve_cast, GENERIC_DESCRIPTIONS
    mv = resolve_cast(piece)
    from profiles import get as profile_of
    from skills import skill_of
    profile = profile_of(piece.species_id)
    skill = skill_of(piece.species_id)
    descriptions = GENERIC_DESCRIPTIONS
    from profiles import effective_range
    distance = effective_range(piece)
    view = {
        "sid": piece.species_id, "name": piece.name, "tier": piece.tier,
        "types": [TYPE_ZH.get(t, t) for t in piece.types],
        "colors": [_hex(TYPE_COLORS.get(t, (120, 120, 120)))
                   for t in piece.types],
        "ranged": distance > 1, "range": distance,
        "role": profile["role"] if profile else ("远程输出" if distance > 1 else "近战"),
        "skill_name": (skill["name"] if skill else "属性招式") if mv else "普通攻击",
        "skill_type": TYPE_ZH.get(mv['type'], mv['type']) if mv else '一般',
        "skill_description": (profile["ult"].get("note", descriptions.get(skill["arch"], skill["name"])) if profile and profile.get("ult") else
                              descriptions.get(skill["arch"], "") if skill else "能量满时释放属性招式")
                              if mv else "当前形态没有可释放的属性招式，仅进行普通攻击",
        "move": _move_zh(mv['name']) if mv else "—",
        "ability": abilities_mod.for_species(piece.species_id, ruleset),
        "item": item,
        "item_name": items_mod.FINISHED[item]["name"] if item else None,
    }
    if ruleset in arena_mod.RULESETS:
        import arena_bonds
        import arena_traits
        role = getattr(piece, 'role_key', 'attack')
        native = arena_skills.skill_of(piece.species_id)
        view.update(skill_name=native['name'],
                    skill_type=TYPE_ZH.get(native['type'], native['type']),
                    skill_description=native['description'], move=native['name'],
                    native_skill={**native, 'type': TYPE_ZH.get(native['type'], native['type']),
                                  'energy': arena_skills.ENERGY_MAX, 'replaceable': False})
        view.update(star=getattr(piece, 'star', 1), shiny=getattr(piece, 'shiny', False),
                    bonds=arena_bonds.memberships(piece),
                    trait=(_v4_trait(piece) if ruleset == tactics_mod.ARENA_ROUTE_RULESET else
                           arena_traits.for_species(piece.species_id, getattr(piece, 'arena_trait_key', None))),
                    trait_options=([] if ruleset == tactics_mod.ARENA_ROUTE_RULESET
                                   else arena_traits.options_for(piece.species_id)),
                    attack_style='远程' if distance > 1 else '近战',
                    role_key=role, role_name=arena_mod.ROLE_NAMES[role],
                    role_description=(arena_mod.ROLE_DESCRIPTIONS_V4 if ruleset == tactics_mod.ARENA_ROUTE_RULESET
                                      else arena_mod.ROLE_DESCRIPTIONS)[role],
                    learnable=[t['id'] for t in arena_mod.technique_catalog()
                               if techniques_mod.compatible_species(piece.species_id, t['id'], ruleset=ruleset)],
                    item_effect=_item_effect(item, 'budget_v1') if item else None,
                    stat_scope='deployment_base',
                    stats=_deployment_stats(piece, tactics_mod.is_depth(ruleset), ruleset),
                    family=families_mod.route_view(piece))
        if ruleset == tactics_mod.ARENA_ROUTE_RULESET and view.get('family'):
            # Branch choices preview each route's signature, the v4 trait (docs/83).
            import arena_signatures
            for route in view['family'].get('routes', ()):
                step = 1 if piece.family_id in families_mod.RARE else 2
                target = families_mod.make_piece(piece.family_id, step, route['branch'])
                route['trait'] = arena_signatures.trait_view(target)
    return view


def _v4_trait(piece):
    """arena_v4: the signature mechanic is the trait (docs/83)."""
    import arena_signatures
    return arena_signatures.trait_view(piece)


def _owned_view(owned, ruleset=tactics_mod.BASE_RULESET):
    piece = arena_mod.battle_piece(owned) if ruleset in arena_mod.RULESETS else owned.piece
    view = {**_piece_view(piece, owned.item, ruleset), 'uid': owned.uid,
            'technique': techniques_mod.view(owned.technique, ruleset)}
    return view


_DEPLOYMENT_STATS = {}


def _deployment_stats(piece, depth=False, ruleset=None):
    """Base deployment values, with star/role but without gear, bonds or augments.

    Reuse Unit and the simulator's deterministic arena modifier. No Battle is
    constructed, run, or randomized for a read-only panel.
    """
    key = (piece.species_id, piece.tier, piece.star, getattr(piece, 'family_id', None),
           getattr(piece, 'arena_trait_key', None), depth, ruleset if depth else None)
    if key not in _DEPLOYMENT_STATS:
        from combat import Unit
        import stat_budget
        unit = Unit(piece, 0, (0, 0), stat_mode='budget_v1')
        context = object.__new__(Battle)
        context.units, context.arena_teams = [unit], [(), ()]
        context.arena_growth = [{}, {}]
        context.arena_research = [{}, {}]
        context.depth = depth
        context.ruleset = ruleset if ruleset is not None else 'arena_v2'
        Battle._apply_arena_stats(context)
        _DEPLOYMENT_STATS[key] = {'max_hp': unit.max_hp, 'atk': unit.attack,
                                 'sp_atk': unit.sp_attack, 'defense': unit.defense,
                                 'sp_defense': unit.sp_defense,
                                 'speed': stat_budget.unit_stats(piece)['speed'],
                                 'attack_interval': round(unit.attack_interval, 3)}
        if ruleset == tactics_mod.ARENA_ROUTE_RULESET:
            # Four-axis speed plus comparable reference values (docs/83 §2.3).
            _DEPLOYMENT_STATS[key]['speed'] = stat_budget.unit_stats_v4(piece)['speed']
            _DEPLOYMENT_STATS[key].update(stat_budget.reference_v4(
                unit.max_hp, unit.attack, unit.defense, unit.attack_interval, unit.arena_dr))
    return dict(_DEPLOYMENT_STATS[key])


def _item_effect(key: str, stat_mode='legacy') -> str:
    if key == 'healing_needle':
        return '首次原生大招成功主命中后，最终主目标8秒内治疗减少60%；单槽取代启动或输出装备。'
    from build_rules import item_description
    override = item_description(key, stat_mode)
    if override:
        return override
    spec = items_mod.FINISHED[key]
    if spec.get('description'):
        return spec['description']
    parts = []
    for k, v in spec.items():
        if k in ("name", "pairs"):
            continue
        if k == "type_dmg":
            parts.append("、".join(
                f"{TYPE_ZH.get(t, t)}系大招+{round(p * 100)}%"
                for t, p in v.items()))
        elif isinstance(v, bool):
            parts.append(ITEM_KEY_ZH.get(k, k))
        elif k == "gold_per_round":
            parts.append(f"每轮金币+{v:g}")
        else:
            parts.append(f"{ITEM_KEY_ZH.get(k, k)}+{v * 100:g}%")
    return "，".join(parts) or "—"


def _synergy_effect_text(effects) -> str:
    names = {"speed": "攻速", "dmg": "伤害", "hp": "生命", "dr": "减伤",
             "energy": "回能", "sp_defense": "特防", "defense": "双防",
             "atk": "双攻", "ult_dmg": "大招伤害"}
    parts = []
    for key, value in effects.items():
        percent = f"{value * 100:g}%"
        if key == "ult_cap":
            parts.append(f"单次大招承伤≤{percent}最大生命")
        elif key == "heal":
            parts.append(f"每秒回复{percent}最大生命")
        else:
            parts.append(f"{names.get(key, key)}+{percent}")
    return " · ".join(parts)


def _synergy_view(sess, seat=None) -> list:
    from render_mockups import TYPE_COLORS
    comp = [o.piece for o in (sess.player if seat is None else seat).board]
    if sess.is_arena:
        import arena_bonds
        return [{**row, 'type': row['id'], 'zh': row['name'],
                 'color': _hex(TYPE_COLORS.get(row.get('element'), (145, 110, 190)))}
                for row in arena_bonds.preparation(comp)['entries']]
    counts = syn_mod.compute(comp)
    out = []
    for t, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        spec = syn_mod.SYNERGY_TABLE.get(t)
        if not spec:
            continue
        rungs = sorted(spec["tiers"])
        tier = syn_mod.tier_of(n, t)
        nxt = next((x for x in rungs if x > n), None)
        eff = ""
        if tier:
            eff = _synergy_effect_text(spec["tiers"][tier])
        out.append({"type": t, "zh": TYPE_ZH.get(t, t), "n": n, "tier": tier,
                    "next": nxt, "need": (nxt - n) if nxt else 0,
                    "color": _hex(TYPE_COLORS.get(t, (120, 120, 120))),
                    "effect": eff})
    return out


def _entry_weather_view(sess):
    """Forecast deployed opening traits from the current preparation snapshot.

    Teaching casts happen later and cannot be predicted here. Bench traits are
    deliberately excluded; PVE uses the same frozen opponent rows as scouting.
    """
    if not tactics_mod.entry_abilities_enabled(sess.ruleset):
        return None
    you = []
    for owned in sess.player.board:
        ability = abilities_mod.for_species(owned.piece.species_id, sess.ruleset)
        if ability:
            you.append({**ability, 'unit_name': owned.piece.name, 'uid': owned.uid})
    opponent = []
    for cells in (sess.opp_view or {}).get('rows', []):
        for piece in cells:
            ability = abilities_mod.for_species(piece['sid'], sess.ruleset) if piece else None
            if ability:
                opponent.append({**ability, 'unit_name': piece['name'], 'uid': piece.get('uid')})
    sources = you + opponent
    requested = {source['weather'] for source in sources}
    conflict = len(requested) > 1
    base = weather_for_round(sess.round_no)
    result = next(iter(requested)) if len(requested) == 1 else base
    label = {'sun': '晴天', 'rain': '雨天'}.get(result, weather_mod.WEATHERS[result]['label'] if result else '平静天气')
    if conflict:
        note = f'入场晴雨相抵，恢复{label}；所有入场次数消耗，之后教学仍可争夺。'
    elif sources:
        note = f"入场{label} {sources[0]['duration']:g}秒，双方共享；后续教学可覆盖。"
    else:
        note = '当前上场队伍没有天气特性，沿用本轮基础天气。'
    return {'you': you, 'opponent': opponent, 'conflict': conflict,
            'weather': result, 'zh': label, 'note': note}


def _evolution_preview(sess, *, uid=None, shop_index=None):
    """Read-only rehearsal of the real combine operation, including recursive buys."""
    p = sess.player
    plan = {'merges': [], 'auto_allowed': False, 'defer_allowed': False,
            'detail': '', 'from_sid': None, 'source_uids': []}
    board, bench, pool, inventory = copy.deepcopy((p.board, p.bench, sess.pool, p.inventory))
    if shop_index is not None:
        sid = p.shop.slots[shop_index]
        if sid is None:
            plan['detail'] = '商店格为空'
            return plan
        bought = shop_mod.OwnedPiece(sess.templates[sid], sess.templates[sid].tier)
        bought.uid = f'u{sess.next_unit_id:08d}'
        bench.append(bought)
        affordable = p.gold >= bought.invested
        eligible = pokedex().next_evolution(sid) is not None and sid not in shop_mod.TRADE_EVOLUTIONS
        plan['defer_allowed'] = eligible and affordable and len(bench) <= BENCH_CAP
        try_combine(board, bench, pool, sess.templates, inventory,
                    respect_locks=True, changes=plan['merges'])
        plan['auto_allowed'] = affordable and len(bench) <= BENCH_CAP
        if not affordable:
            plan['detail'] = '金币不足'
        elif not plan['auto_allowed']:
            plan['detail'] = '购买后备战席超过六格'
        elif not plan['merges']:
            plan['detail'] = '购买后没有自动进化；暂缓的实例不会被消耗'
    else:
        owned = next((o for o in board + bench if o.uid == uid), None)
        if owned is None:
            plan['detail'] = '棋子已移动、合成或卖出，请重新选择'
            return plan
        sid = owned.piece.species_id
        plan['from_sid'] = sid
        if sid in shop_mod.TRADE_EVOLUTIONS:
            plan['detail'] = '此形态只通过通信石进化；同名卡不会三合一'
            return plan
        if pokedex().next_evolution(sid) is None:
            plan['detail'] = '此形态已无后续关都进化；同名卡可独立上场或卖出，当前没有升星或训练'
            return plan
        others = [o for o in board + bench if o.piece.species_id == sid and o.uid != uid]
        if len(others) < 2:
            plan['detail'] = '需要三只同形态；可暂缓自动进化保留当前职责'
            return plan
        plan['source_uids'] = [uid] + [o.uid for o in others[:2]]
        try_combine(board, bench, pool, sess.templates, inventory, only_species=sid,
                    single=True, selected_uids=plan['source_uids'], changes=plan['merges'])
        plan['auto_allowed'] = len(plan['merges']) == 1 and len(bench) <= BENCH_CAP
        if not plan['merges']:
            plan['detail'] = '共享池里目标形态已售罄；保留当前三只'
        elif not plan['auto_allowed']:
            plan['detail'] = '产物需要一格备战席；先空出位置'
    for merge in plan['merges']:
        source = _piece_view(sess.templates[merge['from_sid']], ruleset=sess.ruleset)
        target = _piece_view(sess.templates[merge['to_sid']], ruleset=sess.ruleset)
        inherited = (items_mod.FINISHED[merge['inherit_item']]['name'] if merge['inherit_item'] else '无装备')
        teaching = techniques_mod.view(merge['inherit_technique'])
        returned = [items_mod.FINISHED[key]['name'] for key in merge['returned_items']]
        returned += [f"{techniques_mod.view(key)['name']}×{n}" for key, n in merge['returned_techniques'].items()]
        def counts(values):
            return '、'.join(f'{TYPE_ZH.get(key, key)}{n}' for key, n in sorted(values.items())) or '无'
        merge['detail'] = (f"{merge['from_name']}×3（{source['role']}；{'/'.join(source['types'])}；{source['skill_name']}）"
                           f" → {merge['to_name']}（{target['role']}；"
                           f"{'/'.join(target['types'])}；{target['skill_name']}）。累计投入{merge['invested']}金，"
                           f"直购目标{merge['to_tier']}金；合成后卖出返{max(1, merge['invested']-1)}金。"
                           f"目标库存{merge['target_remaining_before']}→{merge['to_remaining']}；"
                           f"上场{merge['board_before']}→{merge['board_after']}，备战{merge['bench_before']}→{merge['bench_after']}。"
                           f"上场羁绊 {counts(merge['synergies_before'])} → {counts(merge['synergies_after'])}。"
                           f"沿用编号{merge['result_uid']}，继承{inherited}、{teaching['name'] if teaching else '无教学'}；"
                           f"退回仓库{'、'.join(returned) or '无'}。产物在备战席，需要重新上场。")
    if plan['merges']:
        detail = ' '.join(row['detail'] for row in plan['merges'])
        plan['detail'] = ((plan['detail'] + '。') if plan['detail'] else '') + detail
        if shop_index is not None:
            plan['detail'] += ' 暂缓会跳过本次所有自动合成，并暂缓该形态全部实例。'
            if not plan['defer_allowed']:
                plan['detail'] += ' 当前不能暂缓购买（金币或备战容量不足）。'
        else:
            plan['detail'] += ' 明确进化只消耗选中实例及另两只同形态，只进化一步。'
    return plan


def _evolution_view(sess, owned):
    sid = owned.piece.species_id
    plan = _evolution_preview(sess, uid=owned.uid)
    return {'locked': owned.evolution_locked,
            'can_lock': pokedex().next_evolution(sid) is not None and sid not in shop_mod.TRADE_EVOLUTIONS,
            'can_evolve': plan['auto_allowed'], 'detail': plan['detail'], 'preview': plan}


def _scouting_rows(sess, seat) -> list:
    """Expose deployed cells without reconfiguring bots or changing battle snapshots."""
    if seat is sess.player:
        rows = [[None] * GRID_COLS for _ in range(sess.grid_rows)]
        for (r, c), owned in seat.grid.items():
            rows[r][c] = _owned_view(owned, sess.ruleset)
        return rows
    return [[_owned_view(owned, sess.ruleset) if owned else None for owned in row]
            for row in sess._enemy_rows(seat.board)]



def _committed_opponent_snapshot(sess, seat, opponent):
    if seat is not opponent or not sess.opp_view:
        return None
    rows = copy.deepcopy(sess.opp_view.get('rows', []))
    return {'round': sess.round_no, 'scope': 'committed_opponent', 'rows': rows,
            'board': [unit for row in rows for unit in row if unit],
            'note': '本轮已锁定的上场阵容；备战、海克斯另列当前公开配置。'}

def _scouting_opponent(sess):
    """Read the committed pairing; PVE never marks a trainer as the opponent."""
    if sess.round_no % 5 == 0:
        return None, False
    if sess.ghost_seat is sess.player and sess.ghost_src is not None:
        return sess.ghost_src, True
    for a, b in sess.pairs or []:
        if a is sess.player:
            return b, False
        if b is sess.player:
            return a, False
    return None, False


def _defeat_view(sess):
    """败因两行数据（docs/11 §5.4）：败于 = 淘汰轮来源；最大威胁 = 累计掉血第一名。"""
    threats = sess.damage_taken_by.get(0) or {}
    top = None
    if threats:
        _, entry = sorted(threats.items(), key=lambda kv: (-kv[1]['damage'], str(kv[0])))[0]
        top = {'name': entry['name'], 'damage': entry['damage']}
    defeated_by = None
    if not sess.player.alive:
        last = sess.last_defeat.get(0)
        if last is not None:
            defeated_by = {'name': last['name'], 'damage': last['damage'],
                           'round': last['round'], 'synergy': last.get('synergy')}
    if defeated_by is None and top is None:
        return None
    return {'defeated_by': defeated_by, 'top_threat': top}


def _growth_view(sess):
    """Arena challenge/growth panel: live profile progress plus run unlocks."""
    import arena_traits
    from esp32_runtime import NoSaveError
    from expedition import store
    # A read-only panel never creates the profile slot; only sync writes one.
    profile_store = store()
    try:
        profile = profile_store.store.load().state
    except NoSaveError:
        profile = metagame_mod.initial_profile()
    view = metagame_mod.view(profile)['arena']
    challenges = [{key: row[key] for key in ('id', 'name', 'description', 'current', 'target', 'unlocked')}
                  | {'rewards': [reward['name'] for reward in row['rewards']]}
                  for row in view['challenges']]
    augments = [{**arena_mod.augment_view(key), 'challenge': challenge,
                 'unlocked': key in sess.arena_unlocks['augments']}
                for key, challenge in sorted(arena_mod.AUGMENT_LOCKS.items())]
    owners = {spec['id']: sid for sid, spec in arena_traits.ALTERNATIVES.items()}
    traits = []
    for key, challenge in sorted(arena_traits.TRAIT_LOCKS.items()):
        sid = owners[key]
        traits.append({**arena_traits.for_species(sid, key), 'challenge': challenge,
                       'species_name': sess.templates[sid].name,
                       'unlocked': key in sess.arena_unlocks['traits']})
    names = {row['id']: row['name'] for row in view['challenges']}
    return {'stats': view['stats'], 'challenges': challenges,
            'augments': augments, 'traits': traits,
            'new_this_run': [names[cid] for cid in sess.arena_new_challenges if cid in names]}


def _annotate_trait_locks(view, sess):
    for option in view.get('trait_options') or []:
        if option.get('unlock_challenge'):
            option['locked'] = option['id'] not in sess.arena_unlocks['traits']


def _complete_frame_meta(directory, round_no, battle):
    try:
        meta = json.loads((directory / "meta.json").read_text())
    except (OSError, ValueError):
        return None
    n = meta.get("n")
    if type(n) is not int or not 0 < n <= 12000:
        return None
    if meta.get("round", round_no) != round_no or meta.get("winner") != battle.get("winner"):
        return None
    try:
        if not all((directory / f"{i}.png").is_file() and (directory / f"{i}.png").stat().st_size
                   for i in range(n)):
            return None
    except OSError:
        return None
    return meta


def _script_playback_meta(directory, round_no, battle):
    import battle_script
    script = battle_script.read_script(directory / battle_script.SCRIPT_FILE)
    meta = script.get("playback_meta") if script else None
    if not isinstance(meta, dict):
        return None
    n = meta.get("n")
    if type(n) is not int or not 0 < n <= 12000:
        return None
    if meta.get("round", round_no) != round_no or meta.get("winner") != battle.get("winner"):
        return None
    return {**meta, "script": True}


def _restore_battle_replay(session):
    """存档只存结算摘要；恢复时若该轮帧仍完整保留在本机磁盘，接回完整回放。

    渲染目录 .build/demo/<sid>/r<round>/ 与会话同机同 sid，恢复存档后原帧通常还在；
    meta.json 最后落盘且逐帧校验齐全才接回，否则保持 n=0 的「战果已恢复」桩。
    结算字段（winner/statistics/奖励效果）以存档里已校验的摘要为准，磁盘 meta 只供回放。
    """
    battle = getattr(session, "last_battle", None)
    if not battle or not battle.get("restored") or battle.get("n"):
        return
    round_no = battle.get("round")
    sid = getattr(session, "sid", None)
    if type(round_no) is not int or not sid:
        return
    directory = ROOT / ".build" / "demo" / str(sid) / f"r{round_no}"
    meta = _complete_frame_meta(directory, round_no, battle)
    if meta is None:
        # 无完整 PNG 帧集时，浏览器渲染脚本（同一次解算导出）同样可接回回放。
        meta = _script_playback_meta(directory, round_no, battle)
    if meta is None:
        return
    if (directory / "script.json").is_file():
        meta = {**meta, "script": True}
    merged = {**meta, "round": round_no, "winner": battle.get("winner"),
              "pve": battle.get("pve", False), "ghost": battle.get("ghost", False),
              "opp_name": battle.get("opp_name"),
              "headline": meta.get("headline") or battle.get("headline"),
              "statistics": battle.get("statistics") or meta.get("statistics"),
              "restored": True}
    for key in ("survivors", "duration"):
        if key in battle:
            merged[key] = battle[key]
    for key in REPORT_EFFECT_KEYS:
        if key in battle:
            merged[key] = battle[key]
    session.last_battle = merged


# Prep-phase mutations only change the player's own data; the static catalogs
# (species, bonds, traits) and other trainers' scouting rows are reused by the
# client. ``lite`` responses carry ``lite: true`` and a pool_remaining map instead.
LITE_SAFE_PHASES = ('prep',)


def state_json(sess, lite=False) -> dict:
    lite = bool(lite) and sess.is_arena and sess.phase in LITE_SAFE_PHASES
    sess.ensure_unit_ids()
    _restore_battle_replay(sess)
    p = sess.player
    stat_mode = 'budget_v1' if sess.expedition or sess.is_arena else 'legacy'
    from render_mockups import TYPE_COLORS
    weather = None if sess.is_arena else weather_for_round(sess.round_no)
    wkey = weather or ""
    board_rows = [[None] * GRID_COLS for _ in range(sess.grid_rows)]
    copies = {}
    for o in p.all_pieces():
        copies[o.piece.species_id] = copies.get(o.piece.species_id, 0) + 1
    for (r, c), o in p.grid.items():
        v = _owned_view(o, sess.ruleset)
        v['item_effect'] = _item_effect(o.item, stat_mode) if o.item else None
        v["copies"] = copies.get(o.piece.species_id, 1)
        v["sell"] = sell_value(o)
        if tactics_mod.evolution_choices_enabled(sess.ruleset):
            v['evolution'] = _evolution_view(sess, o)
        if sess.is_depth:
            v.update(arena_session.owned_view_extras(o, p))
        board_rows[r][c] = v
    bench = []
    for o in p.bench:
        v = _owned_view(o, sess.ruleset)
        v['item_effect'] = _item_effect(o.item, stat_mode) if o.item else None
        v["copies"] = copies.get(o.piece.species_id, 1)
        v["sell"] = sell_value(o)
        if tactics_mod.evolution_choices_enabled(sess.ruleset):
            v['evolution'] = _evolution_view(sess, o)
        if sess.is_depth:
            v.update(arena_session.owned_view_extras(o, p))
        bench.append(v)
    shop = []
    plan_top = None
    for i in range(sess.shop_slots):
        sid = p.shop.slots[i]
        if sid is None:
            shop.append(None)
        else:
            v = _piece_view(p.templates[sid], ruleset=sess.ruleset)
            v["price"] = p.templates[sid].tier
            if sess.is_arena:
                template = p.templates[sid]
                v['owned_copies'] = sum(1 for o in p.all_pieces()
                                        if getattr(o.piece, 'family_id', o.piece.species_id)
                                        == getattr(template, 'family_id', sid)
                                        and getattr(o.piece, 'star', 1) == 1)
                if families_mod.rare_piece(template) and arena_mod.holds_legendary(p.all_pieces()):
                    v['blocked'] = '传说限一：已持有一只传说宝可梦'
                if sess.is_depth and hasattr(template, 'family_id') and not families_mod.rare_piece(template):
                    fid = template.family_id
                    base = sum(len(o.sources) for o in p.all_pieces()
                               if getattr(o.piece, 'family_id', None) == fid)
                    stars = sorted((o.piece.star for o in p.all_pieces()
                                    if getattr(o.piece, 'family_id', None) == fid), reverse=True)
                    target = 3 if base < 3 else 9 if base < 9 else None
                    v['star_progress'] = {'owned_copies': base, 'next_star': 2 if target == 3 else 3 if target else None,
                                          'copies_to_next_star': (target - base) if target else 0,
                                          'merges_now': v['owned_copies'] == 2, 'stars': stars}
                if sess.is_depth and v['owned_copies'] == 2:
                    fid = getattr(template, 'family_id', sid)
                    pair = [o for o in p.all_pieces() if getattr(o.piece, 'family_id', None) == fid
                            and o.piece.star == 1][:2]
                    held = [o.item for o in pair if o.item]
                    returning = held[1:] + [o.extra_item for o in pair if getattr(o, 'extra_item', None)]
                    v['merge_note'] = ('买入即升星' + ('；' + '、'.join(items_mod.FINISHED[k]['name'] for k in returning)
                                                     + ' 将回到仓库' if returning else ''))
                if tactics_mod.is_keywords(sess.ruleset):
                    v['keywords'] = arena_session.piece_keyword_view(template, (), sess.ruleset)
                    v['build_card'] = arena_session.build_card_view(template)
                    if tactics_mod.is_routes(sess.ruleset):
                        v['engines'] = arena_session.engine_tags(template)
                    v['family_id'] = getattr(template, 'family_id', None)
                    v['chased'] = v['family_id'] in arena_session.chase_of(p)
                    if plan_top is None:
                        plan_top = [row['id'] for row in arena_session.plans_view(sess)['plans']]
                    v['plan_fit'] = arena_session.shop_plan_fit(sess, template, plan_top)
                v['buyable'] = 'blocked' not in v and p.gold >= v['price']
                v['reason'] = v.get('blocked') or (None if p.gold >= v['price'] else f"金币不足（需要 {v['price']} 金）")
                v['pool_remaining'] = sess.pool.remaining[sid]
                v['pool_total'] = (families_mod.pool_caps(sess.arena_pool) if sess.is_family else arena_mod.pool_caps())[sid]
            if tactics_mod.evolution_choices_enabled(sess.ruleset):
                v['evolution_preview'] = _evolution_preview(sess, shop_index=i)
            shop.append(v)
    comps = [{"key": k, "name": items_mod.COMPONENT_NAMES[k], "n": n}
             for k, n in p.inventory.components.items() if n > 0]
    finished = [{"key": k, "name": items_mod.FINISHED[k]["name"],
                 "effect": _item_effect(k, stat_mode)}
                for k in p.inventory.finished]
    craftable = []
    lucky_capped = items_mod.lucky_egg_count(sess.seats) >= \
        items_mod.LUCKY_EGG_GLOBAL_CAP
    for key, spec in items_mod.catalog(sess.ruleset).items():
        pair = p.inventory.craftable(key)
        if pair is None:
            continue
        if key == "lucky_egg" and lucky_capped:
            continue
        recipe = " + ".join(items_mod.COMPONENT_NAMES[c] for c in pair)
        craftable.append({"key": key, "name": spec["name"],
                          "effect": _item_effect(key, stat_mode), "recipe": recipe})
    xp_next = economy.xp_to_next(p.level)
    if sess.is_arena:
        for row in board_rows:
            for cell in row:
                if cell:
                    _annotate_trait_locks(cell, sess)
        for cell in bench:
            _annotate_trait_locks(cell, sess)
    st = {
        "sid": sess.sid, "seed": sess.seed, "round": sess.round_no, "ruleset": sess.ruleset,
        "phase": sess.phase, "max_rounds": MAX_ROUNDS,
        "you": {"hp": max(0, p.hp), "gold": p.gold, "level": p.level,
                "xp": p.xp, "xp_next": xp_next, "pop": p.pop(),
                "on_board": len(p.grid), "streak": p.streak,
                "alive": p.alive, "rank": p.rank, "combines": p.combines,
                "stone_used": p.stone_used, "bench_cap": sess.bench_capacity,
                "refresh_cost": (arena_session.refresh_cost(p) if sess.is_depth
                                 else economy.REFRESH_COST),
                "shop_locked": p.shop_locked,
                "xp_cost": economy.XP_BUY_COST},
        "weather": {"key": wkey,
                    "zh": weather_mod.WEATHERS[weather]["label"] if weather else "平静" if sess.is_arena else "无",
                    "note": "开场平静 · 战斗内由求雨/晴天改变，双方共享" if sess.is_arena else WEATHER_NOTE[weather]},
        "entry_weather": _entry_weather_view(sess),
        "pacing": ({"starts_at": pacing.DEFAULT_NATURAL_END_POLICY.start_round,
                    "minimum_loss": pacing.DEFAULT_NATURAL_END_POLICY.minimum_loss,
                    "active": sess.round_no >= pacing.DEFAULT_NATURAL_END_POLICY.start_round,
                    "note": f'第{pacing.DEFAULT_NATURAL_END_POLICY.start_round}轮起，败方至少扣{pacing.DEFAULT_NATURAL_END_POLICY.minimum_loss}生命；胜方不掉血，野怪奖励照常。'}
                   if pacing.enabled(sess.ruleset) else None),
        "shop": shop,
        "board": board_rows,
        "bench": bench,
        "synergies": _synergy_view(sess),
        "items": {"components": comps, "finished": finished,
                  "craftable": craftable},
        "techniques": {"inventory": [{**t, "count": p.inventory.techniques[t['id']]}
                                      for t in techniques_mod.catalog(sess.ruleset)
                                      if p.inventory.techniques[t['id']] > 0]},
        "rewards": [{**{key: row[key] for key in ('id', 'round', 'kind', 'status', 'choice', 'closed_reason')},
                     'options': [techniques_mod.view(key, sess.ruleset) for key in row['options']]}
                    for row in sess.rewards if row['seat'] == 0],
        "tactical": copy.deepcopy(sess.tactical[0]),
        "opponent": sess.opp_view,
        "standings": [{"name": e.name, "is_you": e is p,
                       "hp": max(0, e.hp), "level": e.level,
                       "alive": e.alive, "rank": e.rank, "streak": e.streak}
                      for e in sess.seats],
        "log": sess.log[-24:],
        "last_battle": sess.last_battle,
        "battle_history": copy.deepcopy(sess.battle_history),
        "save": {"sequence": getattr(sess, "save_sequence", None),
                 "warning": getattr(sess, "save_warning", None)},
        "expedition": expedition_status(sess),
        "profile_warning": getattr(sess, "profile_warning", None),
        "player_result": ({"rank": p.rank, "round": sess.eliminated_round or sess.round_no,
                           "team": sess.final_team if sess.final_team is not None else
                           [_owned_view(o, sess.ruleset) for o in p.board],
                           "defeat": _defeat_view(sess),
                           **({"new_challenges": [c['name'] for c in metagame_mod.ARENA_CHALLENGES
                                                  if c['id'] in sess.arena_new_challenges]}
                              if sess.is_arena else {})}
                          if not p.alive or sess.phase == "over" else None),
        "stats": {"battles": sess.player_battles,
                  "frames": sess.player_frames_total},
        "type_colors": {t: _hex(c) for t, c in TYPE_COLORS.items()},
    }
    if sess.is_arena:
        from arena_rewards import reward_view, component_choice_view
        def augments_of(seat):
            return [arena_mod.augment_status(sess, seat, a['id'] if isinstance(a, dict) else a)
                    for a in seat.arena_augments_selected]
        st['arena'] = {'version': sess.ruleset, 'shop_slots': sess.shop_slots,
                       'combination_version': 1,
                       'bench_capacity': sess.bench_capacity, 'deployment_rows': sess.grid_rows,
                       'catalog': None if lite else [{**_piece_view(piece, ruleset=sess.ruleset),
                                    'cost': piece.tier,
                                    'pool_remaining': sess.pool.remaining[sid],
                                    'pool_total': (families_mod.pool_caps(sess.arena_pool) if sess.is_family else arena_mod.pool_caps())[sid]}
                                   for sid, piece in sess.templates.items()
                                   if not sess.is_family or sid in families_mod.families_for(sess.arena_pool)],
                       'pool_version': sess.arena_pool,
                       # arena_v4: research is driven by the retired traits, so it is hidden (docs/83).
                       'research': (None if tactics_mod.is_routes(sess.ruleset)
                                    else arena_research.view(sess.arena_research, 0))}
        st['augments'] = {'pending': copy.deepcopy(sess.arena_augments_pending),
                          'selected': augments_of(p)}
        from combination_view import preparation
        st['combinations'] = preparation(sess)
        import arena_bonds
        st['bonds'] = arena_bonds.preparation([o.piece for o in p.board], sess.templates.values())
        if lite:
            st['lite'] = True
            del st['arena']['catalog']
            st['arena']['pool_remaining'] = {str(sid): sess.pool.remaining[sid] for sid in sess.templates
                                             if not sess.is_family
                                             or sid in families_mod.families_for(sess.arena_pool)}
        else:
            from bond_view import catalog_for_templates
            st['arena']['bond_catalog'] = (catalog_for_templates(sess.templates)
                                          if sess.is_family else arena_bonds.catalog())
            import arena_traits
            st['arena']['trait_catalog'] = arena_traits.catalog(
                            include_families=True, species_ids=sess.templates)
        try:
            # The profile only changes when a battle settles: reuse within a prep phase.
            key = (sess.round_no, sess.phase, len(sess.battle_history))
            cached = getattr(sess, '_growth_cache', None)
            if not cached or cached[0] != key:
                sess._growth_cache = cached = (key, _growth_view(sess))
            st['growth'] = copy.deepcopy(cached[1])
        except Exception as exc:
            st['growth'] = {'error': f'档案读取失败：{exc}', 'challenges': [],
                            'augments': [], 'traits': [], 'new_this_run': []}
        st['round_rewards'] = [{**row, 'grants': [reward_view(grant) for grant in row['grants']]}
                               for row in sess.arena_loot if row['seat'] == 0]
        st['component_choices'] = [component_choice_view(row)
                                   for row in sess.arena_component_choices if row['seat'] == 0]
        st['items']['crafting_blocked'] = ['lucky_egg'] if lucky_capped else []
        st['techniques'] = [{**t, 'count': p.inventory.techniques[t['id']], 'eligible': [o.uid for o in p.all_pieces()
                                             if techniques_mod.compatible_species(o.piece.species_id, t['id'], ruleset=sess.ruleset)]}
                            for t in arena_mod.technique_catalog(sess.ruleset)]
        scout_opponent, scout_ghost = _scouting_opponent(sess)
        st['scouting'] = [{'seat': seat.seat, 'name': seat.name, 'human': seat is p,
                           'hp': max(0, seat.hp), 'level': seat.level, 'gold': seat.gold,
                           'alive': seat.alive, 'rank': seat.rank,
                           'current_opponent': seat is scout_opponent,
                           'ghost_opponent': seat is scout_opponent and scout_ghost,
                           'rows': _scouting_rows(sess, seat),
                           'configuration_scope': 'current_deployment',
                           'battle_snapshot': _committed_opponent_snapshot(sess, seat, scout_opponent),
                           'synergies': _synergy_view(sess, seat),
                           'bonds': arena_bonds.preparation([o.piece for o in seat.board]),
                           'board': [_owned_view(o, sess.ruleset) for o in seat.board],
                           'bench': [_owned_view(o, sess.ruleset) for o in seat.bench],
                           'augments': augments_of(seat),
                           'research': (None if tactics_mod.is_routes(sess.ruleset)
                                        else arena_research.view(sess.arena_research, seat.seat)),
                           'recent_reports': copy.deepcopy(list(reversed(
                               sess.scouting_history['seats'][seat.seat]))) if sess.scouting_history else [],
                           'reports_recorded_from': sess.scouting_history['from_round'] if sess.scouting_history else None}
                          for seat in (sess.seats if not lite else [p])]
        for i, standing in enumerate(st['standings']):
            standing['seat'] = i
        alive_order = sorted((seat for seat in sess.seats if seat.alive),
                             key=lambda seat: (-seat.hp, -seat.level, seat.seat))
        for place, seat in enumerate(alive_order, 1):
            st['standings'][seat.seat]['provisional_rank'] = place
        if sess.is_depth:
            st['depth'] = _depth_view(sess)
        if tactics_mod.is_keywords(sess.ruleset):
            st['keywords'] = arena_session.keywords_view(sess, getattr(sess, 'kw_seen', ()))
            st['build_plans'] = arena_session.plans_view(sess)
        # Read-only explanations for the prep moments (docs/62): augment fit,
        # machine learners, skill cards, recipe matrix, equip carriers.
        try:
            import interaction_view
            st['interactions'] = interaction_view.build(sess)
        except Exception as exc:  # the prep screen must stay playable
            st['interactions'] = {'version': 1, 'error': f'{type(exc).__name__}: {exc}'}
    if sess.phase == "over":
        st["over"] = {"ranking": [
            {"name": e.name, "rank": e.rank, "is_you": e is p,
             "hp": max(0, e.hp), "rounds": sess.round_no}
            for e in sorted(sess.seats,
                            key=lambda e: (e.rank is None, e.rank))]}
    return st


def _climate_view(sess):
    import arena_climate
    p = sess.player
    swapped = arena_session.seat_state(p).get('climate_swap') == sess.round_no
    rows = arena_climate.forecast_view(sess.seed, sess.round_no, swapped)
    favoured = []
    now = rows[0]
    for o in p.all_pieces():
        boost, weak = arena_climate.favoured(now['id'], o.piece.types)
        if boost or weak:
            favoured.append({'uid': o.uid, 'boost': boost, 'weak': weak})
    shop = []
    for i, slot in enumerate(p.shop.slots):
        if slot is None:
            continue
        types = getattr(sess.templates.get(slot), 'types', ()) if isinstance(slot, int) else getattr(slot, 'types', ())
        boost, weak = arena_climate.favoured(now['id'], types or ())
        if boost or weak:
            shop.append({'slot': i, 'boost': boost, 'weak': weak})
    return {'forecast': rows, 'swap': {**arena_climate.swap_preview(sess.seed, sess.round_no),
                                       'used': swapped},
            'favoured': favoured, 'shop': shop}


def _depth_view(sess):
    """arena_v2 rules the prep screen needs: terrain, draft, costs, bond breakpoints."""
    import arena_bonds
    p = sess.player
    terrain_key = arena_depth.terrain_for_round(sess.seed, sess.round_no)
    stage_end = ((max(1, sess.round_no) - 1) // 5 + 1) * 5
    next_key = arena_depth.terrain_for_round(sess.seed, stage_end + 1)
    draft = getattr(sess, 'arena_draft', None)
    draft_view = None
    if draft and draft['round'] == sess.round_no:
        order_names = [sess.seats[n].name for n in draft['order']]
        position = draft['order'].index(p.seat) if p.seat in draft['order'] else None
        draft_view = {
            'status': draft['status'], 'round': draft['round'], 'order': order_names,
            'your_position': None if position is None else position + 1,
            'options': [{**{k: o[k] for k in ('index', 'family', 'species', 'name', 'cost')},
                         'reward': arena_rewards_view(o['reward']),
                         'taken_by': (None if o['taken_by'] is None else
                                      '已回收' if o['taken_by'] == -1 else sess.seats[o['taken_by']].name),
                         'taken_by_you': o['taken_by'] == p.seat}
                        for o in draft['options']]}
    counts = {}
    if p.board:
        counts = arena_bonds.count([o.piece for o in p.board])
        core = next((o for o in p.board if getattr(o, 'is_core', False)), None)
        if core is not None:
            for element in core.piece.types:
                if element in counts:
                    counts[element] += 1
        if arena_session.has(p, 'bond_resonance'):
            for element in list(counts):
                if element in arena_bonds.ELEMENT_TIERS:
                    counts[element] += 1
    bond_rules = []
    for element, rule in arena_depth.BOND_RULES.items():
        view = arena_depth.bond_rule_view(element)
        bond_rules.append({**view, 'element': element, 'type_name': arena_bonds.TYPE_NAMES[element],
                           'current': counts.get(element, 0),
                           'active': counts.get(element, 0) >= rule[0]})
    threat_view = _threat_preview(sess)
    if threat_view is not None:
        positioning_view = threat_view.get('positioning')
    elif sess.is_depth and sess.phase == 'prep' and p.alive:
        import arena_positioning
        positioning_view = arena_positioning.bench_only_positioning(
            p.bench,
            {'ruleset': sess.ruleset, 'augments': arena_session.augment_keys(p),
             'order': arena_session.seat_state(p)['order'],
             'bond_rules': [el for el, r in arena_depth.BOND_RULES.items() if counts.get(el, 0) >= r[0]]},
        )
    else:
        positioning_view = None
    return {
        'ruleset': sess.ruleset,
        'climate': _climate_view(sess),
        'terrain': {**arena_depth.terrain_view(terrain_key), 'stage_end': stage_end,
                    'next': arena_depth.terrain_view(next_key)},
        'draft': draft_view,
        'refresh': {'cost': arena_session.refresh_cost(p),
                    'free': arena_session.seat_state(p)['free_refreshes'],
                    'targeted_cost': arena_session.targeted_cost(p),
                    'types': arena_session.type_options(sess)},
        'population_penalty': arena_depth.population_penalty(arena_session.augment_keys(p)),
        'items': {'unequip_cost': arena_session.UNEQUIP_COST,
                  'dismantle_cost': 0 if arena_session.has(p, 'salvage') else arena_session.DISMANTLE_COST,
                  'sell_value': arena_session.ITEM_SELL_VALUE,
                  'stats': {key: arena_depth.item_stats_text(key)
                            for key in items_mod.catalog(sess.ruleset)}},
        'bond_rules': bond_rules,
        'mods': [arena_depth.mod_view(key) for key in arena_depth.MODS],
        'core': next((o.uid for o in p.all_pieces() if getattr(o, 'is_core', False)), None),
        'draft_rounds': list(arena_session.DRAFT_ROUNDS),
        'simulation': ({k: v for k, v in sess.last_simulation.items() if not k.startswith('_')}
                       if (getattr(sess, 'last_simulation', None) or {}).get('round') == sess.round_no else None),
        'simulations_left': arena_session.SIMULATIONS_PER_ROUND - arena_session.seat_state(p)['sims'],
        'order': arena_session.seat_state(p)['order'],
        'orders': [arena_depth.order_view(key) for key in arena_depth.ORDERS],
        'quests': _quest_rows(sess),
        'order_hints': _order_hints(sess),
        'quest_goal': arena_session.QUEST_WINS,
        'threat': threat_view,
        'positioning': positioning_view,
        'xp_gold': (-(-(economy.xp_to_next(p.level) - p.xp) // economy.XP_BUY_AMOUNT) * economy.XP_BUY_COST
                    if economy.xp_to_next(p.level) else None),
        'streak_pve': p.streak >= arena_depth.STREAK_PVE_THRESHOLD,
    }


def arena_rewards_view(grant):
    from arena_rewards import reward_view
    return reward_view(grant)


# ---------------------------------------------------------------- 动作
def _guard_prep(sess) -> None:
    if not sess.player.alive:
        raise DemoError("你已被淘汰，点「下一轮」观战到终局")
    if sess.phase != "prep":
        raise DemoError("当前不是准备阶段")


def act_buy(sess, i: int, evolution='auto'):
    _guard_prep(sess)
    p = sess.player
    if not (0 <= i < sess.shop_slots) or p.shop.slots[i] is None:
        raise DemoError("这个商店格是空的")
    price = p.shop.price(i)
    if p.gold < price:
        raise DemoError(f"金币不足（需要 {price} 金，你有 {p.gold} 金）")
    if sess.is_arena and p.shop.slots[i] in arena_mod.LEGENDARY and \
            arena_mod.holds_legendary(p.all_pieces()):
        raise DemoError("传说限一：卖掉手中的传说精灵后才能再招募")
    choices = tactics_mod.evolution_choices_enabled(sess.ruleset)
    if evolution not in ('auto', 'defer') or (evolution == 'defer' and not choices):
        raise DemoError('当前规则不支持这个进化选择')
    if evolution == 'defer' and (pokedex().next_evolution(p.shop.slots[i]) is None
                               or p.shop.slots[i] in shop_mod.TRADE_EVOLUTIONS):
        raise DemoError('该形态没有普通三合一进化')
    # 池恢复可能使其他待合成的场上棋子落入备战席，每次购买都检查最终容量。
    # 失败购买不改变金币、卡池、棋子或装备。
    board, bench, pool, inventory = copy.deepcopy(
        (p.board, p.bench, sess.pool, p.inventory))
    bench.append(shop_mod.OwnedPiece(p.templates[p.shop.slots[i]], price))
    if evolution == 'auto':
        try_combine(board, bench, pool, sess.templates, inventory, respect_locks=choices)
    if len(bench) > sess.bench_capacity:
        raise DemoError(f"备战席已满（{sess.bench_capacity} 格）：先上场、卖出或购买可立即合成的第三只")
    owned = p.shop.buy(i)
    p.gold -= price
    p.bench.append(owned)
    if choices:
        sess.ensure_unit_ids()
    if evolution == 'defer':
        # A later fourth copy must not consume the pair the player just retained.
        for unit in p.all_pieces():
            if unit.piece.species_id == owned.piece.species_id:
                unit.evolution_locked = True
        logs = ['本形态全部实例暂缓进化；可在棋子菜单明确进化']
    else:
        logs = sess.combine_player()
    msg = f"买入 {owned.piece.name}（-{price} 金）"
    for line in logs:
        msg += f"；{line}"
    return msg


def act_family_evolve(sess, loc, branch):
    _guard_prep(sess)
    if not sess.is_family:
        raise DemoError('当前对局没有家族进化规则')
    sess.ensure_unit_ids()
    selected, _, _ = sess.locate(loc)
    p = selected.piece
    paths = families_mod.FAMILIES[p.family_id][1]
    if p.star != 1 or len(paths) < 2 or branch not in [path[-1] for path in paths]:
        raise DemoError('只能为未进化的分支家族选择路线')
    materials = [selected] + [o for o in sess.player.all_pieces() if o is not selected
                and o.piece.family_id == p.family_id and o.piece.star == 1]
    if len(materials) < 3:
        raise DemoError('需要三只初始形态才能选择进化')
    materials = materials[:3]
    board, bench, inventory = copy.deepcopy((sess.player.board, sess.player.bench, sess.player.inventory))
    ids = {o.uid for o in materials}
    for o in board + bench:
        if o.uid in ids:
            o.piece = copy.copy(o.piece)
            o.piece.branch_id = branch
    families_mod.combine(board, bench, inventory)
    if len(bench) > sess.bench_capacity:
        raise DemoError('请先腾出一个备战位接收进化后的伙伴')
    for o in materials:
        o.piece = copy.copy(o.piece)
        o.piece.branch_id = branch
    return '；'.join(sess.combine_player())


def act_evolution_lock(sess, uid, locked):
    _guard_prep(sess)
    if not tactics_mod.evolution_choices_enabled(sess.ruleset):
        raise DemoError('旧规则不支持暂缓进化')
    owned, _ = sess.locate_uid(uid)
    sid = owned.piece.species_id
    if pokedex().next_evolution(sid) is None or sid in shop_mod.TRADE_EVOLUTIONS:
        raise DemoError('该形态没有普通三合一进化')
    if locked not in ('0', '1'):
        raise DemoError('暂缓状态必须为0或1')
    owned.evolution_locked = locked == '1'
    return ('已暂缓' if owned.evolution_locked else '已解除暂缓') + owned.piece.name + '；本次不触发合成'


def act_evolve(sess, uid):
    _guard_prep(sess)
    if not tactics_mod.evolution_choices_enabled(sess.ruleset):
        raise DemoError('旧规则不支持手动进化')
    plan = _evolution_preview(sess, uid=uid)
    if not plan['auto_allowed']:
        raise DemoError(plan['detail'])
    p = sess.player
    positions = {id(o): pos for pos, o in p.grid.items()}
    board = list(p.board)
    logs = try_combine(board, p.bench, sess.pool, sess.templates, p.inventory,
                       only_species=plan['from_sid'], single=True,
                       selected_uids=plan['source_uids'])
    if len(logs) != 1:
        raise DemoError('进化条件已变化，请重新选择')
    p.grid = {positions[id(o)]: o for o in board}
    p.combines += 1
    return logs[0] + '；只进化一步，产物在备战席'


def act_sell(sess, loc: str):
    _guard_prep(sess)
    p = sess.player
    owned, where, key = sess.locate(loc)
    if owned.item is not None and owned.item != "evo_stone":
        p.inventory.finished.append(owned.item)   # 卖棋自动卸回仓库（无惩罚）
    if owned.technique is not None and not sess.is_arena:
        p.inventory.techniques[owned.technique] += 1
        owned.technique = None
    if sess.is_depth and getattr(owned, 'extra_item', None):
        p.inventory.finished.append(owned.extra_item)
        owned.extra_item = None
    gold = shop_mod.sell_owned(owned, sess.pool)
    if sess.is_depth:
        gold = arena_session.draft_sell_value(p, owned, gold)
    p.gold += gold
    if where == "bench":
        p.bench.remove(owned)
    else:
        del p.grid[key]
    bonus = arena_session.salvage_bonus(sess, p, owned) if sess.is_depth else None
    return f"卖出 {owned.piece.name}（+{gold} 金）" + (
        f"；回收专家获得{items_mod.COMPONENT_NAMES[bonus]}" if bonus else "")


def act_refresh(sess):
    _guard_prep(sess)
    p = sess.player
    cost = arena_session.refresh_cost(p) if sess.is_depth else economy.REFRESH_COST
    if p.gold < cost:
        raise DemoError(f"金币不足（刷新需 {cost} 金）")
    if sess.is_depth:
        arena_session.spend_refresh(p)
    else:
        p.gold -= economy.REFRESH_COST
    p.shop_locked = False
    p.refresh_j += 1
    sess._roll_player_shop(rng_mod.derive(
        sess.seed, sess.round_no, "shop",
        rng_mod.shop_counter(p.seat, p.refresh_j)))
    return "商店已刷新"


def act_refresh_type(sess, element):
    _guard_prep(sess)
    if not sess.is_depth:
        raise DemoError('当前规则不支持定向刷新')
    p = sess.player
    if element not in {row['id'] for row in arena_session.type_options(sess)}:
        raise DemoError('请选择有效的属性')
    cost = arena_session.targeted_cost(p)
    if p.gold < cost:
        raise DemoError(f'金币不足（定向刷新需 {cost} 金）')
    p.gold -= cost
    arena_session.seat_state(p)['targeted'] += 1
    p.shop_locked = False
    p.refresh_j += 1
    arena_session.targeted_roll(sess, p, element, rng_mod.derive(
        sess.seed, sess.round_no, 'shop', rng_mod.shop_counter(p.seat, p.refresh_j)))
    import arena_bonds
    return f'定向刷新：{arena_bonds.TYPE_NAMES[element]}系（-{cost} 金）'


def _committed_matchup(sess):
    """(comp_a, comp_b, battle options) of the player's committed matchup this round."""
    p = sess.player
    comp_a = p.battle_comp()
    if not comp_a:
        raise DemoError('先让宝可梦上场')
    opp = None
    if sess.ghost_seat is p:
        opp = sess.ghost_src
    for a, b in sess.pairs or []:
        if a is p:
            opp = b
        elif b is p:
            opp = a
    r = sess.round_no
    if r % 5 == 0:
        waves = arena_mod.PVE_WAVES
        wave = [make_piece(sid, arena_mod.build_templates()) for sid in waves[min(r // 5 - 1, len(waves) - 1)]]
        comp_b = arena_depth.streak_wave(arena_depth.scale_pve(wave, r), p.streak)
        opp = None
    elif sess.opponent_comp is not None:
        comp_b = list(sess.opponent_comp)
    elif opp is not None:
        comp_b = opp.battle_comp()
    else:
        raise DemoError('本轮没有对手')
    if not comp_b:
        raise DemoError('对手场上没有宝可梦')
    options = sess.battle_options(p, opp)
    options['positions_b'] = arena_mod.positions_for(
        comp_b, 1, options.get('arena_terrain') if opp is not None else None,
        formation_key=(getattr(sess, 'opponent_formation', None) if opp is not None else None),
        side_hint=(r + opp.seat if opp is not None else 0))
    if opp is not None and sess.opponent_learned is not None:
        options.pop('learned_b', None)
        if any(sess.opponent_learned):
            options['learned_b'] = list(sess.opponent_learned)
    return comp_a, comp_b, options


THREAT_WINDOW = 5.


def _threat_preview(sess):
    """Opening threat for the prep UI: each enemy's first target plus 5 s of
    simulated pressure (median of 3 independent seeds) per own unit."""
    p = sess.player
    if not sess.is_depth or sess.phase != 'prep' or not p.alive or not p.board:
        return None
    try:
        comp_a, comp_b, options = _committed_matchup(sess)
    except DemoError:
        return None
    signature = _matchup_signature(sess)
    cached = getattr(sess, '_threat_cache', None)
    if cached and cached[0] == signature:
        return cached[1]
    import random as _random
    import statistics as _stats
    board = p.board
    battle = Battle(copy.deepcopy(comp_a), copy.deepcopy(comp_b), _random.Random('threat'),
                    layout='back', positions_a=p.battle_positions(), **options)
    start = {u.idx: u.pos for u in battle.units}
    battle.fx.emit('battle_start', t=0.0)
    counts, enemies, past_front, enemy_targets = {}, [], 0, {}
    front_row = min(pos[1] for pos in p.battle_positions())  # own rows 3..5; 3 faces the enemy
    for unit in battle.units:
        if unit.team != 1:
            continue
        target = battle._target(unit, 0.0)
        if target is None or target.team != 0:
            continue
        enemy_targets[unit.idx] = target
        uid = board[target.local_idx].uid
        counts[uid] = counts.get(uid, 0) + 1
        if unit.range > 1 and start[target.idx][1] != front_row:
            past_front += 1
        col, row = start[unit.idx]
        enemies.append({'loc': f'g{row},{col}', 'name': unit.piece.name, 'ranged': unit.range > 1,
                        'target_uid': uid, 'target': target.piece.name})
    import arena_positioning
    pos_info = arena_positioning.evaluate_positioning(
        battle, start, board, list(p.bench),
        {'ruleset': sess.ruleset, 'augments': arena_session.augment_keys(p),
         'order': arena_session.seat_state(p)['order']},
        enemy_targets,
    )
    samples = {o.uid: [] for o in board}
    for k in range(3):
        trial = Battle(copy.deepcopy(comp_a), copy.deepcopy(comp_b), _random.Random(f'threat:{k}'),
                       layout='back', positions_a=p.battle_positions(), **options)
        trial.run(until=THREAT_WINDOW)
        for unit in trial.units:
            if unit.team == 0:
                samples[board[unit.local_idx].uid].append(
                    {'taken': unit.damage_taken, 'max_hp': unit.max_hp, 'dead': not unit.alive})
    early = {}
    for uid, rows in samples.items():
        if not rows:
            continue
        taken = int(_stats.median(r['taken'] for r in rows))
        early[uid] = {'taken': taken, 'share': round(taken / max(1, rows[0]['max_hp']), 2),
                      'falls': sum(r['dead'] for r in rows)}
    view = {'counts': counts, 'enemies': enemies, 'early': early, 'window': THREAT_WINDOW,
            'ranged_past_front': past_front, 'sequence': getattr(sess, 'save_sequence', None),
            **pos_info,
            'note': '首个目标为开战瞬间索敌；前 5 秒承伤为 3 次独立模拟的中位数，开战后会转火、溅射，仅供参考。'}
    sess._threat_cache = (signature, view)
    return view


def _last_bond_triggers(sess):
    meta = sess.last_battle or {}
    rows = meta.get('ledger') or []
    return {row['id']: {'triggers': row['triggers'], 'idle': bool(row.get('idle'))}
            for row in rows if row.get('team') == 0 and row.get('source') == 'bond'}


def _quest_rows(sess):
    """Quest progress plus what each breakpoint did in the last battle (or why not)."""
    last = _last_bond_triggers(sess)
    rows = arena_session.quest_view(sess.player)
    for row in rows:
        info = last.get(row['id'])
        row['last_round'] = (sess.last_battle or {}).get('round')
        row['last_triggers'] = info['triggers'] if info else 0
        row['last_reason'] = (None if info and info['triggers'] else
                              '上一战已上场但没有满足触发条件' if info else '上一战未激活该断点')
    return rows


def _order_hints(sess):
    """How much each tactical order can actually do against this round's opponent."""
    p = sess.player
    try:
        _comp_a, comp_b, _options = _committed_matchup(sess)
    except DemoError:
        comp_b = []
    pieces = [entry[0] if isinstance(entry, tuple) else entry for entry in comp_b]
    supports = sum(1 for piece in pieces if getattr(piece, 'role_key', None) == 'support')
    enemy_core = next((piece.name for piece in pieces if getattr(piece, 'is_core', False)), None)
    weakest = min(pieces, key=lambda piece: piece.tier, default=None)
    core_pos = next((pos for pos, o in p.grid.items() if getattr(o, 'is_core', False)), None)
    guards = 0 if core_pos is None else sum(
        1 for pos, o in p.grid.items()
        if abs(pos[0] - core_pos[0]) + abs(pos[1] - core_pos[1]) == 1
        and getattr(o.piece, 'role_key', None) == 'defense')
    return {
        'cut_supply': {'targets': supports,
                       'note': f'对手有 {supports} 名辅助' if supports else '对手没有辅助：本指令无效'},
        'protect_core': {'has_core': core_pos is not None, 'guards': guards,
                         'note': ('需要先指定核心' if core_pos is None else
                                  f'核心护盾 20% · 相邻防守型 {guards} 名可嘲讽' if guards else
                                  '核心旁没有防守型：只有 20% 护盾，没有嘲讽')},
        'focus_fire': {'target': enemy_core or (weakest.name if weakest else None),
                       'note': (f'锁定敌方核心 {enemy_core}' if enemy_core else
                                '敌方没有核心：锁定最大生命最低者' if pieces else '本轮没有对手')},
        'hold': {'note': '前排前 5 秒减伤 25%，后排首动延后 0.6 秒'},
        'blitz': {'note': '全队 +25 能量，前 5 秒受伤 +12%'},
    }


def act_order(sess, key):
    _guard_prep(sess)
    if not sess.is_depth:
        raise DemoError('当前规则没有战术指令')
    try:
        return arena_session.set_order(sess.player, key)
    except ValueError as exc:
        raise DemoError(str(exc)) from exc


def _matchup_signature(sess):
    p = sess.player
    return repr((sess.round_no, [(o.uid, o.piece.species_id, o.piece.star, o.item,
                                  getattr(o, 'extra_item', None), getattr(o, 'is_core', False),
                                  tuple(getattr(o, 'skill_mods', None) or ()), o.technique)
                                 for o in p.board], p.battle_positions(),
                 [(o.uid, o.piece.species_id, o.piece.star, o.item, getattr(o, 'extra_item', None),
                   tuple(getattr(o, 'skill_mods', None) or ()), o.technique)
                  for o in p.bench if o is not None],
                 arena_session.seat_state(p)['order'], arena_session.augment_keys(p)))


def act_simulate(sess):
    """Preview this round's committed matchup on fixed independent seeds.

    The first run of a lineup uses seeds 0..N-1 (so different lineups compare
    on identical luck); repeating it unchanged extends the same sample with
    seeds N..2N-1 instead of returning the same numbers. Never touches the
    session RNG, rewards or the real battle seed.
    """
    _guard_prep(sess)
    if not sess.is_depth:
        raise DemoError('当前规则不支持模拟对战')
    p = sess.player
    state = arena_session.seat_state(p)
    if state['sims'] >= arena_session.SIMULATIONS_PER_ROUND:
        raise DemoError(f'本轮模拟次数已用完（每轮 {arena_session.SIMULATIONS_PER_ROUND} 次）')
    comp_a, comp_b, options = _committed_matchup(sess)
    r = sess.round_no
    signature = _matchup_signature(sess)
    previous = getattr(sess, 'last_simulation', None) or {}
    extend = previous.get('round') == r and previous.get('_signature') == signature
    n = arena_session.SIMULATION_BATTLES
    offset = previous.get('battles', 0) if extend else 0
    import random as _random
    import statistics as _stats
    totals = dict(previous.get('_totals', {})) if extend else {}
    wins, losses, draws = (previous.get('wins', 0), previous.get('losses', 0),
                           previous.get('draws', 0)) if extend else (0, 0, 0)
    survivors = list(previous.get('_survivors', [])) if extend else []
    core_taken = list(previous.get('_core_taken', [])) if extend else []
    core_uid = next((o.uid for o in p.board if getattr(o, 'is_core', False)), None)
    core_local = next((i for i, o in enumerate(p.board) if getattr(o, 'is_core', False)), None)
    ledger = {k: dict(v) for k, v in previous.get('_ledger', {}).items()} if extend else {}
    damage = dict(previous.get('_damage', {})) if extend else {}
    for k in range(offset, offset + n):
        battle = Battle(copy.deepcopy(comp_a), copy.deepcopy(comp_b),
                        _random.Random(f'sim:{sess.seed}:{r}:{k}'), layout='back',
                        positions_a=p.battle_positions(), **options)
        result = battle.run()
        wins += result['winner'] == 0
        losses += result['winner'] == 1
        draws += result['winner'] is None
        survivors.append(result['survivors'][0])
        if core_local is not None:
            core = next(u for u in battle.units if u.team == 0 and u.local_idx == core_local)
            core_taken.append(core.damage_taken)
        for row in _ledger_view(battle):
            if row['team'] == 0:
                entry = ledger.setdefault(row['name'], {'name': row['name'], 'triggers': 0, 'value': 0})
                entry['triggers'] += row['triggers']
                entry['value'] += (row['damage'] + row['heal'] + row['shield'] + row['energy']
                                   + row['estimated'] + row['prevented'])
        for unit in battle.units:
            if unit.team == 0:
                damage[unit.piece.name] = damage.get(unit.piece.name, 0) + unit.damage_dealt
    state['sims'] += 1
    total = offset + n
    rate = wins / total
    # Wilson 80% interval: honest about how little a small sample can say.
    z = 1.2816
    centre = (rate + z * z / (2 * total)) / (1 + z * z / total)
    spread = z * ((rate * (1 - rate) / total + z * z / (4 * total * total)) ** .5) / (1 + z * z / total)
    top = sorted(ledger.values(), key=lambda row: -row['value'])[:4]
    carry = max(damage.items(), key=lambda kv: kv[1]) if damage else None
    opponent = (sess.opp_view or {}).get('name')
    sess.last_simulation = {
        'round': r, 'wins': wins, 'losses': losses, 'draws': draws, 'battles': total,
        'extended': extend, 'opponent': opponent,
        'win_rate': round(rate, 2),
        'win_rate_range': [round(max(0., centre - spread), 2), round(min(1., centre + spread), 2)],
        'median_survivors': _stats.median(survivors) if survivors else 0,
        'core': ({'uid': core_uid, 'avg_damage_taken': int(_stats.mean(core_taken))}
                 if core_taken else None),
        'carry': carry and {'name': carry[0], 'damage': carry[1] // total},
        'ledger': [{**row, 'triggers': round(row['triggers'] / total, 1),
                    'value': row['value'] // total} for row in top],
        'remaining': arena_session.SIMULATIONS_PER_ROUND - state['sims'],
        '_signature': signature, '_totals': totals, '_survivors': survivors,
        '_core_taken': core_taken, '_ledger': ledger, '_damage': damage}
    low, high = sess.last_simulation['win_rate_range']
    return (f'模拟 {total} 场' + ('（同阵容追加样本）' if extend else '') +
            f'：胜 {wins} · 负 {losses}' + (f' · 平 {draws}' if draws else '') +
            f'；胜率约 {round(rate * 100)}%（大致区间 {round(low * 100)}–{round(high * 100)}%）' +
            f'，存活中位数 {sess.last_simulation["median_survivors"]}' +
            (f'；主要输出 {carry[0]}' if carry else ''))


def act_dismantle(sess, key):
    _guard_prep(sess)
    if not sess.is_depth:
        raise DemoError('当前规则不支持拆解装备')
    try:
        return arena_session.dismantle(sess.player, key)
    except ValueError as exc:
        raise DemoError(str(exc)) from exc


def act_climate_swap(sess):
    _guard_prep(sess)
    if not sess.is_depth:
        raise DemoError('当前规则没有天气预报')
    try:
        return arena_session.swap_climate(sess, sess.player)
    except ValueError as exc:
        raise DemoError(str(exc)) from exc


def act_awaken(sess, key, uid='', component=''):
    _guard_prep(sess)
    if not sess.is_depth:
        raise DemoError('当前规则没有装备觉醒')
    owned = sess.locate_uid(uid)[0] if uid else None
    try:
        return arena_session.awaken(sess.player, key, sess.round_no, owned, component or None)
    except ValueError as exc:
        raise DemoError(str(exc)) from exc


def act_sell_item(sess, key):
    _guard_prep(sess)
    if not sess.is_depth:
        raise DemoError('当前规则不支持出售装备')
    try:
        return arena_session.sell_item(sess.player, key)
    except ValueError as exc:
        raise DemoError(str(exc)) from exc


def act_choose_mod(sess, loc, mod):
    _guard_prep(sess)
    if not sess.is_depth:
        raise DemoError('当前规则没有技能强化')
    owned, _where, _key = sess.locate(loc)
    try:
        return arena_session.choose_mod(owned, mod, sess.player, sess.ruleset, sess.seed)
    except ValueError as exc:
        raise DemoError(str(exc)) from exc


def act_core(sess, loc):
    _guard_prep(sess)
    if not sess.is_depth:
        raise DemoError('当前规则没有核心标记')
    owned, where, _key = sess.locate(loc)
    if where != 'grid' and not getattr(owned, 'is_core', False):
        raise DemoError('只能把场上的宝可梦设为核心')
    return arena_session.set_core(sess.player, owned)


def act_draft(sess, index):
    _guard_prep(sess)
    if not sess.is_depth:
        raise DemoError('当前规则没有选秀')
    try:
        return arena_session.claim_draft(sess, index)
    except ValueError as exc:
        raise DemoError(str(exc)) from exc


def act_levelup(sess):
    _guard_prep(sess)
    p = sess.player
    if economy.xp_to_next(p.level) is None:
        raise DemoError("已是满级（Lv7 · 9 人口）")
    if p.gold < economy.XP_BUY_COST:
        raise DemoError(f"金币不足（买经验需 {economy.XP_BUY_COST} 金）")
    lv0 = p.level
    p.level, p.xp, p.gold, _ = economy.buy_xp(p.level, p.xp, p.gold)
    return (f"升级！Lv{lv0} → Lv{p.level}（人口 {p.pop()}）"
            if p.level > lv0 else f"+{economy.XP_BUY_AMOUNT} 经验")


def act_move(sess, frm: str, to: str):
    _guard_prep(sess)
    p = sess.player
    src, src_where, src_key = sess.locate(frm)
    # 解析目标（允许交换：目标有棋子则互换位置）
    try:
        if to.startswith("b"):
            ti = int(to[1:])
            if not (0 <= ti < sess.bench_capacity):
                raise DemoError(f"备战只有 {sess.bench_capacity} 格")
            dst_where, dst_key = "bench", ti
        else:
            m = to[1:].split(",")
            rr, cc = int(m[0]), int(m[1])
            if not (0 <= rr < sess.grid_rows and 0 <= cc < GRID_COLS):
                raise DemoError(f"目标格越界（棋盘 6 列 × {sess.grid_rows} 行）")
            dst_where, dst_key = "grid", (rr, cc)
    except (IndexError, ValueError):
        raise DemoError(f"无法识别的位置 {to!r}")
    dst = (p.bench[dst_key] if dst_where == "bench"
           and dst_key < len(p.bench) else
           p.grid.get(dst_key) if dst_where == "grid" else None)
    if dst is src:
        raise DemoError("原地不动")
    # 人口约束：备战→空战场格 会让上场数 +1
    if src_where == "bench" and dst_where == "grid" and dst is None:
        if len(p.grid) >= p.pop():
            raise DemoError(f"上场人口已满（{p.pop()}）：先升级或撤下棋子")
    # 执行移动/交换
    if src_where == "bench":
        p.bench.remove(src)
    else:
        del p.grid[src_key]
    if dst is not None:
        if dst_where == "bench":
            p.bench.remove(dst)
        else:
            del p.grid[dst_key]
    if dst_where == "bench":
        if dst_key >= len(p.bench):
            p.bench.append(src)
        else:
            p.bench.insert(dst_key, src)
    else:
        p.grid[dst_key] = src
    if dst is not None:
        if src_where == "bench":
            if src_key >= len(p.bench):
                p.bench.append(dst)
            else:
                p.bench.insert(src_key, dst)
        else:
            p.grid[src_key] = dst
    return (f"{src.piece.name} 移动"
            + (f"（与 {dst.piece.name} 交换）" if dst is not None else ""))


def act_craft(sess, key: str):
    _guard_prep(sess)
    p = sess.player
    if key not in items_mod.catalog(sess.ruleset):
        raise DemoError("未知装备")
    pair = p.inventory.craftable(key)
    if pair is None:
        raise DemoError("组件不足，无法合成这件装备")
    if key == "lucky_egg" and items_mod.lucky_egg_count(sess.seats) >= \
            items_mod.LUCKY_EGG_GLOBAL_CAP:
        raise DemoError("幸运蛋已达全场上限（2 件）")
    p.inventory.craft(key, pair)
    recipe = " + ".join(items_mod.COMPONENT_NAMES[c] for c in pair)
    return f"合成 {items_mod.FINISHED[key]['name']}（{recipe}）"


def act_equip(sess, key: str, loc: str):
    _guard_prep(sess)
    p = sess.player
    if key not in p.inventory.finished:
        if key in items_mod.COMPONENT_NAMES:
            raise DemoError(f"{items_mod.COMPONENT_NAMES[key]}是组件，需要先与另一件组件合成成品才能装备")
        raise DemoError("仓库里没有这件装备（先合成）")
    owned, _where, _key = sess.locate(loc)
    if owned.item is not None and sess.is_depth and arena_session.item_slots(owned, p) >= 2 \
            and getattr(owned, 'extra_item', None) is None and key != 'evo_stone':
        p.inventory.finished.remove(key)
        owned.extra_item = key
        sess._last_equip = (owned.uid, key, '1')
        return f"{owned.piece.name} 第二装备位装备了 {items_mod.FINISHED[key]['name']}"
    if owned.item is not None:
        slots = arena_session.item_slots(owned, p) if sess.is_depth else 1
        raise DemoError(f"该棋子装备位已满（每单位 {slots} 格），先卸下再换")
    if key == "evo_stone":
        if p.stone_used:
            raise DemoError("进化石每局只能触发一次通信进化")
        nxt = items_mod.STONE_TARGETS.get(owned.piece.species_id)
        if nxt is None:
            raise DemoError("进化石只能给勇基拉 / 豪力 / 鬼斯通"
                            "（触发通信进化）")
        if sess.pool.remaining.get(nxt, 0) <= 0:
            raise DemoError("共享池里该进化形态已售罄")
        p.inventory.finished.remove("evo_stone")
        owned.item = "evo_stone"
        sess.pool.take(nxt)
        old = owned.piece.name
        owned.piece = make_piece(nxt, sess.templates)
        owned.sources.append(nxt)
        p.stone_used = True
        return f"通信进化！{old} → {owned.piece.name}（进化石不消耗）"
    p.inventory.finished.remove(key)
    owned.item = key
    sess._last_equip = (owned.uid, key, '0')
    return f"{owned.piece.name} 装备了 {items_mod.FINISHED[key]['name']}"


def act_unequip(sess, loc: str, slot='0'):
    _guard_prep(sess)
    p = sess.player
    owned, _where, _key = sess.locate(loc)
    undo = getattr(sess, '_undo_equip', None)
    held = getattr(owned, 'extra_item', None) if slot == '1' else owned.item
    if undo is not None and undo == (owned.uid, held, slot):
        # Undoing the equip made by the previous action is free.
        if slot == '1':
            owned.extra_item = None
        else:
            owned.item = None
        p.inventory.finished.append(held)
        return f"已撤销装备 {items_mod.FINISHED[held]['name']}（不扣金币）"
    if sess.is_depth and slot == '1':
        if not getattr(owned, 'extra_item', None):
            raise DemoError("第二装备位是空的")
        if p.gold < arena_session.UNEQUIP_COST:
            raise DemoError(f"卸下装备需要 {arena_session.UNEQUIP_COST} 金币")
        p.gold -= arena_session.UNEQUIP_COST
        key = owned.extra_item
        owned.extra_item = None
        p.inventory.finished.append(key)
        return f"卸下 {items_mod.FINISHED[key]['name']}（回仓库，-{arena_session.UNEQUIP_COST} 金）"
    if owned.item is None:
        raise DemoError("这个棋子没有装备")
    if sess.is_depth:
        if p.gold < arena_session.UNEQUIP_COST:
            raise DemoError(f"卸下装备需要 {arena_session.UNEQUIP_COST} 金币")
        p.gold -= arena_session.UNEQUIP_COST
    if owned.item == "evo_stone":
        raise DemoError("进化石已触发通信进化，不能卸下")
    p.inventory.finished.append(owned.item)
    key = owned.item
    owned.item = None
    if sess.is_depth and getattr(owned, 'extra_item', None):
        owned.item, owned.extra_item = owned.extra_item, None
    return f"卸下 {items_mod.FINISHED[key]['name']}（回仓库" + (
        f"，-{arena_session.UNEQUIP_COST} 金）" if sess.is_depth else "）")


def act_learn(sess, uid: str, technique: str, replace=False):
    _guard_prep(sess)
    owned, _ = sess.locate_uid(uid)
    try:
        techniques_mod.validate_learning(owned.piece.species_id, technique, ruleset=sess.ruleset)
    except ValueError as exc:
        raise DemoError(str(exc))
    if technique not in techniques_mod.ids_for(sess.ruleset):
        raise DemoError("请选择有效的技能机")
    if owned.technique == technique:
        raise DemoError("该棋子已经学会这个招式")
    if owned.technique and not replace:
        raise DemoError("已有教学招式，请确认替换；旧技能机将返还仓库")
    inv = sess.player.inventory.techniques
    if inv[technique] <= 0:
        raise DemoError("仓库里没有这台技能机")
    inv[technique] -= 1
    if owned.technique:
        inv[owned.technique] += 1
    owned.technique = technique
    sess.refresh_tactics()
    return f"{owned.piece.name} 学会了 {techniques_mod.view(technique)['name']}"


def act_claim_component(sess, reward_id, choice):
    _guard_prep(sess)
    if not sess.is_arena:
        raise DemoError('当前规则没有阶段组件补给')
    reward = next((row for row in sess.arena_component_choices
                   if row['seat'] == 0 and row['id'] == reward_id), None)
    if reward is None:
        raise DemoError('组件补给不存在，请重新选择')
    from arena_rewards import claim_component
    try:
        granted = claim_component(sess.player, reward, choice)
    except ValueError as exc:
        raise DemoError(str(exc)) from exc
    return (f'已领取 {items_mod.COMPONENT_NAMES[choice]}，可在仓库合成装备'
            if granted else '这份组件补给已领取，不会重复入仓')


def act_claim_reward(sess, reward_id, choice):
    _guard_prep(sess)
    if not tactics_mod.enabled(sess.ruleset):
        raise DemoError('当前规则没有待选战术奖励')
    reward = next((row for row in sess.rewards if row['seat'] == 0 and row['id'] == reward_id), None)
    if reward is None:
        raise DemoError('奖励不存在，请重新选择')
    if not isinstance(choice, str) or choice not in (*reward['options'], 'skip'):
        raise DemoError('请选择本次奖励的有效选项')
    if reward['status'] != 'pending':
        if reward['choice'] == choice:
            return '该奖励已处理，不会重复入仓'
        raise DemoError('该奖励已处理，不能更换领取结果')
    if choice == 'skip':
        reward.update(status='closed', choice='skip', closed_reason='skipped')
        return '已放弃本次技能机奖励'
    sess.player.inventory.techniques[choice] += 1
    reward.update(status='claimed', choice=choice)
    return f"已领取 {techniques_mod.view(choice)['name']}，可在仓库选择棋子学习"


def act_set_tactical(sess, kind, uid, target_uid=None):
    _guard_prep(sess)
    if not tactics_mod.enabled(sess.ruleset):
        raise DemoError('当前规则不支持战术配置')
    if not isinstance(uid, str):
        raise DemoError('请选择有效棋子')
    sess.ensure_unit_ids()
    config = copy.deepcopy(sess.tactical[0])
    config[kind] = ({'uid': uid, 'target_uid': target_uid} if kind == 'guard' else {'uid': uid}) if uid else None
    sess.validate_tactical(sess.player, config)
    sess.tactical[0] = config
    label = '护卫' if kind == 'guard' else '天气手'
    return label + ('已设置' if uid else '已关闭')


def _new_session(seed: int, params=None) -> Session:
    from expedition import configure, deploy_starter
    params = params or {}
    tactical = params.get('mode') == 'tactics'
    arena = params.get('mode') == 'arena'
    # New arena runs default to arena_v4; edition=v1 / v2 / v3 still opens the earlier editions.
    arena_ruleset = {'v1': tactics_mod.ARENA_RULESET, 'v2': tactics_mod.ARENA_DEPTH_RULESET,
                     'v3': tactics_mod.ARENA_KEYWORD_RULESET}.get(
        params.get('edition'), tactics_mod.ARENA_ROUTE_RULESET)
    sess = Session(seed, arena_ruleset if arena else tactics_mod.CURRENT_TACTICS_RULESET if tactical else tactics_mod.BASE_RULESET,
                   arena_pool=families_mod.VERSION if arena else families_mod.LEGACY_VERSION)
    if arena:
        # Challenge unlocks are options for the next run: snapshot once here.
        try:
            import metagame
            from expedition import store
            arena_view = metagame.view(store().load())['arena']
            sess.arena_unlocks = {'augments': sorted(arena_view['augment_ids']),
                                  'traits': sorted(arena_view['trait_ids'])}
        except Exception as exc:
            sess.profile_warning = f'档案读取失败，本局挑战解锁暂不生效：{exc}'
    if not arena:
        configure(sess, {**params, 'mode': 'expedition'} if tactical else params)
    sess.begin_round(1)
    if not arena:
        deploy_starter(sess)
    sess.observe()
    if len(SESSIONS) >= MAX_SESSIONS:
        oldest = next(iter(SESSIONS))
        _drop_session(oldest)
    SESSIONS[sess.sid] = sess
    return sess


def _drop_session(sid: str) -> None:
    sess = SESSIONS.pop(sid, None)
    if sess is None:
        return
    directory = ROOT / ".build" / "demo" / sess.sid
    _remove_inactive_render_path(directory, sid)


def _apply_action(params: dict):
    """/api/demo/action 的总入口。返回 (dict, status)；异常全部转 ok=false。"""
    cmd = params.get("cmd", "")
    try:
        with _LOCK:
            if cmd == "new":
                try:
                    seed = int(params["seed"]) if params.get("seed") else secrets.randbits(32)
                except ValueError:
                    raise DemoError("种子必须是整数")
                sess = _new_session(seed, params)
                return {"ok": True, "sid": sess.sid,
                        **({} if params.get("__defer_state") else {"state": state_json(sess)})}
            sid = params.get("sid", "")
            sess = SESSIONS.get(sid)
            if sess is None:
                return {"ok": False, "dead": True,
                        "error": "会话不存在（服务可能已重启），请开新对局"}
            msg = None
            # An equip may be undone for free by the very next action (context-menu undo).
            if cmd not in ("state", "save"):
                sess._undo_equip, sess._last_equip = getattr(sess, '_last_equip', None), None
            if cmd == "state":
                pass
            elif cmd == "save":
                msg = "进度已保存"
            elif cmd == "buy":
                msg = act_buy(sess, int(params.get("i", -1)), params.get('evolution', 'auto'))
            elif cmd == 'family_evolve':
                msg = act_family_evolve(sess, params.get('loc', ''), int(params.get('branch', 0)))
            elif cmd == 'set_evolution_lock':
                msg = act_evolution_lock(sess, params.get('uid', ''), params.get('locked', ''))
            elif cmd == 'evolve':
                msg = act_evolve(sess, params.get('uid', ''))
            elif cmd == "sell":
                msg = act_sell(sess, params.get("loc", ""))
            elif cmd == "refresh":
                msg = act_refresh(sess)
            elif cmd == "lock":
                _guard_prep(sess)
                sess.player.shop_locked = not sess.player.shop_locked
                msg = "商店已锁定：下轮保留，手动刷新解除锁定" if sess.player.shop_locked else "已解除商店锁定"
            elif cmd == "levelup":
                msg = act_levelup(sess)
            elif cmd == "move":
                msg = act_move(sess, params.get("from", ""),
                               params.get("to", ""))
            elif cmd == "bench_to_board":       # move 的语义别名（自测/脚本友好）
                bench_i = params.get("bench", "")
                col = params.get("col", "")
                row = params.get("row", "1")
                msg = act_move(sess, f"b{bench_i}", f"g{row},{col}")
            elif cmd == "craft":
                msg = act_craft(sess, params.get("item", ""))
            elif cmd == "equip":
                msg = act_equip(sess, params.get("item", ""),
                                params.get("loc", ""))
            elif cmd == "unequip":
                msg = act_unequip(sess, params.get("loc", ""), params.get("slot", "0"))
            elif cmd == "refresh_type":
                msg = act_refresh_type(sess, params.get("type", ""))
            elif cmd == "order":
                msg = act_order(sess, params.get("key", ""))
            elif cmd == "simulate":
                msg = act_simulate(sess)
            elif cmd == "dismantle":
                msg = act_dismantle(sess, params.get("item", ""))
            elif cmd == "climate_swap":
                msg = act_climate_swap(sess)
            elif cmd == "awaken":
                msg = act_awaken(sess, params.get("item", ""), params.get("uid", ""),
                                 params.get("component", ""))
            elif cmd == "sell_item":
                msg = act_sell_item(sess, params.get("item", ""))
            elif cmd == "chase":
                try:
                    msg = arena_session.toggle_chase(sess, sess.player, int(params.get("family", -1)))
                except ValueError as exc:
                    raise DemoError(str(exc)) from exc
            elif cmd == "choose_mod":
                msg = act_choose_mod(sess, params.get("loc", ""), params.get("mod", ""))
            elif cmd == "core":
                msg = act_core(sess, params.get("loc", ""))
            elif cmd == "draft":
                try:
                    index = int(params.get("index", -1))
                except ValueError:
                    raise DemoError("无效的选秀选项")
                msg = act_draft(sess, index)
            elif cmd == "trait":
                _guard_prep(sess)
                if not sess.is_arena:
                    raise DemoError('当前规则不支持竞技特性选择')
                if tactics_mod.is_routes(sess.ruleset):
                    raise DemoError('本规则中特性就是专属机制，不能切换；强行、雨盘改由升星路线获得')
                try:
                    msg = arena_mod.set_trait(sess, params.get('loc', ''), params.get('trait', ''))
                except ValueError as exc:
                    raise DemoError(str(exc)) from exc
            elif cmd == "learn":
                if sess.is_arena:
                    _guard_prep(sess)
                    try:
                        msg = arena_mod.learn(sess, params.get('loc', ''), params.get('technique', ''))
                    except ValueError as exc:
                        raise DemoError(str(exc)) from exc
                else:
                    msg = act_learn(sess, params.get("uid", ""), params.get("technique", ""),
                                    replace=params.get("replace") == "1")
            elif cmd == 'claim_augment':
                _guard_prep(sess)
                if not sess.is_arena:
                    raise DemoError('当前规则不支持海克斯强化')
                try:
                    msg = arena_mod.claim_augment(sess, params.get('id', ''), params.get('choice', ''))
                except ValueError as exc:
                    raise DemoError(str(exc)) from exc
            elif cmd == 'reroll_augment':
                _guard_prep(sess)
                if not sess.is_arena:
                    raise DemoError('当前规则不支持海克斯强化')
                try:
                    msg = arena_mod.reroll_augment(sess, params.get('id', ''))
                except ValueError as exc:
                    raise DemoError(str(exc)) from exc
            elif cmd == 'claim_reward':
                msg = act_claim_reward(sess, params.get('reward_id', ''), params.get('choice', ''))
            elif cmd == 'claim_component':
                msg = act_claim_component(sess, params.get('reward_id', ''), params.get('choice', ''))
            elif cmd == 'set_guard':
                msg = act_set_tactical(sess, 'guard', params.get('uid', ''), params.get('target_uid', ''))
            elif cmd == 'set_weather':
                msg = act_set_tactical(sess, 'weather', params.get('uid', ''))
            elif cmd == "end_prep":
                sess.render_preference = params.get("renderer") if params.get("renderer") in ("script", "png") else None
                sess.end_prep()
                msg = "战斗结算完成"
            elif cmd == "finish":
                sess.finish_spectating()
                msg = "观战结束，最终排名已生成"
            elif cmd == "next":
                if params.get("renderer") in ("script", "png"):
                    sess.render_preference = params["renderer"]
                if sess.phase == "prep" and not sess.player.alive:
                    sess.end_prep()   # 淘汰后观战快进：跳过准备直接结算本轮
                if sess.phase == "battle":
                    sess.next_round()
                    msg = f"进入第 {sess.round_no} 轮准备阶段"
                else:
                    msg = "对局已结束"
            else:
                return {"ok": False, "error": f"未知动作 {cmd!r}"}
            if cmd != 'state':
                invalidated = sess.refresh_tactics()
                if invalidated:
                    msg = '；'.join(([msg] if msg else []) + invalidated)
            # api_action rebuilds the state after saving (new sequence); skip the duplicate here.
            out = {"ok": True} if params.get("__defer_state") else \
                {"ok": True, "state": state_json(sess, lite=params.get("lite") == "1")}
            if msg:
                out["msg"] = msg
            return out
    except DemoError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 —— Demo 的 500 屏蔽层
        return {"ok": False, "error": f"内部错误：{exc!r}"}


SAVE_ROOT = Path(os.environ.get("POKETACTICS_SAVE_DIR", str(ROOT / ".build" / "saves")))


_SAVE_STORES = {}


def _save_store(sid):
    """One SaveStore per (root, slot): it remembers which bytes it already verified."""
    if not re.fullmatch(r"[a-f0-9]{12}", sid or ""):
        raise ValueError("无效的存档编号")
    key = (str(SAVE_ROOT), sid)
    store = _SAVE_STORES.get(key)
    if store is None:
        from esp32_runtime import SaveStore, FileBackend
        from session_save import SessionCodec
        if len(_SAVE_STORES) >= 64:
            _SAVE_STORES.pop(next(iter(_SAVE_STORES)))
        store = _SAVE_STORES[key] = SaveStore(FileBackend(SAVE_ROOT), SessionCodec(), namespace="poketactics",
                                              slot=sid, max_bytes=512 * 1024)
    return store


def _publish_loaded(loaded, sid):
    session = loaded.state
    session.sid, session.save_sequence = sid, loaded.sequence
    if loaded.recovered:
        session.save_warning = "最新存档损坏，已恢复上一份有效进度"
    if len(SESSIONS) >= MAX_SESSIONS and sid not in SESSIONS:
        _drop_session(next(iter(SESSIONS)))
    SESSIONS[sid] = session
    sync_profile(session)
    return {"ok": True, "sid": sid, "state": state_json(session),
            "msg": "进度已恢复，不会重复结算收入或奖励"}


def api_action(params: dict):
    """Persist before publishing successful actions; failed writes roll back memory."""
    with _LOCK:
        sid, cmd = params.get("sid", ""), params.get("cmd", "")
        before = copy.deepcopy(SESSIONS.get(sid)) if cmd not in ("state", "resume") else None
        try:
            if "expected_sequence" in params and cmd not in ("state", "resume", "new"):
                current = SESSIONS.get(sid)
                if current is None or str(getattr(current, "save_sequence", None)) != str(params["expected_sequence"]):
                    return {"ok": False, "error": "进度已在其他页面更新，请重新选择操作"}
            if getattr(SESSIONS.get(sid), "save_blocked", False) and cmd not in ("state", "resume", "new"):
                return {"ok": False, "error": "上次保存结果尚未确认，请先点继续存档重新读取"}
            if cmd == "resume":
                return _publish_loaded(_save_store(sid).load(), sid)
            if cmd == "restore_checkpoint":
                store = _save_store(sid)
                raw = store.export_checkpoint()
                checkpoint = {"checkpoint_state": SESSIONS[sid]} if sid in SESSIONS else {}
                loaded = store.import_backup(raw, **checkpoint)
                return _publish_loaded(loaded, sid)
            result = _apply_action({**params, "__defer_state": cmd != "state"})
            if not result.get("ok"):
                if before is not None:
                    SESSIONS[sid] = before
                return result
            if cmd != "state":
                sid = result.get("sid", sid)
                session = SESSIONS[sid]
                session.observe()
                info = _save_store(sid).save(session)
                session.save_sequence = info.sequence
                sync_profile(session)
                result["state"] = state_json(session, lite=params.get("lite") == "1")
            elif sid in SESSIONS and not getattr(SESSIONS[sid], "save_blocked", False):
                sync_profile(SESSIONS[sid])
                result["state"] = state_json(SESSIONS[sid])
            return result
        except Exception as exc:
            if getattr(exc, "commit_uncertain", False):
                # Rename succeeded but durable commit could not be confirmed. Do not
                # promise rollback or allow a stale in-memory state to overwrite disk.
                if sid in SESSIONS:
                    SESSIONS[sid].save_blocked = True
                return {"ok": False, "recovery_sid": sid,
                        "error": "保存提交状态未确认，请点继续存档核对磁盘进度；当前已暂停操作"}
            if cmd == "new":
                if sid in SESSIONS:
                    _drop_session(sid)
            elif before is not None:
                SESSIONS[sid] = before
            return {"ok": False, "error": f"存档操作未完成，进度未覆盖：{exc}"}


def backup_bytes(sid, checkpoint=False):
    with _LOCK:
        store = _save_store(sid)
        return store.export_checkpoint() if checkpoint else store.export_backup()


def import_backup(raw, sid=None, inspect_only=False):
    """Untrusted file bytes go through the same runtime and game codec as boot."""
    with _LOCK:
        try:
            target = sid or uuid.uuid4().hex[:12]
            store = _save_store(target)
            if inspect_only:
                loaded = store.inspect_backup(raw)
                session = loaded.state
                return {"ok": True, "preview": {"round": session.round_no,
                        "phase": session.phase, "hp": max(0, session.player.hp),
                        "gold": session.player.gold, "seed": session.seed,
                        "warning": getattr(session, "save_warning", None)}}
            checkpoint = {"checkpoint_state": SESSIONS[target]} if target in SESSIONS else {}
            loaded = store.import_backup(raw, **checkpoint)
            return _publish_loaded(loaded, target)
        except Exception as exc:
            if getattr(exc, "commit_uncertain", False):
                if target in SESSIONS:
                    SESSIONS[target].save_blocked = True
                return {"ok": False, "recovery_sid": target,
                        "error": "导入提交状态未确认，请点继续存档核对；导入前检查点仍可恢复"}
            return {"ok": False, "error": f"备份未导入，当前进度保持不变：{exc}"}


# ---------------------------------------------------------------- /demo 页面
DEMO_HTML = r"""<!doctype html><html lang="zh-CN">
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>宝可梦自走棋 · Web Demo</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f2efe5;color:#29302b;font:14px/1.6 ui-monospace,"PingFang SC",monospace}
main{max-width:1180px;margin:auto;padding:16px}
header{display:flex;align-items:center;gap:12px;border-bottom:2px solid #29302b;padding-bottom:10px;margin-bottom:12px;flex-wrap:wrap}
h1{font-size:19px;margin:0}a{color:#355c3d}
button{font:inherit;color:inherit;background:#fffdf5;border:1px solid #899081;border-radius:4px;padding:7px 12px;cursor:pointer;min-height:36px}
button:hover{background:#e2e8d8}button.primary{background:#355c3d;color:#fff;border-color:#355c3d}
button.primary:hover{background:#28452f}button:disabled{opacity:.45;cursor:default}
input,select{font:inherit;color:inherit;background:#fffdf5;border:1px solid #899081;border-radius:4px;padding:6px 8px}
.muted{color:#8b938a;font-size:12px}
/* HUD */
#hud{display:flex;gap:10px;flex-wrap:wrap;align-items:center;background:#fffdf5;border:1px solid #899081;border-radius:6px;padding:8px 12px;margin-bottom:10px}
#hud b{font-size:16px}
.hudchip{display:flex;gap:6px;align-items:center;padding:2px 10px;border-right:1px dashed #b9b3a0}
.hudchip:last-child{border-right:none}
/* 布局 */
.cols{display:grid;grid-template-columns:minmax(430px,1fr) 330px;gap:14px;align-items:start}
@media(max-width:900px){.cols{grid-template-columns:1fr}}
.panel{background:#fffdf5;border:1px solid #899081;border-radius:6px;padding:10px;margin-bottom:10px}
.panel h3{margin:0 0 8px;font-size:14px;border-bottom:1px solid #d8d2bf;padding-bottom:6px}
/* 棋盘 */
.rowtag{font-size:12px;color:#555e54;margin:4px 2px}
.grid{display:grid;grid-template-columns:repeat(6,64px);gap:4px;justify-content:center}
.cell{position:relative;width:64px;height:58px;border-radius:5px;background:#e9e4d3;border:1px solid #b9b3a0;display:flex;align-items:flex-end;justify-content:center;cursor:default}
.cell.ally{background:#c3cdb9;border-color:#93a186}
.cell.enemy{background:#d9cba6;border-color:#b3a67e}
.cell.bench{background:#e6e0cf;border-style:dashed}
.cell.ebench{background:#e6e0cf;border-style:dashed;opacity:.55}
.cell.empty-ally{cursor:pointer}
.cell img{width:50px;height:50px;image-rendering:pixelated;object-fit:contain;position:relative;z-index:2;pointer-events:none}
.cell .ring{position:absolute;left:8px;right:8px;bottom:2px;height:7px;border:2px solid #29302b;border-radius:4px;z-index:1;pointer-events:none}
.cell .cnt{position:absolute;top:1px;right:3px;font-size:11px;color:#fff;background:#355c3d;border-radius:3px;padding:0 3px;z-index:3}
.cell .eq{position:absolute;top:1px;left:3px;font-size:10px;text-decoration:none;color:#5a4a00;background:radial-gradient(circle,#ffd040,#c99b4a);border-radius:50%;width:16px;height:16px;line-height:16px;text-align:center;z-index:3;font-style:normal}
.cell .rng{position:absolute;bottom:2px;right:2px;font-size:10px;font-style:normal;color:#fff;border-radius:3px;padding:0 3px;line-height:14px;z-index:3}
.cell .rng.near{background:#8a4a2f}.cell .rng.far{background:#2f5a8a}
#warnfight{display:none;color:#fff;background:#8a2f27;border-radius:4px;padding:6px 10px;font-size:12px;animation:blink 1.2s infinite}
@keyframes blink{50%{opacity:.55}}
.cell.has-item{box-shadow:0 0 0 2px #e0a010 inset}
.cell.sel{outline:3px solid #355c3d;outline-offset:1px;z-index:5}
.cell.pickme{outline:3px dashed #c99b4a;outline-offset:1px}
.midline{display:flex;align-items:center;gap:8px;color:#555e54;font-size:12px;margin:6px 0}
.midline:before,.midline:after{content:"";flex:1;border-top:2px dashed #899081}
#info{min-height:56px;background:#fffdf5;border:1px solid #899081;border-radius:6px;padding:8px 10px;margin-top:10px;font-size:13px}
#info .btns{margin-top:6px;display:flex;gap:8px;flex-wrap:wrap}
#info button{min-height:30px;padding:4px 10px}
/* 商店 */
#shop{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:10px}
.shopcell{background:#fffdf5;border:1px solid #899081;border-radius:6px;padding:6px;cursor:pointer;text-align:center}
.shopcell:hover{background:#e2e8d8}
.shopcell img{width:56px;height:56px;image-rendering:pixelated;object-fit:contain}
.shopcell .nm{font-size:12px}
.shopcell .pr{font-size:12px;color:#8a5a17}
.shopcell.off{opacity:.4;cursor:default}
#actions{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
#actions button{flex:1;min-width:96px}
/* 侧栏 */
.syrow{display:flex;align-items:center;gap:6px;padding:3px 4px;border-radius:3px;font-size:12px}
.syrow.on{background:#e5efe0}
.syrow .dot{width:10px;height:10px;border-radius:3px;flex:none}
.syrow .cnt2{margin-left:auto;color:#555e54}
.itrow{display:flex;align-items:center;gap:6px;font-size:12px;padding:3px 2px;flex-wrap:wrap}
.itrow button{min-height:26px;padding:2px 8px;font-size:12px}
.itchip{border:1px solid #c99b4a;background:#f7ecd2;border-radius:4px;padding:2px 8px;cursor:pointer;font-size:12px}
.itchip.on{outline:2px solid #c99b4a}
.strow{display:flex;gap:8px;align-items:center;font-size:12px;padding:2px 4px}
.strow .hpbar{flex:1;height:8px;background:#e6e0cf;border-radius:3px;overflow:hidden}
.strow .hpbar i{display:block;height:100%;background:#7fa383}
.strow.dead{opacity:.5;text-decoration:line-through}
#log{font-size:12px;max-height:180px;overflow-y:auto;line-height:1.5}
/* 战斗浮层 */
#overlay{position:fixed;inset:0;background:rgba(23,29,39,.82);display:none;align-items:center;justify-content:center;z-index:50;padding:12px}
#overlay.show{display:flex}
.bwrap{display:flex;gap:14px;align-items:flex-start;flex-wrap:wrap;justify-content:center;max-height:96vh}
.bstage{background:#171d27;border:2px solid #899081;border-radius:10px;padding:12px}
canvas{display:block;width:480px;max-width:92vw;image-rendering:pixelated;background:#171d27;border-radius:4px}
.bctl{display:flex;gap:6px;margin-top:8px;flex-wrap:wrap;justify-content:center}
.bctl button{min-height:32px;padding:4px 10px;background:#fffdf5}
.bside{width:min(360px,92vw);max-height:92vh;overflow-y:auto}
.bside .panel{margin-bottom:10px}
#evlist{font-size:12px;max-height:300px;overflow-y:auto}
#evlist div{padding:1px 6px;border-radius:3px;color:#8b938a}
#evlist div.past{color:#3d453f}
#evlist div.now{background:#e5efe0;color:#28432c;font-weight:600}
#battle-report{font-size:13px;line-height:1.7}
.rank1{color:#8a5a17;font-weight:700}
/* toast */
#toast{position:fixed;left:50%;bottom:26px;transform:translateX(-50%);background:#292c35;color:#f2e8c9;padding:10px 18px;border-radius:6px;opacity:0;transition:opacity .25s;pointer-events:none;z-index:99;max-width:80vw;font-size:13px}
#toast.show{opacity:.96}
#toast.err{background:#8a2f27;color:#fff}
</style><link rel="stylesheet" href="/tools/acceptance/ui_theme.css"></head><body data-page="demo"><main>
<header>
<h1>宝可梦自走棋 · 战术棋盘</h1>
<span class="muted">招募伙伴，搭配羁绊，排出你的上场阵容。</span>
<span style="flex:1"></span>
<input id="seedin" type="number" placeholder="随机种子" style="width:110px" title="留空随机；填整数可复现对局">
<button class="primary" onclick="newGame()">开新经典对局</button>
<a href="/expedition">远征手册 · 挑战 / 主搭档</a>
<a id="device-link" href="/device">三键设备试玩</a>
<a href="/" class="muted">← 验收后台</a>
</header>
<details class="save-tools"><summary>存档与备份 · 每次成功操作后自动保存</summary><div class="panel">
  <button onclick="api('save')">保存进度</button>
  <button onclick="resumeGame()">继续存档</button>
  <button onclick="downloadBackup()">下载备份</button>
  <label>导入备份 <input id="backup-file" type="file" accept=".ptsave,application/json" onchange="inspectBackup(this.files[0])" style="max-width:230px"></label>
  <button onclick="api('restore_checkpoint')">恢复导入前进度</button>
  <p id="save-status" class="muted">每次操作成功后自动保存到本机服务；下载备份可另行保管。</p>
  <div id="import-preview" hidden><p id="import-info"></p><button class="primary" onclick="confirmImport()">确认导入并保留当前进度备份</button><button onclick="cancelImport()">取消导入</button></div>
</div>
</details>
<div id="expedition-status" class="panel" hidden></div>
<div id="hud" class="muted">加载中…</div>
<div class="cols">
<section>
  <div id="arena"></div>
  <div id="info" class="muted">点击商店买入 → 点击棋子 → 点击目标格摆位。3 只同种自动进化！</div>
  <div id="shop"></div>
  <div id="actions">
    <button id="btn-refresh" onclick="api('refresh')">刷新（2 金）</button>
    <button id="btn-lock" onclick="api('lock')">锁定商店</button>
    <button id="btn-xp" onclick="api('levelup')">买经验（4 金 +4XP）</button>
    <button id="btn-fill" onclick="fillBoard()">一键上场</button>
    <button id="btn-auto" onclick="toggleAuto()">▶ 自动试玩</button>
    <button id="btn-fight" class="primary" onclick="endPrep()">开战 ▶</button>
    <span id="warnfight">⚠ 上场为空</span>
  </div>
  <div id="confirm-empty" class="panel" hidden>
    <p>上场为空，开战会直接判负掉血。可以先买棋上场，也可以继续空场战斗。</p>
    <button onclick="endPrep(true)">确认空场开战</button>
    <button onclick="document.getElementById('confirm-empty').hidden=true">返回布阵</button>
  </div>
  <div id="result-panel" class="panel" hidden aria-live="polite"></div>
  <div id="spectate-actions" hidden>
    <button onclick="nextRound()">观战下一轮</button>
    <button class="primary" onclick="api('finish')">快进至最终排名</button>
  </div>
  <div id="round-actions" hidden>
    <button onclick="openBattle()">查看本轮结算</button>
    <button id="btn-resume-next" class="primary" onclick="nextRound()">进入下一轮</button>
  </div>
  <p class="muted" id="tips">准备阶段不限时；开战后自动战斗。败方掉血 = 2 + 对方存活棋子 × 阶段系数；每 5 轮野怪轮掉装备组件。HP 归零淘汰，活到最后就是冠军。</p>
</section>
<aside>
  <div class="panel"><h3>羁绊（按上场阵容）</h3><div id="syn" class="muted">—</div></div>
  <div class="panel"><h3>装备仓库</h3><div id="items" class="muted">—</div></div>
  <div class="panel"><h3>场上局势</h3><div id="standings"></div></div>
  <div class="panel"><h3>战报</h3><div id="log" class="muted">—</div></div>
</aside>
</div>
</main>
<div id="overlay"><div class="bwrap">
  <div class="bstage">
    <canvas id="cv" width="240" height="320"></canvas>
    <div class="bctl">
      <button onclick="btoggle()" id="bplay">▶ 播放</button>
      <select id="bspeed" onchange="bspeed()"><option value="1" selected>1x</option><option value="2">2x</option><option value="4">4x</option></select>
      <button onclick="breplay()">↻ 重播</button>
      <button onclick="bskip()">跳过 ⏭</button>
    </div>
    <p class="muted" id="bstatus" style="text-align:center;color:#b9b3a0;margin:6px 0 0"></p>
  </div>
  <div class="bside">
    <div class="panel"><h3 id="bhead">战斗</h3><div id="battle-report"></div>
      <div style="margin-top:10px"><button class="primary" style="width:100%" onclick="nextRound()" id="btn-next">下一轮 ▶</button></div>
    </div>
    <div class="panel"><h3>事件流（与画面逐条对照）</h3><div id="evlist"></div></div>
  </div>
</div></div>
<div id="toast"></div>
<script>
let S=null, sid="", selLoc=null, equipKey=null;
const $=id=>document.getElementById(id);
const escapeText=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function rememberSlot(){try{localStorage.setItem('poketactics.slot',sid);}catch(e){$('save-status').textContent='浏览器无法记住存档编号，请下载备份';}}
function savedSlot(){try{return localStorage.getItem('poketactics.slot')||'';}catch(e){return '';}}
function receiveState(j){if(j.ok&&j.state){sid=j.sid||j.state.sid;rememberSlot();S=j.state;render();}}
function rememberRecovery(j){if(j.recovery_sid){sid=j.recovery_sid;rememberSlot();$('save-status').textContent=j.error;}}
function toast(t,err){const el=$('toast');el.textContent=t;el.className='show'+(err?' err':'');clearTimeout(el._t);el._t=setTimeout(()=>el.className='',2600);}
async function api(cmd,params={}){
  const q=new URLSearchParams({cmd,sid,...params});
  const r=await fetch('/api/demo/action?'+q.toString());
  const j=await r.json();
  rememberRecovery(j);
  if(!j.ok&&j.error){toast(j.error,true);if(j.dead){sid='';}}
  receiveState(j);
  if(j.msg)toast(j.msg);
  return j;
}
function newGame(){autoStop();closeBattle();selLoc=equipKey=null;api('new',{seed:$('seedin').value}).then(j=>{if(j.ok)toast('对局开始 · 种子 '+S.seed+'：先买几只棋子上场吧');});}
async function resumeGame(){autoStop();closeBattle();selLoc=equipKey=null;const slot=sid||savedSlot();if(!slot){toast('没有记录到存档编号，可导入备份或开新局',true);return;}const j=await api('resume',{sid:slot});if(!j.ok)$('save-status').textContent=j.error;}
function downloadBackup(){if(!sid){toast('请先继续存档或开新局',true);return;}const link=document.createElement('a');link.href='/api/demo/backup?sid='+encodeURIComponent(sid);link.download='PokeTactics.ptsave';link.click();}
let pendingBackup=null;
function cancelImport(){pendingBackup=null;$('import-preview').hidden=true;$('backup-file').value='';}
async function backupRequest(path,raw){const response=await fetch(path+'?sid='+encodeURIComponent(sid),{method:'POST',headers:{'Content-Type':'application/json','X-PokeTactics-Import':'1'},body:raw});return response.json();}
async function inspectBackup(file){
  if(!file)return;autoStop();closeBattle();
  if(file.size>512*1024){toast('备份文件超过512KB',true);cancelImport();return;}
  try{const raw=await file.text();const j=await backupRequest('/api/demo/import/inspect',raw);if(!j.ok){toast(j.error,true);cancelImport();return;}
    pendingBackup=raw;$('import-preview').hidden=false;const p=j.preview;
    $('import-info').textContent=`备份为第 ${p.round} 轮，${p.hp} HP / ${p.gold} 金。导入前会保留当前进度，可通过“恢复导入前进度”找回。${p.warning||''}`;
  }catch(e){toast('备份读取失败：'+e.message,true);cancelImport();}
}
async function confirmImport(){if(!pendingBackup)return;try{const j=await backupRequest('/api/demo/import',pendingBackup);rememberRecovery(j);if(j.ok){selLoc=equipKey=null;receiveState(j);cancelImport();toast(j.msg);}else toast(j.error,true);}catch(e){toast('导入失败：'+e.message,true);}}
/* ---------- 渲染 ---------- */
function pieceCell(v,loc,cls){
  /* 空格子也带 data-loc（仅我方格）——2026-09-14 E2E 发现的 UI 级根因：
     空格无 data-loc 则点击委托命中不了，玩家没有任何途径把棋子放上场
     （只能空场开战 → 无帧 → 播放器黑屏）。敌方格保持不可点。 */
  if(!v)return `<div class="cell ${cls}"${(cls.includes('ally')||cls.includes('bench'))&&loc?` data-loc="${loc}"`:''}></div>`;
  const sel=(selLoc===loc)?' sel':'';
  const pick=(equipKey&&(cls.includes('ally')||cls.includes('bench')))?' pickme':'';
  return `<div class="cell ${cls}${sel}${pick}${v.item?' has-item':''}" data-loc="${loc}" title="${v.name} ${v.tier}费 ${v.types.join('/')} ${v.ranged?'远程':'近战'} 招式:${v.move}${v.item?' 装备:'+v.item_name:''}">
    <img loading="lazy" src="/demo/sprite/${v.sid}.png" draggable="false">
    <i class="ring" style="border-color:${v.colors[0]}"></i>
    <i class="rng ${v.ranged?'far':'near'}" title="射程 ${v.range} 格">${v.ranged?'远':'近'}</i>
    ${v.copies>=2?`<b class="cnt">×${Math.min(v.copies,3)}</b>`:''}
    ${v.item?'<i class="eq">装</i>':''}</div>`;
}
function render(){
  if(!S)return;
  $('device-link').href='/device?sid='+encodeURIComponent(S.sid);
  const y=S.you;
  const ex=S.expedition; $('expedition-status').hidden=!ex;
  if(ex)$('expedition-status').textContent='主搭档 '+ex.partner+' · '+ex.trait+'｜'+(ex.active?'当前伙伴：'+ex.active:'尚未上场，特性未激活')+'。'+ex.description+(ex.technique?' 学习 '+ex.technique.name+'：'+ex.technique.description:'');
  $('save-status').textContent=(S.profile_warning||'')+(S.save?.sequence?'已保存 · 第 '+S.save.sequence+' 次提交。':'')+(S.save?.warning||'每次操作自动保存；服务重启后可继续。');
  /* HUD */
  const w=S.weather;
  $('hud').innerHTML=[
    `<span class="hudchip">❤ HP <b>${y.hp}</b></span>`,
    `<span class="hudchip">🪙 <b>${y.gold}</b> 金</span>`,
    `<span class="hudchip">Lv${y.level} <span class="muted">(${y.xp}/${y.xp_next??'满'})</span> 人口 <b>${y.on_board}/${y.pop}</b></span>`,
    `<span class="hudchip">第 <b>${S.round}</b>/${S.max_rounds} 轮</span>`,
    `<span class="hudchip">${w.zh==='无'?'🌤':w.key==='sun'?'☀️':w.key==='rain'?'🌧️':w.key==='sand'?'🌪️':w.key==='hail'?'❄️':'🌤'} ${w.zh}<span class="muted">（${w.note}）</span></span>`,
    S.entry_weather?`<span class="hudchip">${S.entry_weather.note}</span>`:'',
    y.streak?`<span class="hudchip">${y.streak>0?'🔥 连胜':'💤 连败'} <b>${Math.abs(y.streak)}</b></span>`:'',
    `<span class="hudchip muted">${S.phase==='prep'?'准备阶段（不限时）':S.phase==='battle'?'结算阶段':'终局'}</span>`,
    y.alive?'':`<span class="hudchip" style="color:#8a2f27">已淘汰（第 ${y.rank} 名）</span>`
  ].join('');
  /* 棋盘 */
  const ov=S.opponent;
  let ar=`<div class="rowtag">敌方备战（${ov?ov.name:'—'} 的快照）</div>`;
  ar+=`<div class="grid">${(ov?ov.bench:[]).concat(Array(6).fill(null)).slice(0,6).map(v=>pieceCell(v,'','ebench')).join('')}</div>`;
  const erows=ov?ov.rows:[[],[]];
  ar+=`<div class="grid">${(erows[0]||[]).concat(Array(6).fill(null)).slice(0,6).map(v=>pieceCell(v,'','enemy')).join('')}</div>`;
  ar+=`<div class="grid">${(erows[1]||[]).concat(Array(6).fill(null)).slice(0,6).map(v=>pieceCell(v,'','enemy')).join('')}</div>`;
  ar+=`<div class="midline">战 场 中 线</div>`;
  ar+=`<div class="grid">${S.board[0].map((v,c)=>pieceCell(v,`g0,${c}`,'ally empty-ally')).join('')}</div>`;
  ar+=`<div class="grid">${S.board[1].map((v,c)=>pieceCell(v,`g1,${c}`,'ally empty-ally')).join('')}</div>`;
  ar+=`<div class="rowtag">我方备战（${S.bench.length}/${y.bench_cap}）</div>`;
  ar+=`<div class="grid">${Array(6).fill(null).map((_,i)=>pieceCell(S.bench[i]||null,`b${i}`,'bench empty-ally')).join('')}</div>`;
  $('arena').innerHTML=ar;
  /* 选中信息 */
  renderInfo();
  /* 商店 */
  const canBuy=S.phase==='prep'&&y.alive;
  $('confirm-empty').hidden=true;
  $('shop').innerHTML=S.shop.map((v,i)=>v?`<div class="shopcell ${canBuy?'':'off'}" data-shop="${i}" title="${v.types.join('/')} ${v.ranged?'远程':'近战'} · ${v.move}">
    <img loading="lazy" src="/demo/sprite/${v.sid}.png"><div class="nm">${v.name}</div><div class="pr">🪙${v.price} · ${v.tier}费 · <b style="color:${v.ranged?'#2f5a8a':'#8a4a2f'}">${v.ranged?'远程':'近战'}</b></div><div class="muted">${v.skill_name} · 射程${v.range}</div></div>`:
    `<div class="shopcell off"><div class="nm muted">空</div></div>`).join('');
  $('btn-refresh').disabled=$('btn-xp').disabled=$('btn-fight').disabled=$('btn-lock').disabled=!canBuy;
  $('btn-lock').textContent=y.shop_locked?'🔒 已锁定（点击解锁）':'锁定商店';
  $('btn-fight').style.display=(S.phase==='prep')?'':'none';
  $('spectate-actions').hidden=y.alive||S.phase==='over';
  $('round-actions').hidden=S.phase!=='battle';
  const result=S.player_result;
  $('result-panel').hidden=!result;
  $('result-panel').innerHTML=result?`<b>${S.phase==='over'?'对局结束':'你已淘汰'} · 第 ${result.rank} 名</b><p>第 ${result.round} 轮阵容：${result.team.map(v=>v.name).join('、')||'空场'}</p>`+(S.over?'<b>最终排名</b><ol>'+S.over.ranking.map(r=>`<li>${r.is_you?'★ ':''}${r.name} · ${r.hp} HP</li>`).join('')+'</ol>':'<p>可继续逐轮观战，或快进查看最终排名。</p>'):'';
  /* 空场防呆：按当前状态给下一步指引（2026-09-14 用户反馈——棋子买了/
     选中了但还在备战时，「上场为空」读起来像矛盾，改为指引文案） */
  const wf=$('warnfight');
  const benchN=S.bench.filter(Boolean).length;
  if(S.phase==='prep'&&y.alive&&y.on_board===0){
    wf.style.display='inline-block';
    wf.textContent=selLoc?'→ 已选中棋子：点击棋盘任意格完成上场':
      (benchN?'⚠ 棋子还在备战席（'+benchN+' 只）：点棋子 → 点棋盘格上场，或点「一键上场」':
              '⚠ 上场为空：先从下方商店买几只棋子');
  }else wf.style.display='none';
  $('btn-fill').style.display=(S.phase==='prep'&&y.alive&&benchN&&y.on_board<y.pop)?'':'none';
  /* 羁绊 */
  $('syn').innerHTML=S.synergies.length?S.synergies.map(s=>`<div class="syrow ${s.tier?'on':''}">
    <span class="dot" style="background:${s.color}"></span><b>${s.zh}</b> ×${s.n}
    ${s.tier?`<span class="badge on">(${s.tier}) ${s.effect}</span>`:'<span class="muted">未激活</span>'}
    <span class="cnt2">${s.next?`还差 ${s.need} 只到 (${s.next})`:'已满档'}</span></div>`).join(''):'<span class="muted">上场棋子后显示羁绊计数</span>';
  /* 装备 */
  let it='';
  it+='<div class="itrow"><b>组件</b>：'+(S.items.components.length?S.items.components.map(c=>`<span class="itchip" style="cursor:default;border-color:#899081;background:#e9e4d3">${c.name}×${c.n}</span>`).join(' '):'<span class="muted">暂无（野怪轮掉落）</span>')+'</div>';
  it+='<div class="itrow"><b>可合成</b>：'+(S.items.craftable.length?S.items.craftable.map(c=>`<button onclick="api(\'craft\',{item:\'${c.key}\'})" title="${c.recipe} → ${c.effect}">${c.name}</button>`).join(' '):'<span class="muted">组件凑齐配方后出现</span>')+'</div>';
  it+='<div class="itrow"><b>成品</b>：'+(S.items.finished.length?S.items.finished.map(f=>`<span class="itchip ${equipKey===f.key?'on':''}" data-item="${f.key}" title="${f.effect}（点击后选择棋子装备）">${f.name}</span>`).join(' '):'<span class="muted">无</span>')+'</div>';
  $('items').innerHTML=it;
  $('items').innerHTML+='<div class="itrow"><b>技能机</b>：'+(S.techniques.inventory.length?S.techniques.inventory.map(t=>escapeText(t.name)+' ×'+t.count).join('、'):'暂无（远征野怪轮掉落）')+' · <a href="/device?sid='+encodeURIComponent(S.sid)+'">三键选择目标并学习</a></div>';
  /* 排名 */
  $('standings').innerHTML=S.standings.map(e=>`<div class="strow ${e.alive?'':'dead'}">
    <b style="width:8em;overflow:hidden;text-overflow:ellipsis">${e.is_you?'★ ':''}${e.name}</b>
    <span class="hpbar"><i style="width:${Math.max(0,e.hp)}%"></i></span>
    <span class="muted">${e.hp}HP L${e.level}${e.rank?' 第'+e.rank+'名':''}</span></div>`).join('');
  /* 战报 */
  $('log').innerHTML=S.log.length?S.log.map(l=>`<div>${escapeText(l)}</div>`).join(''):'<span class="muted">尚无战报</span>';
}
function findPiece(loc){
  if(loc.startsWith('b'))return S.bench[+loc.slice(1)];
  const m=loc.slice(1).split(',');
  return S.board[+m[0]][+m[1]];
}
function renderInfo(){
  const el=$('info');
  if(!selLoc){el.className='muted';el.innerHTML='点击商店买入 → 点击棋子 → 点击目标格摆位。3 只同种自动进化！金环 = 持有装备。';return;}
  const v=findPiece(selLoc);
  if(!v){selLoc=null;return renderInfo();}
  el.className='';
  el.innerHTML=`<b>${v.name}</b> · ${v.tier} 费 · ${v.types.join('/')} · ${v.role} · 射程 ${v.range} · 招式「${v.move}」${v.copies>=2?` · 同种已有 ${v.copies} 只（3 只自动进化）`:''}${v.item?` · 装备「${v.item_name}」`:''}<p><b>${v.skill_name}</b>：${v.skill_description}</p>${v.ability?`<p>特性「${v.ability.name}」：${v.ability.description}</p>`:''}${v.technique?`<p>教学「${v.technique.name}」：${v.technique.description}</p>`:''}${v.item_effect?`<p>${v.item_name}：${v.item_effect}</p>`:''}
  <div class="btns"><button onclick="api('sell',{loc:selLoc}).then(()=>{selLoc=null})">卖出（+${v.sell} 金）</button>
  ${v.item?`<button onclick="api('unequip',{loc:selLoc})">卸下装备</button>`:''}</div>`;
}
/* ---------- 点击流 ---------- */
document.addEventListener('click',e=>{
  const shop=e.target.closest('[data-shop]');
  if(shop){if(!shop.classList.contains('off'))api('buy',{i:shop.dataset.shop});return;}
  const item=e.target.closest('[data-item]');
  if(item){equipKey=(equipKey===item.dataset.item)?null:item.dataset.item;toast(equipKey?'已选中装备，点击要装备的棋子（金框提示中）':'已取消选择');render();return;}
  const cell=e.target.closest('[data-loc]');
  if(!cell||!cell.dataset.loc)return;
  onCell(cell.dataset.loc);
});
function onCell(loc){
  if(!S||S.phase!=='prep'||!S.you.alive)return;
  const isMine=!loc.startsWith('x');
  if(!isMine)return;
  if(equipKey){api('equip',{item:equipKey,loc}).then(j=>{if(j.ok)equipKey=null;});return;}
  const v=findPiece(loc);
  if(selLoc===null){if(v)selLoc=loc;render();return;}
  if(selLoc===loc){selLoc=null;render();return;}
  const from=selLoc;selLoc=null;
  api('move',{from,to:loc});
}
async function fillBoard(){
  /* 一键上场：把备战棋子依次搬到棋盘空格（前排 g0 先填），人口满/备战空即停 */
  if(!S||S.phase!=='prep'||!S.you.alive)return;
  for(let k=0;k<12;k++){
    if(S.you.on_board>=S.you.pop){toast('人口已满（买经验升级可上场更多）');break;}
    const bi=S.bench.findIndex(Boolean);
    if(bi<0)break;
    let hole=null;
    for(const r of [0,1]){for(let c=0;c<6;c++){if(!S.board[r][c]){hole=`g${r},${c}`;break;}}if(hole)break;}
    if(!hole)break;
    const j=await api('move',{from:'b'+bi,to:hole});
    if(!j.ok)break;
  }
}
/* ---------- 自动试玩：客户端驱动完整一局（买棋→摆位→开战→播动画→下一轮→终局） ---------- */
let autoOn=false,autoGen=0;
const autoSleep=ms=>new Promise(r=>setTimeout(r,ms));
function toggleAuto(){
  autoOn=!autoOn;autoGen++;
  const b=$('btn-auto');
  b.textContent=autoOn?'⏸ 停止自动试玩':'▶ 自动试玩';
  b.classList.toggle('primary',autoOn);
  if(autoOn){const g=autoGen;autoLoop(g);toast('自动试玩开始：全程自动决策与播放，可随时接手');}
}
function autoStop(msg){if(!autoOn)return;autoOn=false;autoGen++;$('btn-auto').classList.remove('primary');$('btn-auto').textContent='▶ 自动试玩';if(msg)toast(msg);}
function autoBoardPieces(){return [...S.board[0],...S.board[1]].filter(Boolean);}
function autoTypeCounts(){const c={};autoBoardPieces().forEach(v=>v.types.forEach(t=>c[t]=(c[t]||0)+1));return c;}
function autoTargetCell(v){
  /* 近战前排（g0 贴中线）、远程后排（g1）——与角标语义一致 */
  const rows=v&&v.ranged?[1,0]:[0,1];
  for(const r of rows)for(let c=0;c<6;c++)if(!S.board[r][c])return `g${r},${c}`;
  return null;
}
function autoWantBuy(){
  const y=S.you,mine=[...autoBoardPieces(),...S.bench.filter(Boolean)];
  if(S.bench.filter(Boolean).length>=y.bench_cap-1&&y.on_board>=y.pop)return -1;
  const tc=autoTypeCounts();
  let best=-1,score=-1;
  S.shop.forEach((c,i)=>{
    if(!c||y.gold-c.price<2)return;
    let s=c.tier*10;
    s+=mine.filter(v=>v.sid===c.sid).length*55;          /* 复制件：3合1 进度 */
    s+=c.types.reduce((a,t)=>a+(tc[t]||0)*9,0);          /* 供主羁绊 */
    if(s>score){score=s;best=i;}
  });
  return best;
}
function autoFirstFreeHand(){
  for(const r of [0,1])for(let c=0;c<6;c++){const v=S.board[r][c];if(v&&!v.item)return `g${r},${c}`;}
  for(let i=0;i<S.bench.length;i++){if(S.bench[i]&&!S.bench[i].item)return 'b'+i;}
  return null;
}
function autoAllFreeHands(){
  const spots=[];
  for(const r of [0,1])for(let c=0;c<6;c++){if(S.board[r][c]&&!S.board[r][c].item)spots.push(`g${r},${c}`);}
  for(let i=0;i<S.bench.length;i++){if(S.bench[i]&&!S.bench[i].item)spots.push('b'+i);}
  return spots;
}
let autoSkipRound=-1,autoSkipItems=new Set();
function autoTickSkip(){
  if(S&&S.round!==autoSkipRound){autoSkipRound=S.round;autoSkipItems.clear();}
}
async function autoStep(){
  if(!S)return;
  if(S.phase==='over'){
    const my=(S.over&&S.over.ranking||[]).find(e=>e.is_you);
    autoStop('自动试玩结束：'+(my?`第 ${my.rank} 名（${S.round} 轮）`:'终局'));return;
  }
  if(S.phase==='prep'){
    if(!S.you.alive){await api('next');return;}          /* 淘汰后观战快进 */
    const y=S.you;
    autoTickSkip();
    /* 决策优先级：合成 → 装备 → 上场 → 买棋 → 升级 → 刷新 → 卖冗余 → 开战。
       合成/装备失败（如进化石只走通信进化、围巾无载体）不 return——
       穿透到下一优先级继续行动，该成品本轮记跳防反复空打（R11 卡死
       根因：进化石装备被拒 + 状态不变 → 空闲超时）。 */
    for(const c of S.items.craftable||[]){
      if(autoSkipItems.has('craft:'+c.key))continue;
      const j=await api('craft',{item:c.key});
      if(j.ok)return;
      autoSkipItems.add('craft:'+c.key);
    }
    for(const f of S.items.finished||[]){
      if(autoSkipItems.has('equip:'+f.key))continue;
      let done=false;
      for(const loc of autoAllFreeHands()){
        const j=await api('equip',{item:f.key,loc});
        if(j.ok){done=true;break;}
      }
      if(done)return;
      autoSkipItems.add('equip:'+f.key);
    }
    if(y.on_board<y.pop){
      const bi=S.bench.findIndex(Boolean);
      if(bi>=0){const cell=autoTargetCell(S.bench[bi]);if(cell){await api('move',{from:'b'+bi,to:cell});return;}}
    }
    const want=autoWantBuy();
    if(want>=0){await api('buy',{i:want});return;}
    if(y.gold>=8&&y.level<7&&S.round>=4){await api('levelup');return;}
    if(y.gold>=8&&S.round>=6&&autoWantBuy()<0&&S.bench.filter(Boolean).length<y.bench_cap-2){await api('refresh');return;}
    if(S.bench.filter(Boolean).length>=y.bench_cap){await api('sell',{loc:'b'+(S.bench.filter(Boolean).length-1)});return;}
    await api('end_prep');openBattle();return;
  }
  /* battle：等动画播完再进下一轮（无帧场面短等即走） */
  if(!$('overlay').classList.contains('show'))openBattle();
  if(bn>0&&(playing||bcur<bn-1))return;
  await api('next');
}
async function autoLoop(gen){
  /* 卡死盯防的签名含全部会动的量（轮次/相位/金币/人口/等级/XP/备战/成品/
     播放游标）：准备期升级连买经验不涨轮次、战斗期逐帧播放不涨轮次，
     都是正常推进——只有签名完全不变才计空闲 */
  const sig=()=>S?[S.round,S.phase,S.you.gold,S.you.on_board,S.you.level,
    S.you.xp,S.bench.filter(Boolean).length,(S.items.finished||[]).length,
    (S.items.craftable||[]).length,bcur].join('|'):'';
  let last=sig(),idle=0;
  while(autoOn&&gen===autoGen){
    if(document.hidden){await autoSleep(600);continue;}   /* 后台标签不推进 */
    try{await autoStep();}catch(e){/* 单步失败退避重试 */}
    const now=sig();
    idle=now!==last?0:idle+1;
    last=now;
    if(idle>60){autoStop('自动试玩空闲超时停止（疑似异常）');return;}
    await autoSleep(S&&S.phase==='prep'?560:650);
  }
}
async function endPrep(allowEmpty=false){
  if(!allowEmpty&&!autoOn&&S.board[0].every(c=>!c)&&S.board[1].every(c=>!c)&&S.you.alive){
    $('confirm-empty').hidden=false;return;
  }
  const j=await api('end_prep');
  if(j.ok)openBattle();
}
async function nextRound(){
  if(S.phase==='over'){closeBattle();return;}
  const j=await api('next');
  closeBattle();
  if(j.ok&&S.phase==='over')toast('对局结束');
}
/* ---------- 战斗回放 ---------- */
let frames=[],bcur=0,bn=0,btimer=null,bspeedv=1,playing=false,bevs=[],bmeta=null,loadToken=0,bdt=0.05;
function openBattle(){
  ++loadToken;bmeta=S.last_battle;bdt=bmeta?.dt||0.05;frames=[];bcur=0;bn=0;bevs=[];playing=false;btimer&&clearInterval(btimer);btimer=null;
  $('overlay').classList.add('show');
  const rep=[];
  rep.push(`<b>${bmeta?bmeta.headline:''}</b>`);
  const mvp=(bmeta?.statistics?.units||[]).find(u=>u.team===0&&u.mvp);
  if(mvp)rep.push(`<div>★ 本场MVP ${escapeText(mvp.name)}（输出 ${mvp.damage_dealt} · 击杀 ${mvp.kills||0}）</div>`);
  rep.push(...S.log.slice(-6).map(l=>`<div>${escapeText(l)}</div>`));
  if(S.phase==='over'&&S.over){rep.push('<hr><b>最终排名</b><ol style="margin:6px 0;padding-left:22px">'+S.over.ranking.map(r=>`<li class="${r.rank===1?'rank1':''}">${r.is_you?'★ ':''}${r.name}</li>`).join('')+'</ol>');}
  $('battle-report').innerHTML=rep.join('');
  $('btn-next').textContent=S.phase==='over'?'查看终局 ▶':'下一轮 ▶';
  if(!bmeta||!bmeta.n){
    $('bhead').textContent='战斗结算';
    const ctx=$('cv').getContext('2d');
    ctx.clearRect(0,0,240,320);
    /* 空场等原因没有帧：画布上直接给出大字说明，不再留黑屏 */
    ctx.fillStyle='#e8e2cf';ctx.textAlign='center';
    const restored=!!bmeta?.restored;
    ctx.font='bold 18px monospace';ctx.fillText(restored?'本轮结算已恢复':'本场无战斗画面',120,132);
    ctx.font='13px monospace';ctx.fillStyle='#b9b3a0';
    const why=restored?'历史回放帧未存入备份':S.you&&!S.you.alive?'你已被淘汰（观战快进）':
      (S.you&&S.you.on_board===0?'我方空场 · 不战而败掉血':'空场判负 / 野怪轮空');
    ctx.fillText(why,120,158);
    ctx.fillText(restored?'可直接进入下一轮':'下一轮记得买棋上场',120,178);
    $('bstatus').textContent=restored?'战果已保存，恢复不会重复发奖励；历史帧未保存':'本场无战斗画面（'+(S.you&&S.you.on_board===0?'我方空场':'空场判负/轮空')+'）';
    $('evlist').innerHTML='<div class="muted">本场景没有战斗事件流</div>';return;}
  $('bhead').textContent=`第 ${bmeta.round} 轮战斗 vs ${bmeta.opp_name}`;
  bevs=bmeta.events||[];
  $('evlist').innerHTML=bevs.map((e,i)=>`<div id="ev${i}">[${e.t.toFixed(1)}] ${e.text}</div>`).join('');
  bn=bmeta.n;
  loadAndPlay();
}
async function loadAndPlay(){
  const token=loadToken;
  $('bstatus').textContent='战斗帧载入中…（'+bn+' 帧）';
  const jobs=[];
  for(let i=0;i<bn;i++)jobs.push(new Promise(res=>{const im=new Image();im.onload=im.onerror=()=>res();im.src=`/demo/frame/${sid}/r${bmeta.round}/${i}.png`;frames[i]=im;}));
  await Promise.all(jobs);
  if(token!==loadToken)return;
  $('bstatus').textContent=bn+' 帧就绪 @'+Math.round(1/bdt)+'fps';
  play();
}
function bshow(i){
  bcur=Math.max(0,Math.min(bn-1,i));
  const im=frames[bcur];
  if(im&&im.width){const ctx=$('cv').getContext('2d');ctx.clearRect(0,0,240,320);ctx.drawImage(im,0,0);}
  $('bstatus').textContent=`第 ${bcur+1} / ${bn} 帧 · ${(bcur*bdt).toFixed(2)}s`;
  let last=-1;
  for(let j=0;j<bevs.length;j++){const el=$('ev'+j);if(!el)continue;const past=bevs[j].t<=bcur*bdt+1e-9;el.className=past?'past':'';if(past)last=j;}
  if(last>=0){const el=$('ev'+last);el.className='now';el.scrollIntoView({block:'nearest'});}
}
function btick(){bshow(bcur+1);if(bcur>=bn-1)stopPlay();}
function play(){if(playing||!bn)return;playing=true;$('bplay').textContent='⏸ 暂停';btimer=setInterval(btick,bdt*1000/bspeedv);}
function stopPlay(){playing=false;clearInterval(btimer);btimer=null;$('bplay').textContent='▶ 播放';}
function btoggle(){playing?stopPlay():(bcur>=bn-1&&bshow(0),play());}
function breplay(){stopPlay();bshow(0);play();}
function bskip(){stopPlay();bshow(bn-1);}
function bspeed(){bspeedv=+$('bspeed').value;if(playing){stopPlay();play();}}
function closeBattle(){++loadToken;stopPlay();$('overlay').classList.remove('show');}
document.addEventListener('visibilitychange',()=>{if(document.hidden)stopPlay();});
/* ---------- 启动 ---------- */
(async()=>{const query=new URLSearchParams(location.search);if(query.get('new')==='classic'){history.replaceState(null,'','/demo');newGame();return;}const linked=query.get('sid');if(linked&&/^[a-f0-9]{12}$/.test(linked))sid=linked;if(sid||savedSlot())await resumeGame();else newGame();})();
</script></body></html>"""
