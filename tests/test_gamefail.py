import sys, types
class C:
    position=(960,540)
    def press(s,b): pass
    def release(s,b): pass
    def click(s,b): pass
    def scroll(s,*a): pass
m=types.ModuleType("pynput.mouse"); m.Controller=C; m.Button=types.SimpleNamespace(left="L",right="R")
sys.modules["pynput"]=types.ModuleType("pynput"); sys.modules["pynput.mouse"]=m
import os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hand_mouse as hm
hm.RAW_MOUSE=True
def boom(dx,dy): raise OSError("no raw input")
hm.send_relative=boom
g=hm.GestureMouse(1920,1080, style="trigger", game=True)
P=types.SimpleNamespace
def hand(cx):
    s=0.1; lm=[P(x=cx,y=0.5+2*s) for _ in range(21)]
    for j,(mcp,pip,tp,dx) in enumerate([(5,6,8,-0.6),(9,10,12,0),(13,14,16,0.5),(17,18,20,1.0)]):
        lm[mcp]=P(x=cx+dx*s,y=0.5); lm[pip]=P(x=cx+dx*s,y=0.5-0.5*s)
        lm[tp]=P(x=cx+dx*s,y=0.5-1.2*s) if j==0 else P(x=cx+dx*s,y=0.5+0.6*s)
    lm[4]=P(x=cx-1.6*s,y=0.5-0.8*s); return lm
t=0
for i in range(30):
    t+=1/30; g.update(hand(0.4+0.01*i), t)
ok = (g.game is False) and isinstance(g.fx, hm.OneEuro) and g.fx.min_cutoff == hm.OneEuro().min_cutoff
print("PASS" if ok else "FAIL", "game mode switches fully off when raw input fails", g.game, g.fx.min_cutoff)
sys.exit(0 if ok else 1)
