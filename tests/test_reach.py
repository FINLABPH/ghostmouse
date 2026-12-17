import sys, types
class C:
    def __init__(s): s._p=(960,540)
    @property
    def position(s): return s._p
    @position.setter
    def position(s,v): s._p=v
    def press(s,b): pass
    def release(s,b): pass
    def click(s,b): pass
    def scroll(s,dx,dy): pass
m=types.ModuleType("pynput.mouse"); m.Controller=C; m.Button=types.SimpleNamespace(left="L",right="R")
sys.modules["pynput"]=types.ModuleType("pynput"); sys.modules["pynput.mouse"]=m
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root
import hand_mouse as hm
P=types.SimpleNamespace
def hand(cx=0.5,cy=0.5,s=0.1,tip=(0,0),thumb_to_tip=None):
    lm=[P(x=cx,y=cy+2*s) for _ in range(21)]
    for (mcp,pip,tp,dx) in [(5,6,8,-0.6),(9,10,12,0),(13,14,16,0.5),(17,18,20,1.0)]:
        lm[mcp]=P(x=cx+dx*s,y=cy); lm[pip]=P(x=cx+dx*s,y=cy-0.5*s); lm[tp]=P(x=cx+dx*s,y=cy-1.2*s)
    lm[8]=P(x=lm[8].x+tip[0], y=lm[8].y+tip[1])
    lm[4]=P(x=cx-1.5*s,y=cy+s)
    if thumb_to_tip is not None:  # thumb at this distance (in palm lengths) from the index tip
        lm[4]=P(x=lm[8].x, y=lm[8].y + thumb_to_tip*2*s)
    return lm
R=[]
def check(n,ok): R.append(ok); print(("PASS " if ok else "FAIL ")+n)
T=[0.0]
def run(g, frames, **k):
    for f in frames:
        T[0]+=1/30; g.update(hand(**{**k, **f}), T[0])
def line(key, a, b, n): return [{key:(a+(b-a)*i/n)} for i in range(1,n+1)]
def still(n, **k): return [dict(k) for _ in range(n)]

# 1. More movement per hand movement than before (slow 2% of frame was 38 px)
g=hm.GestureMouse(1920,1080); run(g, still(5,cx=0.5)); x0=g.mouse.position[0]
run(g, line("cx",0.5,0.52,30)+still(10,cx=0.52)); slow=g.mouse.position[0]-x0
# (was >=55; the anti-jitter dead band now absorbs ~7px at the start of a move)
check(f"slow small move now goes further ({slow}px, was 38px)", slow>=45)

# 2. Distance from camera doesn't matter: half-size hand moving half as far = same travel
def travel(s, dist):
    g=hm.GestureMouse(1920,1080); run(g, still(15,cx=0.4,s=s)); a=g.mouse.position[0]
    run(g, line("cx",0.4,0.4+dist,15)+still(10,cx=0.4+dist), s=s); return g.mouse.position[0]-a
near, far = travel(0.1, 0.06), travel(0.05, 0.03)
check(f"far-away hand moves cursor as much as near one ({far}px vs {near}px)", abs(far-near) < 0.25*near)

# 3. Multiple monitors: cursor can reach a monitor left of the main one (negative x)
g=hm.GestureMouse(1920,1080, bounds=(-1920,0,3840,1080)); g.mouse.position=(100,500)
run(g, still(5,cx=0.6))
for _ in range(4):  # flick left, open-hand back slowly... just flick a few times
    run(g, line("cx",0.6,0.3,5)+still(3,cx=0.3)); run(g, still(2,cx=0.3))
    g.resume=True; run(g, still(3,cx=0.6))
check(f"cursor reaches the left monitor (x={g.mouse.position[0]})", g.mouse.position[0] < 0)
g.mouse.position=(-1900,500); g.cx=None; run(g, still(3,cx=0.5)); run(g, line("cx",0.5,0.2,4))
check(f"stops at the far edge of all monitors (x={g.mouse.position[0]})", g.mouse.position[0] >= -1920)
g1=hm.GestureMouse(1920,1080); g1.mouse.position=(100,500); run(g1, still(3,cx=0.5)); run(g1, line("cx",0.5,0.2,4))
check(f"single monitor still clamps at 0 (x={g1.mouse.position[0]})", g1.mouse.position[0] == 0)

# 4. Edge glide: hold hand at the right edge -> cursor keeps going; centre or bottom -> nothing
g=hm.GestureMouse(1920,1080, bounds=(0,0,3840,1080)); g.mouse.position=(1000,500)
run(g, still(5,cx=0.99)); a=g.mouse.position[0]; run(g, still(30,cx=0.99)); b=g.mouse.position[0]
check(f"hand held at the right edge glides the cursor ({a}->{b}) onto the 2nd monitor", b-a > 500 and b > 1920)
g.resume=True; run(g, still(10,cx=0.5)); c=g.mouse.position; run(g, still(30,cx=0.5))
check("hand held still in the middle: cursor stays", g.mouse.position==c)
g.resume=True; run(g, still(10,cx=0.5,cy=0.97)); d=g.mouse.position; run(g, still(30,cx=0.5,cy=0.97))
check("hand resting low (bottom edge): no downward drift", abs(g.mouse.position[1]-d[1])<60)

# 5. Finger mode: moving only the fingertip moves the cursor; hand mode ignores it
def fingertip(pointer):
    g=hm.GestureMouse(1920,1080, pointer=pointer); run(g, still(10)); a=g.mouse.position[0]
    run(g, [{"tip":(0.04*i/15,0)} for i in range(1,16)] + still(10,tip=(0.04,0))); return g.mouse.position[0]-a
check(f"index-finger mode: small fingertip move moves cursor ({fingertip('finger')}px)", fingertip("finger") > 80)
check(f"whole-hand mode ignores fingertip-only motion ({fingertip('hand')}px)", abs(fingertip("hand")) < 10)

# 6. Finger mode: thumb coming in to click -> cursor holds even though the tip moves
g=hm.GestureMouse(1920,1080, pointer="finger"); run(g, still(10)); a=g.mouse.position
run(g, [{"tip":(0.03*i/10,0), "thumb_to_tip":0.45} for i in range(1,11)])
check("finger mode: cursor holds while the thumb approaches to click", g.mouse.position == a)

# 7. Hold briefly after releasing a click (double-click lands on the same spot)
g=hm.GestureMouse(1920,1080); run(g, still(10)); 
run(g, still(8, thumb_to_tip=0.05)); p=g.mouse.position
run(g, [{"cx":0.5+0.01*i} for i in range(1,4)])   # fingers spring open + hand twitches (0.1s)
check("cursor holds right after letting go of a click", g.mouse.position == p)
print("ALL OK" if all(R) else "SOME FAILED")
sys.exit(0 if all(R) else 1)
