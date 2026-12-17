import sys, types
calls=[]
class C:
    def __init__(s): s._p=(960,540)
    @property
    def position(s): return s._p
    @position.setter
    def position(s,v): s._p=v; calls.append(("pos",v))
    def press(s,b): calls.append(("press",b))
    def release(s,b): calls.append(("release",b))
    def click(s,b): calls.append(("click",b))
    def scroll(s,dx,dy): calls.append(("scroll",dy))
m=types.ModuleType("pynput.mouse"); m.Controller=C; m.Button=types.SimpleNamespace(left="L",right="R")
sys.modules["pynput"]=types.ModuleType("pynput"); sys.modules["pynput.mouse"]=m
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root
import hand_mouse as hm
raw=[]
hm.send_relative = lambda dx,dy: raw.append((dx,dy))
hm.RAW_MOUSE = True
P=types.SimpleNamespace
def hand(cx=0.5,cy=0.5,s=0.1,fingers=(1,0,0,0),thumb="up"):
    lm=[P(x=cx,y=cy+2*s) for _ in range(21)]
    for j,(mcp,pip,tp,dx) in enumerate([(5,6,8,-0.6),(9,10,12,0),(13,14,16,0.5),(17,18,20,1.0)]):
        lm[mcp]=P(x=cx+dx*s,y=cy); lm[pip]=P(x=cx+dx*s,y=cy-0.5*s)
        lm[tp]=P(x=cx+dx*s,y=cy-1.2*s) if fingers[j] else P(x=cx+dx*s,y=cy+0.6*s)
    if thumb=="up":   lm[4]=P(x=cx-1.6*s,y=cy-0.8*s)      # finger-gun thumb sticking up/out
    else:             lm[4]=P(x=cx-0.75*s,y=cy-0.35*s)    # pressed against the side of the index
    return lm
R=[]
def check(n,ok): R.append(ok); print(("PASS " if ok else "FAIL ")+n)
T=[0.0]
def run(g, n=1, path=None, **k):
    pts = path or [{}]*n
    for f in pts:
        T[0]+=1/30; g.update(hand(**{**k, **f}), T[0])
def line(a,b,n): return [{"cx":a+(b-a)*i/n} for i in range(1,n+1)]
def presses(b): return sum(1 for c in calls if c==("press",b))
def releases(b): return sum(1 for c in calls if c==("release",b))

g=hm.GestureMouse(1920,1080, style="trigger")
run(g,5); a=g.mouse.position[0]; run(g, path=line(0.5,0.55,10)+[{"cx":0.55}]*5)
check(f"trigger: pointing moves the cursor ({g.mouse.position[0]-a}px)", g.mouse.position[0]-a > 100 and g.state=="aim")
calls.clear(); run(g,3,cx=0.55,thumb="down")
check("thumb down = left button pressed", presses("L")==1 and g.left_down and g.state=="shoot")
run(g,10,cx=0.55,thumb="down")
check("holding thumb down keeps it held (no repeat clicks)", presses("L")==1 and releases("L")==0)
run(g,2,cx=0.55,thumb="up")
check("thumb up = left button released", releases("L")==1 and not g.left_down)
calls.clear(); run(g,1,cx=0.55,fingers=(1,1,0,0))
check("middle finger up for 1 frame: ignored (debounce)", presses("R")==0)
run(g,3,cx=0.55,fingers=(1,1,0,0))
check("middle finger up = right button held", presses("R")==1 and g.right_down)
run(g,3,cx=0.55)
check("middle finger down = right button released", releases("R")==1 and not g.right_down)
calls.clear(); run(g,3,cx=0.55,fingers=(1,0,0,1)); run(g,30,cx=0.55,cy=0.40,fingers=(1,0,0,1))
up=sum(c[1] for c in calls if c[0]=="scroll")
check(f"index + pinky, tilt up and hold = scroll up ({up})", up>0)
calls.clear(); run(g,3,cx=0.55,thumb="down"); run(g,3,cx=0.55,fingers=(0,0,0,0),thumb="down")
check("fist releases everything and freezes", not g.left_down and g.state=="clutch (fist)")

# game mode: raw relative movement, keeps aiming while shooting, no acceleration
g=hm.GestureMouse(1920,1080, style="trigger", game=True); calls.clear(); raw.clear()
run(g,5); run(g, path=line(0.5,0.6,10)+[{"cx":0.6}]*5)
dx=sum(r[0] for r in raw)
check(f"game mode sends raw movement ({dx} counts) and never jumps the cursor",
      dx>100 and not any(c[0]=="pos" for c in calls))
raw.clear(); run(g,3,cx=0.6,thumb="down"); run(g, path=[{"cx":0.6+0.004*i,"thumb":"down"} for i in range(1,11)])
check(f"game mode: aim keeps moving while shooting ({sum(r[0] for r in raw)} counts)", sum(r[0] for r in raw)>20 and g.left_down)
run(g,3,cx=0.64)
def travel(n):
    g=hm.GestureMouse(1920,1080, style="trigger", game=True); raw.clear()
    run(g,10,cx=0.4); run(g, path=line(0.4,0.5,n)+[{"cx":0.5}]*20); return sum(r[0] for r in raw)
slow, fast = travel(40), travel(5)
check(f"game mode has no acceleration: slow {slow} vs fast {fast} counts", abs(slow-fast) < 0.15*slow)
g=hm.GestureMouse(1920,1080, style="trigger", game=True); raw.clear(); run(g,40,cx=0.98)
check(f"game mode: hand at the edge keeps turning ({sum(r[0] for r in raw)} counts/1.3s)", sum(r[0] for r in raw) > 1000)
# desktop (non-game) mode: pressing is precise (cursor holds briefly at the press)
g=hm.GestureMouse(1920,1080, style="trigger"); run(g,10); p=g.mouse.position
run(g, path=[{"thumb":"down","cx":0.5+0.002*i} for i in range(1,4)])
check("desktop: cursor holds still right at the click", g.mouse.position==p)
print("ALL OK" if all(R) else "SOME FAILED")
sys.exit(0 if all(R) else 1)
