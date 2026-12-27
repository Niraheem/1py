#!/usr/bin/env python3
# TRIANGLE FREQ - doom-style pixel rhythm shooter (raycaster)
# pip install pygame numpy

import math, random, sys, os
os.environ["SDL_VIDEO_CENTERED"] = "1"

import pygame

try:
    import numpy as np
except Exception:
    np = None

# ---------------------------------------------------------------- config ----
LW, LH   = 320, 200
VH       = LH
SCALE    = 3
W, H     = LW * SCALE, LH * SCALE
FPS      = 60
SR       = 44100

FOV_SCALE  = 0.72
RHOMB_W    = 13
RHOMB_H    = 17
HIT_WIN    = 15
BEAM_SPEED = 168.0
DMG        = 6
MON_HP     = 8.0

MAX_ALIVE  = 50
MAX_ALIVE_J = 300
START_ALIVE= 2
MAX_PARTS  = 2200
MAX_SPLATS = 500
MAX_SCREEN = 40
SFX_N      = 12

LASER_FREQ = 3750.0
SUPER_BEAM_FREQ = 5400.0
SUPER_BEAM_DURATION = 10.0

GUN_X = LW - 72

MW, MH = 30, 24
grid = [["#"] * MW for _ in range(MH)]
for y in range(1, MH - 1):
    for x in range(1, MW - 1):
        grid[y][x] = " "
for (bx, by) in [(7, 6), (22, 6), (7, 17), (22, 17), (14, 11), (14, 12)]:
    grid[by][bx] = "#"

C_CEIL   = (38, 36, 34)
C_FLOOR  = (62, 45, 32)
C_MORTAR = (24, 20, 18)

SFX_CH = []
BEAM_CH = None
_sfx_i = 0

F_SMALL = None
F_BIG = None
F_TITLE = None
F_LINE = None
OVERLAY = None

# ---------------------------------------------------------------- audio ----
def _mk(arr, vol=1.0):
    if np is None:
        return None
    a = np.clip(arr * vol, -1.0, 1.0)
    d = (a * 32767).astype(np.int16)
    st = np.ascontiguousarray(np.repeat(d.reshape(-1, 1), 2, axis=1))
    try:
        return pygame.sndarray.make_sound(st)
    except Exception:
        return None

def synth_shot():
    n = int(SR * 0.16)
    t = np.arange(n) / SR
    w = np.sign(np.sin(2 * np.pi * LASER_FREQ * t))
    edge = int(SR * 0.002)
    env = np.ones(n)
    env[:edge] = np.linspace(0.0, 1.0, edge)
    env[-edge:] = np.linspace(1.0, 0.0, edge)
    return _mk(w * env, 0.9)

def synth_super_beam():
    n = int(SR * 1.0)
    t = np.arange(n) / SR
    w = np.sign(np.sin(2 * np.pi * SUPER_BEAM_FREQ * t))
    return _mk(w, 1.0)

SFX = {}
def play(snd, vol=1.0):
    global _sfx_i
    if snd is None or not SFX_CH:
        return
    ch = SFX_CH[_sfx_i % len(SFX_CH)]
    _sfx_i += 1
    ch.set_volume(vol)
    ch.play(snd)

# ---------------------------------------------------------------- state ----
def new_state():
    return dict(
        px=MW / 2.0, py=MH / 2.0 + 3.0, ang=-math.pi / 2,
        hp=100,
        beams=[], beat=0.7, beat_iv=0.55, pair_used=False,
        rhythm_queue=[],
        rhythm_hits=0,
        super_beam_t=0.0,
        infinite_beam=False,
        chaos_j=False,
        monsters=[], parts=[], splats=[], screen_blood=[],
        spawn_t=1.0, elapsed=0.0,
        score=0, combo=0, best_combo=0,
        flash=0.0, hitmark=0.0, muzzle=0.0, t=0.0,
    )

def next_beam_pattern(st):
    if not st["rhythm_queue"]:
        patterns = [
            [(1.35, 0.22), (1.35, 0.30), (0.68, 0.42)],
            [(0.68, 0.36), (1.35, 0.22), (1.35, 0.34)],
            [(1.25, 0.25), (0.72, 0.38), (1.25, 0.32)],
            [(1.40, 0.20), (1.40, 0.20), (0.65, 0.45)],
            [(0.75, 0.35), (1.10, 0.28), (1.35, 0.30)],
        ]
        st["rhythm_queue"] = list(random.choice(patterns))
    return st["rhythm_queue"].pop(0)

def is_wall(x, y):
    ix, iy = int(x), int(y)
    if ix < 0 or iy < 0 or ix >= MW or iy >= MH:
        return True
    return grid[iy][ix] == "#"

def has_los(x0, y0, x1, y1):
    dx, dy = x1 - x0, y1 - y0
    steps = int(max(abs(dx), abs(dy)) * 10) + 2
    for i in range(1, steps):
        f = i / steps
        if is_wall(x0 + dx * f, y0 + dy * f):
            return False
    return True

def spawn_monster(st):
    for _ in range(120):
        x = random.uniform(1.4, MW - 1.4)
        y = random.uniform(1.4, MH - 1.4)
        if is_wall(x, y):
            continue
        if math.hypot(x - st["px"], y - st["py"]) < 4.5:
            continue
        st["monsters"].append(dict(
            x=x, y=y, hp=MON_HP,
            speed=random.uniform(0.62, 1.15), alive=True,
            born=0.0, phase=random.uniform(0, 6.28),
            atk_cd=0.0, los=0, los_t=0.0))
        return

def make_blob(r):
    n = random.randint(7, 10)
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n + random.uniform(-0.28, 0.28)
        rr = r * random.uniform(0.42, 1.18)
        pts.append((math.cos(a) * rr, math.sin(a) * rr))
    return pts

def add_splat(st, x, y, r, life):
    if len(st["splats"]) >= MAX_SPLATS:
        st["splats"].pop(0)
    st["splats"].append(dict(x=x, y=y, r=r, life=life, blob=make_blob(r)))

def add_part(st, **kw):
    if len(st["parts"]) < MAX_PARTS:
        st["parts"].append(kw)

def kill_monster(st, m):
    m["alive"] = False
    st["flash"] = max(st["flash"], 0.45)

    for _ in range(random.randint(110, 150)):
        a = random.uniform(0, 6.283)
        sp = random.uniform(2.0, 12.0)
        add_part(st, kind=0, x=m["x"], y=m["y"], z=random.uniform(0.05, 1.15),
                 ox=m["x"], oy=m["y"], oz=0.0,
                 vx=math.cos(a) * sp, vy=math.sin(a) * sp,
                 vz=random.uniform(0.9, 6.0),
                 life=random.uniform(1.4, 2.8),
                 w=random.choice((1, 2, 2, 3)), rot=0.0)

    for _ in range(random.randint(14, 24)):
        a = random.uniform(0, 6.283)
        sp = random.uniform(1.0, 5.5)
        add_part(st, kind=2, x=m["x"], y=m["y"], z=random.uniform(0.3, 1.1),
                 ox=m["x"], oy=m["y"], oz=0.0,
                 vx=math.cos(a) * sp, vy=math.sin(a) * sp,
                 vz=random.uniform(1.2, 4.8),
                 life=random.uniform(1.2, 2.4), rot=random.uniform(0, 6.28),
                 spin=random.uniform(-9, 9),
                 sz=random.uniform(0.05, 0.2))

    for _ in range(random.randint(9, 15)):
        add_splat(st, m["x"] + random.uniform(-0.5, 0.5),
                  m["y"] + random.uniform(-0.5, 0.5),
                  random.uniform(0.10, 0.34), random.uniform(6.0, 11.0))

    d = math.hypot(m["x"] - st["px"], m["y"] - st["py"])
    if d < 8.0 and len(st["screen_blood"]) < MAX_SCREEN:
        for _ in range(random.randint(3, 7)):
            r = random.uniform(2.5, 10.0)
            st["screen_blood"].append([random.uniform(-4, LW + 4),
                                       random.uniform(-4, VH + 4),
                                       make_blob(r), random.uniform(1.0, 2.4)])

    st["combo"] += 1
    st["best_combo"] = max(st["best_combo"], st["combo"])
    st["score"] += 100 + st["combo"] * 15

def damage_monster(st, m, dmg):
    m["hp"] -= dmg
    if m["hp"] <= 0 and m["alive"]:
        kill_monster(st, m)

# ---------------------------------------------------------- projection -----
def project(st, x, y, z):
    dx, dy = x - st["px"], y - st["py"]
    ca, sa = math.cos(st["ang"]), math.sin(st["ang"])
    dirx, diry = ca, sa
    planex, planey = -sa * FOV_SCALE, ca * FOV_SCALE
    inv = 1.0 / (planex * diry - dirx * planey)
    tx = inv * (diry * dx - dirx * dy)
    ty = inv * (-planey * dx + planex * dy)
    if ty <= 0.06:
        return None
    sx = (LW / 2.0) * (1.0 + tx / ty)
    sy = VH / 2.0 + (0.5 - z) * (VH / ty)
    return sx, sy, ty

# ------------------------------------------------------------ rendering ----
def render_floor_ceiling(st, surf):
    pygame.draw.rect(surf, C_CEIL, (0, 0, LW, VH // 2))
    pygame.draw.rect(surf, C_FLOOR, (0, VH // 2, LW, VH - VH // 2))
    for i in range(0, VH // 2, 3):
        f = i / (VH / 2.0)
        cf = int(30 - f * 20)
        pygame.draw.line(surf, (cf, cf - 2, cf - 4), (0, VH // 2 - i), (LW, VH // 2 - i))
        cg = int(40 + f * 34)
        pygame.draw.line(surf, (cg, int(cg * 0.72), int(cg * 0.5)),
                         (0, VH // 2 + i), (LW, VH // 2 + i))

def render_walls(st, surf, zbuf):
    ca, sa = math.cos(st["ang"]), math.sin(st["ang"])
    dirx, diry = ca, sa
    planex, planey = -sa * FOV_SCALE, ca * FOV_SCALE
    px, py = st["px"], st["py"]
    for x in range(LW):
        camx = 2.0 * x / LW - 1.0
        rdx = dirx + planex * camx
        rdy = diry + planey * camx
        mapx, mapy = int(px), int(py)
        ddx = abs(1.0 / rdx) if rdx else 1e30
        ddy = abs(1.0 / rdy) if rdy else 1e30
        if rdx < 0:
            stepx, sdx = -1, (px - mapx) * ddx
        else:
            stepx, sdx = 1, (mapx + 1 - px) * ddx
        if rdy < 0:
            stepy, sdy = -1, (py - mapy) * ddy
        else:
            stepy, sdy = 1, (mapy + 1 - py) * ddy
        side = 0
        while True:
            if sdx < sdy:
                sdx += ddx; mapx += stepx; side = 0
            else:
                sdy += ddy; mapy += stepy; side = 1
            if grid[mapy][mapx] == "#":
                break
        perp = (sdx - ddx) if side == 0 else (sdy - ddy)
        if perp < 0.02:
            perp = 0.02
        zbuf[x] = perp
        lineh = VH / perp
        y0 = VH / 2.0 - lineh / 2.0
        y1 = VH / 2.0 + lineh / 2.0
        wallx = (py + perp * rdy) if side == 0 else (px + perp * rdx)
        wallx -= math.floor(wallx)
        texx = int(wallx * 32)
        variant = (mapx * 5 + mapy * 11) % 3
        if variant == 0:
            base = (118, 84, 56)
        elif variant == 1:
            base = (96, 92, 84)
        else:
            base = (104, 74, 52)
        if side == 1:
            base = (int(base[0] * 0.66), int(base[1] * 0.66), int(base[2] * 0.66))
        colgap = 0.62 if (texx % 8) < 1 else 1.0
        fog = max(0.14, 1.0 - perp / 15.0)
        jitter = 0.90 + ((mapx * 7 + mapy * 13 + texx * 3) % 5) * 0.04
        c = (int(base[0] * colgap * fog * jitter),
             int(base[1] * colgap * fog * jitter),
             int(base[2] * colgap * fog * jitter))
        pygame.draw.line(surf, c, (x, max(0, int(y0))), (x, min(VH - 1, int(y1))))
        brick_off = 0.14 if ((texx // 8) % 2) else 0.0
        for v in (0.0, 0.34, 0.67):
            vy = y0 + (v + brick_off) * lineh
            if 0 <= vy < VH:
                mc = (int(C_MORTAR[0] * fog), int(C_MORTAR[1] * fog), int(C_MORTAR[2] * fog))
                pygame.draw.line(surf, mc, (x, int(vy)), (x, min(VH - 1, int(vy) + 2)))

def draw_triangle(surf, st, m, zbuf):
    p = project(st, m["x"], m["y"], 0.0)
    if p is None:
        return
    sx, sy, depth = p
    if depth > 17:
        return
    cx = int(sx)
    if 0 <= cx < LW and zbuf[cx] < depth:
        return
    grow = min(1.0, m["born"] * 2.5)
    hgt = (VH / depth) * 1.15 * grow
    wid = hgt * 0.95
    sway = math.sin(st["t"] * 6.0 + m["phase"]) * wid * 0.18
    pulse = 1.0 + 0.10 * math.sin(st["t"] * 9.0 + m["phase"])
    hgt *= pulse; wid *= pulse
    ax, ay = sx + sway, sy - hgt
    lx, ly = sx - wid / 2, sy
    rx, ry = sx + wid / 2, sy
    fog = max(0.25, 1.0 - depth / 15.0)
    edge = (int(255 * fog), int(255 * fog), int(255 * fog))
    body = (int(92 * fog), int(92 * fog), int(100 * fog))
    inner = (int(226 * fog), int(226 * fog), int(238 * fog))
    pts = [(int(ax), int(ay)), (int(lx), int(ly)), (int(rx), int(ry))]
    pygame.draw.polygon(surf, body, pts)
    k = 0.55
    inner_pts = [
        (int(ax + (lx - ax) * 0.30 * (1 - k)), int(ay + (ly - ay) * k)),
        (int(lx + (ax - lx) * 0.20), int(ly - hgt * 0.10)),
        (int(rx + (ax - rx) * 0.20), int(ry - hgt * 0.10)),
    ]
    pygame.draw.polygon(surf, inner, inner_pts)
    pygame.draw.polygon(surf, edge, pts, 1)

def draw_particle(surf, st, p, zbuf):
    a = project(st, p["ox"], p["oy"], p["oz"])
    b = project(st, p["x"], p["y"], p["z"])
    if b is None:
        return
    bx, by, depth = b
    if depth > 15:
        return
    cx = int(bx)
    if not (0 <= cx < LW) or zbuf[cx] < depth - 0.05:
        return
    fade = max(0.25, min(1.0, p["life"]))
    k = p["kind"]
    if k == 0:
        col = (int(196 * fade), int(13 * fade + 6), int(19 * fade + 6))
        if a is not None:
            pygame.draw.line(surf, col, (int(a[0]), int(a[1])), (int(bx), int(by)),
                             max(1, p["w"]))
        else:
            pygame.draw.rect(surf, col, (cx, int(by), p["w"], p["w"]))
    elif k == 1:
        s = max(1, int(p["sz"] * VH / depth))
        pts = [(int(bx), int(by - s)),
               (int(bx - s * 0.8), int(by + s * 0.7)),
               (int(bx + s * 0.8), int(by + s * 0.7))]
        pygame.draw.polygon(surf, (int(215 * fade), int(215 * fade), int(228 * fade)), pts)
    else:
        s = max(1, int(p["sz"] * VH / depth))
        ca, sa = math.cos(p["rot"]), math.sin(p["rot"])
        base = [(0, -s), (-s * 0.85, s * 0.65), (s * 0.85, s * 0.65)]
        pts = [(int(bx + x * ca - y * sa), int(by + x * sa + y * ca)) for x, y in base]
        shade = int(210 * fade)
        pygame.draw.polygon(surf, (shade, shade, int(shade * 1.06)), pts)

def draw_splats(surf, st, zbuf):
    for s in st["splats"]:
        pr = project(st, s["x"], s["y"], 0.012)
        if pr is None:
            continue
        sx, sy, depth = pr
        if depth > 13:
            continue
        if not (0 <= int(sx) < LW) or zbuf[int(sx)] < depth - 0.05:
            continue
        k = VH / depth
        a = max(0.0, min(1.0, s["life"] / 6.0))
        pts = [(int(sx + dx * k), int(sy + dy * k)) for dx, dy in s["blob"]]
        pygame.draw.polygon(surf, (int(112 * a + 18), int(9 * a), int(11 * a)), pts)

# ---------------------------------------------------------------- update ---
def update(st, dt, keys, mouse_dx, firing):
    st["t"] += dt
    st["elapsed"] += dt
    st["flash"] = max(0.0, st["flash"] - dt * 3.2)
    st["hitmark"] = max(0.0, st["hitmark"] - dt * 6)
    st["muzzle"] = max(0.0, st["muzzle"] - dt * 12)

    st["ang"] += mouse_dx * 0.0026
    if keys[pygame.K_LEFT]:
        st["ang"] -= dt * 2.0
    if keys[pygame.K_RIGHT]:
        st["ang"] += dt * 2.0

    ca, sa = math.cos(st["ang"]), math.sin(st["ang"])
    fwd = (1 if keys[pygame.K_w] else 0) - (1 if keys[pygame.K_s] else 0)
    str_ = (1 if keys[pygame.K_d] else 0) - (1 if keys[pygame.K_a] else 0)
    spd = 3.3 * (1.5 if keys[pygame.K_LSHIFT] else 1.0)
    mx = (ca * fwd - sa * str_) * spd * dt
    my = (sa * fwd + ca * str_) * spd * dt
    R = 0.28
    if not is_wall(st["px"] + mx + (R if mx > 0 else -R), st["py"]):
        st["px"] += mx
    if not is_wall(st["px"], st["py"] + my + (R if my > 0 else -R)):
        st["py"] += my

    # --- Супер-луч: 10 секунд или бесконечно ---
    beam_active = st["infinite_beam"] or (st["super_beam_t"] > 0)
    if beam_active:
        if not st["infinite_beam"]:
            st["super_beam_t"] -= dt
        st["muzzle"] = 1.0
        st["beams"].clear()

        if BEAM_CH is not None and SFX.get("super_beam") is not None:
            if not BEAM_CH.get_busy():
                BEAM_CH.set_volume(1.0)
                BEAM_CH.play(SFX["super_beam"], loops=-1)

        for m in st["monsters"]:
            if not m["alive"]:
                continue
            dx, dy = m["x"] - st["px"], m["y"] - st["py"]
            d = math.hypot(dx, dy)
            if d < 0.2:
                continue
            if (dx * ca + dy * sa) / d <= 0:
                continue
            ang = abs(math.atan2(dx * sa - dy * ca, dx * ca + dy * sa))
            if ang < 0.20 and has_los(st["px"], st["py"], m["x"], m["y"]):
                st["hitmark"] = 1.0
                kill_monster(st, m)

        if not st["infinite_beam"] and st["super_beam_t"] <= 0:
            st["super_beam_t"] = 0.0
            st["beat"] = 0.25
            if BEAM_CH is not None:
                BEAM_CH.stop()
    else:
        if BEAM_CH is not None and BEAM_CH.get_busy():
            BEAM_CH.stop()

        st["beat"] -= dt
        if not st["beams"] and st["beat"] <= 0:
            spd_mult, next_pause = next_beam_pattern(st)
            st["beat"] = next_pause
            st["pair_used"] = False
            cur_speed = BEAM_SPEED * spd_mult
            st["beams"].append(dict(x=-RHOMB_W, d=1, spd=cur_speed))
            st["beams"].append(dict(x=LW + RHOMB_W, d=-1, spd=cur_speed))
        for b in st["beams"]:
            b["x"] += b["d"] * b["spd"] * dt
        cx_s = LW / 2.0
        if st["beams"] and any((b["d"] > 0 and b["x"] > cx_s + HIT_WIN + 3) or
                               (b["d"] < 0 and b["x"] < cx_s - HIT_WIN - 3)
                               for b in st["beams"]):
            if not st["pair_used"]:
                st["combo"] = 0
            st["beams"].clear()
            st["beat"] = max(st["beat"], 0.20)

        if firing and not st["pair_used"] and beams_in_window(st) >= 2:
            do_shot(st)

    # --- monsters ---
    for m in st["monsters"]:
        if not m["alive"]:
            continue
        m["born"] = min(1.5, m["born"] + dt)
        dx, dy = st["px"] - m["x"], st["py"] - m["y"]
        d = math.hypot(dx, dy) or 1.0
        m["los_t"] -= dt
        if m["los_t"] <= 0:
            m["los_t"] = 0.15
            m["los"] = has_los(m["x"], m["y"], st["px"], st["py"])
        if m["los"]:
            nx = m["x"] + dx / d * m["speed"] * dt
            ny = m["y"] + dy / d * m["speed"] * dt
            if not is_wall(nx, m["y"]):
                m["x"] = nx
            if not is_wall(m["x"], ny):
                m["y"] = ny
        m["atk_cd"] = max(0.0, m["atk_cd"] - dt)
        if d < 1.15 and m["born"] > 0.5:
            st["hp"] -= 5.0 * dt
            st["flash"] = max(st["flash"], 0.5)
            if m["atk_cd"] <= 0:
                m["atk_cd"] = 0.6
    st["monsters"] = [m for m in st["monsters"] if m["alive"]]

    # --- particles ---
    for p in st["parts"]:
        p["life"] -= dt
        p["ox"], p["oy"], p["oz"] = p["x"], p["y"], p["z"]
        p["x"] += p["vx"] * dt
        p["y"] += p["vy"] * dt
        p["z"] += p["vz"] * dt
        p["vz"] -= 5.4 * dt
        p["rot"] = p.get("rot", 0.0) + p.get("spin", 6.0) * dt
        if p["z"] <= 0.01:
            p["z"] = 0.01
            p["vx"] *= 0.28; p["vy"] *= 0.28; p["vz"] = 0
            if p["kind"] == 0 and p["life"] > 0.4 and random.random() < 0.10:
                add_splat(st, p["x"], p["y"], random.uniform(0.05, 0.17),
                          random.uniform(5.0, 8.0))
    st["parts"] = [p for p in st["parts"] if p["life"] > 0]
    for s in st["splats"]:
        s["life"] -= dt
    st["splats"] = [s for s in st["splats"] if s["life"] > 0]
    for b in st["screen_blood"]:
        b[3] -= dt
    st["screen_blood"] = [b for b in st["screen_blood"] if b[3] > 0]

    # --- spawn ---
    st["spawn_t"] -= dt
    max_cap = MAX_ALIVE_J if st["chaos_j"] else MAX_ALIVE
    if st["chaos_j"]:
        while st["spawn_t"] <= 0 and len(st["monsters"]) < max_cap:
            st["spawn_t"] += 0.05
            spawn_monster(st)
        if st["spawn_t"] < 0:
            st["spawn_t"] = 0.05
    else:
        if st["spawn_t"] <= 0 and len(st["monsters"]) < max_cap:
            st["spawn_t"] = max(0.32, 2.4 - st["elapsed"] * 0.035)
            spawn_monster(st)

def beams_in_window(st):
    cx = LW / 2.0
    n = 0
    for b in st["beams"]:
        if abs(b["x"] - cx) <= HIT_WIN:
            n += 1
    return n

def do_shot(st):
    st["pair_used"] = True
    st["muzzle"] = 1.0
    st["hitmark"] = 1.0
    st["beams"].clear()
    st["beat"] = max(st["beat"], 0.18)

    st["rhythm_hits"] += 1
    if st["rhythm_hits"] >= 5:
        st["rhythm_hits"] = 0
        if st["chaos_j"]:
            st["infinite_beam"] = True
            st["super_beam_t"] = SUPER_BEAM_DURATION
        else:
            st["super_beam_t"] = SUPER_BEAM_DURATION
        st["flash"] = 0.45
        if BEAM_CH is not None and SFX.get("super_beam") is not None:
            BEAM_CH.set_volume(1.0)
            BEAM_CH.play(SFX["super_beam"], loops=-1)
    else:
        play(SFX.get("shot"), 1.0)

    ca, sa = math.cos(st["ang"]), math.sin(st["ang"])
    target, tbest = None, 0.11
    for m in st["monsters"]:
        dx, dy = m["x"] - st["px"], m["y"] - st["py"]
        d = math.hypot(dx, dy)
        if d < 0.3:
            continue
        if (dx * ca + dy * sa) / d <= 0:
            continue
        ang = abs(math.atan2(dx * sa - dy * ca, dx * ca + dy * sa))
        if ang < tbest and has_los(st["px"], st["py"], m["x"], m["y"]):
            tbest = ang
            target = m
    if target:
        damage_monster(st, target, DMG)

# ------------------------------------------------------------------- hud ---
def draw_beams(surf, st):
    if st["infinite_beam"] or st["super_beam_t"] > 0:
        return
    cy = VH // 2
    for b in st["beams"]:
        x = int(b["x"])
        near = abs(b["x"] - LW / 2) <= HIT_WIN
        col = (255, 250, 170) if near else (120, 225, 255)
        tip = x - RHOMB_W if b["d"] > 0 else x + RHOMB_W
        pts = [(x, cy - RHOMB_H), (x, cy + RHOMB_H), (tip, cy)]
        pygame.draw.polygon(surf, col, pts)
        pygame.draw.polygon(surf, (255, 255, 255), pts, 1)

def draw_super_beam_visual(surf, st):
    if not (st["infinite_beam"] or st["super_beam_t"] > 0):
        return
    # Луч выходит из красного излучающего окна в передней головке устройства
    mx, my = GUN_X - 24, VH - 68
    cx, cy = LW // 2, VH // 2

    dx, dy = cx - mx, cy - my
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length

    flicker = math.sin(st["t"] * 60.0) * 0.7
    r_start_outer = 6.0 + flicker
    r_end_outer = 2.4 + flicker * 0.4
    r_start_mid = 3.2 + flicker * 0.5
    r_end_mid = 1.3
    r_start_core = 1.4
    r_end_core = 0.7

    def beam_poly(rs, re):
        return [
            (int(mx + nx * rs), int(my + ny * rs)),
            (int(mx - nx * rs), int(my - ny * rs)),
            (int(cx - nx * re), int(cy - ny * re)),
            (int(cx + nx * re), int(cy + ny * re)),
        ]

    pygame.draw.polygon(surf, (220, 35, 35), beam_poly(r_start_outer, r_end_outer))
    pygame.draw.polygon(surf, (255, 145, 50), beam_poly(r_start_mid, r_end_mid))
    pygame.draw.polygon(surf, (255, 255, 250), beam_poly(r_start_core, r_end_core))
    pygame.draw.line(surf, (255, 255, 255), (mx, my), (cx, cy), 1)

    pygame.draw.circle(surf, (255, 90, 60), (mx, my), 6)
    pygame.draw.circle(surf, (255, 255, 240), (mx, my), 2)
    pygame.draw.circle(surf, (255, 70, 50), (cx, cy), 6)
    pygame.draw.circle(surf, (255, 255, 230), (cx, cy), 2)

def draw_crosshair(surf, st):
    cx, cy = LW // 2, VH // 2
    if st["infinite_beam"] or st["super_beam_t"] > 0:
        col = (255, 90, 70)
        fill = None
    else:
        inside = beams_in_window(st)
        if inside >= 2:
            col = (140, 255, 150); fill = (30, 78, 46)
        elif inside == 1:
            col = (255, 240, 150); fill = (74, 68, 30)
        else:
            col = (215, 215, 225); fill = None
    pts = [(cx, cy - RHOMB_H), (cx + RHOMB_W, cy), (cx, cy + RHOMB_H), (cx - RHOMB_W, cy)]
    if fill:
        pygame.draw.polygon(surf, fill, pts)
    pygame.draw.polygon(surf, col, pts, 1)
    if st["hitmark"] > 0:
        k = RHOMB_W + 6
        pygame.draw.line(surf, (255, 80, 60), (cx - k, cy - k), (cx - 5, cy - 5))
        pygame.draw.line(surf, (255, 80, 60), (cx + k, cy + k), (cx + 5, cy + 5))

def draw_gun(surf, st):
    gx = GUN_X
    by = VH
    kx = int(st["muzzle"] * 3)
    ky = int(st["muzzle"] * 5)

    # Эргономичная пистолетная рукоятка снизу справа с прорезиненной вставкой
    pygame.draw.polygon(surf, (38, 40, 44), [
        (gx + 10 + kx, by),
        (gx + 34 + kx, by),
        (gx + 22 + kx, by - 44 + ky),
        (gx + 1 + kx, by - 42 + ky),
    ])
    # Тёмная прорезиненная накладка на рукоятке и кнопка спуска под пальцем
    pygame.draw.polygon(surf, (22, 24, 27), [
        (gx + 14 + kx, by - 2),
        (gx + 29 + kx, by - 2),
        (gx + 19 + kx, by - 38 + ky),
        (gx + 7 + kx, by - 37 + ky),
    ])
    pygame.draw.polygon(surf, (215, 150, 35), [
        (gx + 1 + kx, by - 39 + ky),
        (gx + 6 + kx, by - 39 + ky),
        (gx + 3 + kx, by - 31 + ky),
        (gx - 2 + kx, by - 31 + ky),
    ])

    # Изогнутая верхняя шейка корпуса (плавный переход от рукоятки к широкой головке)
    pygame.draw.polygon(surf, (56, 59, 65), [
        (gx - 4 + kx, by - 41 + ky),
        (gx + 23 + kx, by - 44 + ky),
        (gx + 9 + kx, by - 63 + ky),
        (gx - 18 + kx, by - 57 + ky),
    ])
    # Верхний светло-серый пластиковый кожух и зелёный светодиод сверху
    pygame.draw.polygon(surf, (84, 88, 96), [
        (gx - 15 + kx, by - 56 + ky),
        (gx + 8 + kx, by - 62 + ky),
        (gx - 14 + kx, by - 78 + ky),
        (gx - 31 + kx, by - 70 + ky),
    ])
    led_col = (255, 65, 50) if (st["infinite_beam"] or st["super_beam_t"] > 0) else (80, 245, 110)
    pygame.draw.polygon(surf, led_col, [
        (gx - 13 + kx, by - 67 + ky),
        (gx - 6 + kx, by - 69 + ky),
        (gx - 9 + kx, by - 72 + ky),
        (gx - 16 + kx, by - 70 + ky),
    ])

    # Расширенная передняя головка (раструб) со скошенным срезом под углом к центру
    pygame.draw.polygon(surf, (32, 34, 38), [
        (gx - 33 + kx, by - 69 + ky),
        (gx - 14 + kx, by - 79 + ky),
        (gx - 24 + kx, by - 56 + ky),
        (gx - 36 + kx, by - 51 + ky),
    ])
    # Защитный резиновый бампер по краю раструба
    pygame.draw.polygon(surf, (20, 21, 24), [
        (gx - 36 + kx, by - 51 + ky),
        (gx - 33 + kx, by - 69 + ky),
        (gx - 29 + kx, by - 67 + ky),
        (gx - 32 + kx, by - 52 + ky),
    ])
    # Стеклянное излучающее окно с красной внутренней подсветкой
    win_col = (255, 70, 55) if (st["infinite_beam"] or st["super_beam_t"] > 0 or st["muzzle"] > 0.1) else (150, 24, 28)
    pygame.draw.polygon(surf, win_col, [
        (gx - 31 + kx, by - 54 + ky),
        (gx - 28 + kx, by - 66 + ky),
        (gx - 18 + kx, by - 74 + ky),
        (gx - 24 + kx, by - 57 + ky),
    ])
    # Тонкая горизонтальная лазерная полоска в окне
    pygame.draw.line(surf, (255, 190, 180),
                     (gx - 29 + kx, by - 61 + ky),
                     (gx - 21 + kx, by - 65 + ky), 1)

    # Вспышка при обычном выстреле
    if st["muzzle"] > 0.05 and not (st["infinite_beam"] or st["super_beam_t"] > 0):
        mx, my = gx - 26 + kx, by - 63 + ky
        r = int(8 * st["muzzle"]) + 3
        pygame.draw.circle(surf, (255, 95, 75), (mx, my), r)
        pygame.draw.circle(surf, (255, 235, 220), (mx, my), max(2, r // 2))

def shadow_text(surf, font, txt, pos, col):
    sh = font.render(txt, True, (12, 10, 9))
    t = font.render(txt, True, col)
    surf.blit(sh, (pos[0] + 1, pos[1] + 1))
    surf.blit(t, pos)

def draw_hud(surf, st):
    hp = int(max(0, st["hp"]))
    pygame.draw.rect(surf, (20, 14, 10), (6, 7, 62, 5))
    hpc = (70, 220, 90) if hp > 45 else (235, 165, 40) if hp > 20 else (235, 55, 45)
    pygame.draw.rect(surf, hpc, (6, 7, int(62 * hp / 100.0), 5))
    shadow_text(surf, F_SMALL, str(hp), (72, 3), (240, 240, 235))

    if st["infinite_beam"]:
        pygame.draw.rect(surf, (255, 65, 50), (6, 17, 62, 5))
        shadow_text(surf, F_SMALL, "ЛУЧ INF", (72, 13), (255, 100, 80))
    elif st["super_beam_t"] > 0:
        pygame.draw.rect(surf, (40, 10, 10), (6, 17, 62, 5))
        bw = int(62 * (st["super_beam_t"] / SUPER_BEAM_DURATION))
        pygame.draw.rect(surf, (255, 75, 55), (6, 17, bw, 5))
        shadow_text(surf, F_SMALL, f"ЛУЧ {st['super_beam_t']:.1f}с", (72, 13), (255, 120, 90))
    else:
        for i in range(5):
            active = i < st["rhythm_hits"]
            c = (255, 100, 75) if active else (45, 40, 38)
            pygame.draw.rect(surf, c, (6 + i * 13, 17, 10, 4))

    sc = str(st["score"])
    shadow_text(surf, F_SMALL, sc, (LW - 6 - F_SMALL.size(sc)[0], 3), (245, 225, 160))
    if st["combo"] > 1:
        cmb = f"x{st['combo']}"
        shadow_text(surf, F_SMALL, cmb, (LW - 6 - F_SMALL.size(cmb)[0], 17), (255, 205, 90))

def draw_overlays(surf, st):
    if st["flash"] > 0:
        OVERLAY.fill((190, 26, 32, int(min(130, st["flash"] * 140))))
        surf.blit(OVERLAY, (0, 0))
    if st["screen_blood"]:
        OVERLAY.fill((0, 0, 0, 0))
        for b in st["screen_blood"]:
            a = max(0, min(255, int(b[3] * 150)))
            blob, ox, oy = b[2], b[0], b[1]
            pts = [(int(ox + dx), int(oy + dy)) for dx, dy in blob]
            pygame.draw.polygon(OVERLAY, (150, 9, 15, a), pts)
        surf.blit(OVERLAY, (0, 0))

def draw_frame(st, surf):
    render_floor_ceiling(st, surf)
    zbuf = [1e9] * LW
    render_walls(st, surf, zbuf)

    items = [(m["x"], m["y"], 0, m) for m in st["monsters"]]
    items += [(p["x"], p["y"], 1, p) for p in st["parts"]]
    items.sort(key=lambda it: -math.hypot(it[0] - st["px"], it[1] - st["py"]))
    for it in items:
        if it[2] == 0:
            draw_triangle(surf, st, it[3], zbuf)
        else:
            draw_particle(surf, st, it[3], zbuf)

    draw_splats(surf, st, zbuf)
    draw_super_beam_visual(surf, st)
    draw_beams(surf, st)
    draw_crosshair(surf, st)
    draw_gun(surf, st)
    draw_overlays(surf, st)
    draw_hud(surf, st)

def screen_text(scr, big, small, sub, color=(255, 255, 255)):
    scr.fill((10, 9, 8))
    t1 = F_TITLE.render(big, True, color)
    scr.blit(t1, (W // 2 - t1.get_width() // 2, 110))
    y = 180
    for line in small:
        t = F_LINE.render(line, True, (196, 176, 150))
        scr.blit(t, (W // 2 - t.get_width() // 2, y))
        y += 24
    if sub:
        t = F_LINE.render(sub, True, (130, 118, 100))
        scr.blit(t, (W // 2 - t.get_width() // 2, H - 60))

# ------------------------------------------------------------------ main ---
def main():
    global SFX_CH, BEAM_CH, F_SMALL, F_BIG, F_TITLE, F_LINE, OVERLAY
    pygame.mixer.pre_init(SR, -16, 2, 512)
    pygame.init()
    try:
        pygame.mixer.set_num_channels(SFX_N + 4)
        BEAM_CH = pygame.mixer.Channel(0)
        SFX_CH = [pygame.mixer.Channel(i + 1) for i in range(SFX_N)]
    except Exception:
        BEAM_CH = None
        SFX_CH = []

    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("TRIANGLE FREQ")
    clock = pygame.time.Clock()
    low = pygame.Surface((LW, LH))
    OVERLAY = pygame.Surface((LW, VH), pygame.SRCALPHA)
    F_SMALL = pygame.font.SysFont("consolas", 12, bold=True)
    F_BIG = pygame.font.SysFont("consolas", 17, bold=True)
    F_TITLE = pygame.font.SysFont("consolas", 34, bold=True)
    F_LINE = pygame.font.SysFont("consolas", 15, bold=True)

    if np is not None:
        SFX["shot"] = synth_shot()
        SFX["super_beam"] = synth_super_beam()

    pygame.mouse.set_visible(False)
    pygame.event.set_grab(True)

    state = "menu"
    st = new_state()
    running = True

    while running:
        dt = min(0.05, clock.tick(FPS) / 1000.0)
        mouse_dx = 0
        firing = False
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            elif e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    running = False
                elif e.key == pygame.K_j and state == "play":
                    st["chaos_j"] = True
                    st["spawn_t"] = 0.05
                    for _ in range(100):
                        if len(st["monsters"]) < MAX_ALIVE_J:
                            spawn_monster(st)
                elif e.key in (pygame.K_SPACE, pygame.K_RETURN) and state in ("menu", "dead"):
                    if BEAM_CH is not None:
                        BEAM_CH.stop()
                    st = new_state()
                    for _ in range(START_ALIVE):
                        spawn_monster(st)
                    state = "play"
            elif e.type == pygame.MOUSEMOTION:
                mouse_dx += e.rel[0]
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and state == "play":
                firing = True

        keys = pygame.key.get_pressed()
        if state == "play":
            if keys[pygame.K_SPACE] or pygame.mouse.get_pressed()[0]:
                firing = True
            update(st, dt, keys, mouse_dx, firing)
            if st["hp"] <= 0:
                state = "dead"
                if BEAM_CH is not None:
                    BEAM_CH.stop()

            low.fill((0, 0, 0))
            draw_frame(st, low)
            screen.fill((0, 0, 0))
            screen.blit(pygame.transform.scale(low, (W, H)), (0, 0))
            pygame.display.flip()
        elif state == "menu":
            screen_text(screen, "TRIANGLE FREQ", [
                "WASD — движение   МЫШЬ — обзор   ЛКМ/ПРОБЕЛ — огонь",
                "SHIFT — бег   ESC — выход",
                "",
                "С двух сторон к прицелу летят половины ромба.",
                "Обе встали в ромб — ромб зелёный — выстрел.",
                "Каждые 5 попаданий в такт — мощный ЛУЧ на 10 секунд.",
            ], "ПРОБЕЛ — начать", (250, 226, 190))
            pygame.display.flip()
        else:
            screen_text(screen, "ТЫ РАЗОРВАН", [
                f"Счёт: {st['score']}",
                f"Лучшее комбо: x{st['best_combo']}",
            ], "ПРОБЕЛ — заново", (240, 80, 70))
            pygame.display.flip()

    pygame.quit()
    sys.exit(0)

if __name__ == "__main__":
    main()
