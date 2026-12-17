import sys, types
calls=[]
class C:
    def __init__(s): s._p=(960,540)
    @property
    def position(s): return s._p
    @position.setter
    def position(s,v): s._p=v
    def press(s,b): calls.append(("press",b))
    def release(s,b): calls.append(("release",b))
    def click(s,b): calls.append(("click",b))
    def scroll(s,dx,dy): calls.append(("scroll",dy))
m=types.ModuleType("pynput.mouse"); m.Controller=C; m.Button=types.SimpleNamespace(left="L",right="R")
sys.modules["pynput"]=types.ModuleType("pynput"); sys.modules["pynput.mouse"]=m
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root
import hand_mouse as hm
P=types.SimpleNamespace
def hand(cx=0.5,cy=0.5,fingers=(1,1,1,1)):
    s=0.1; lm=[P(x=cx,y=cy+2*s) for _ in range(21)]
    for j,(mcp,pip,tip,dx) in enumerate([(5,6,8,-0.6),(9,10,12,0),(13,14,16,0.5),(17,18,20,1.0)]):
        lm[mcp]=P(x=cx+dx*s,y=cy); lm[pip]=P(x=cx+dx*s,y=cy-0.5*s)
        lm[tip]=P(x=cx+dx*s,y=cy-1.2*s) if fingers[j] else P(x=cx+dx*s,y=cy+0.6*s)
    lm[4]=P(x=cx-1.5*s,y=cy+s); return lm
R=[]
def check(n,ok): R.append(ok); print(("PASS " if ok else "FAIL ")+n)
def run(g, path, t0=0.0, fps=30, **k):
    t=t0
    for (x,y) in path:
        t+=1/fps; g.update(hand(x,y,**k),t)
    return t
def line(a,b,n): return [(a[0]+(b[0]-a[0])*i/n, a[1]+(b[1]-a[1])*i/n) for i in range(1,n+1)]

# 1. relative: small slow movement -> small precise cursor move; no jump on first frame
g=hm.GestureMouse(1920,1080); start=g.mouse.position
t=run(g,[(0.5,0.5)]*5)
check("first frames don't jump the cursor", g.mouse.position==start)
t=run(g,line((0.5,0.5),(0.52,0.5),30)+[(0.52,0.5)]*15,t)   # 2% of frame over 1s (slow)
slow=g.mouse.position[0]-start[0]
check(f"slow small move is precise ({slow}px for 2% of frame)", 15<slow<70)

# 2. fast flick goes much farther per unit of hand movement
g=hm.GestureMouse(1920,1080); start=g.mouse.position
t=run(g,[(0.4,0.5)]*5)
t=run(g,line((0.4,0.5),(0.6,0.5),6)+[(0.6,0.5)]*15,t)       # 20% of frame in 0.2s
fast=g.mouse.position[0]-start[0]
check(f"fast flick accelerates ({fast}px for 20% of frame, >2x 1:1 = 384)", fast>2*384)
check("reach screen edge with modest motion", hm.GestureMouse is not None and fast>700)

# 3. hand can rest anywhere: moving hand back slowly then flicking repeats
g.mouse.position=(100,100); t=run(g,[(0.6,0.5)]*3,t)
check("syncs to real mouse after it was moved", abs(g.cx-100)<3)

# 4. speed setting scales
g1=hm.GestureMouse(1920,1080,speed=0.6); g2=hm.GestureMouse(1920,1080,speed=1.6)
for g_ in (g1,g2):
    tt=run(g_,[(0.5,0.5)]*5); run(g_,line((0.5,0.5),(0.53,0.5),30)+[(0.53,0.5)]*10,tt)
d1=g1.mouse.position[0]-960; d2=g2.mouse.position[0]-960
check(f"speed setting: slow {d1}px < fast {d2}px", d1<d2)

# 5. joystick scroll: hold hand above neutral -> keeps scrolling
calls.clear(); g=hm.GestureMouse(1920,1080)
peace=dict(fingers=(1,1,0,0))
t=run(g,[(0.5,0.5)]*4,**peace)                    # enter scroll at neutral
check("no scroll while at neutral", not [c for c in calls if c[0]=="scroll"])
t=run(g,[(0.5,0.52)]*30,t,**peace)                # inside dead zone (2%) for 1s
check("small drift (inside dead zone) doesn't scroll", not [c for c in calls if c[0]=="scroll"])
calls.clear(); t=run(g,[(0.5,0.44)]*30,t,**peace) # hold 6% above for 1s
up=sum(c[1] for c in calls if c[0]=="scroll")
check(f"holding slightly above keeps scrolling up ({up} notches/s)", up>=1)
calls.clear(); t=run(g,[(0.5,0.30)]*30,t,**peace) # hold 20% above
up2=sum(c[1] for c in calls if c[0]=="scroll")
check(f"further = faster ({up2} > {up})", up2>up*3)
calls.clear(); t=run(g,[(0.5,0.65)]*30,t,**peace)
dn=sum(c[1] for c in calls if c[0]=="scroll")
check(f"below neutral scrolls down ({dn})", dn<0)
before=g.mouse.position
t=run(g,[(0.5,0.65)]*5,t)                         # open hand again
check("no cursor jump after scrolling", g.mouse.position==before)

# 6. click doesn't move cursor; fist clutch no jump
calls.clear(); g=hm.GestureMouse(1920,1080); t=run(g,[(0.5,0.5)]*5)
lm=hand(0.5,0.5); lm[4]=P(x=lm[8].x,y=lm[8].y+0.01); p0=g.mouse.position
# (a pinch must last 2 frames to click, so one noisy frame can't click by itself)
t+=1/30; g.update(lm,t); t+=1/30; g.update(lm,t); t+=1/30; g.update(hand(0.5,0.5),t)
check("pinch clicks without moving cursor", ("press","L") in calls and g.mouse.position==p0)
p1=g.mouse.position
t=run(g,line((0.5,0.5),(0.2,0.5),10),t,fingers=(0,0,0,0))
t=run(g,[(0.2,0.5)]*5,t)
check("fist: hand repositions without moving cursor", g.mouse.position==p1)

# 7. absolute mode still available
g=hm.GestureMouse(1920,1080,mode="absolute"); run(g,[(0.3,0.3)]*8)
check(f"absolute mode maps position {g.mouse.position}", g.mouse.position[0]<600)
print("ALL OK" if all(R) else "SOME FAILED")
sys.exit(0 if all(R) else 1)
