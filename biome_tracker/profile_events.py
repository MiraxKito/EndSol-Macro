"""Local gameplay triggered by the bound account's own biome or Here tab."""
import time
import threading
import zlib

from .base_support import rare_biomes
from .mixin_actions import ActionsMixin
from .profile_games import current_biome,read_biome
from .profile_tasks import Actions,checkpoint
from .profile_world import _chat_parts,_chat_state,_points


def _tag(label):
    return zlib.crc32(label.encode()) if label else 0


_BIOME_LOCK = threading.RLock()


def rare_biome(tracker, label):
    return label in rare_biomes or getattr(tracker, "biome_data", {}).get(label, {}).get("category") == "rare"


def _plan(tracker,cfg,label):
    rare=rare_biome(tracker,label)
    entry=(cfg.get("auto_pop_biomes") or {}).get(label) or {}
    buffs=ActionsMixin._build_auto_pop_buffs_to_use(None,entry.get("buffs"),entry.get("order")) if label!="NORMAL" and entry.get("enabled") is True else []
    reset=rare and cfg.get("reset_on_rare") is True
    menu=(label in ("GLITCHED","DREAMSPACE") and cfg.get("enable_buff_glitched") is True and not cfg.get("fishing_mode") and not cfg.get("profile_do_stella"))
    return reset,buffs,menu


def observe(tracker, w, cfg, label):
    if not label:
        return False
    uid = w["identity"][0]
    tag = _tag(label)
    with _BIOME_LOCK:
        progress = checkpoint(uid)
        if progress.get("biome_key") != tag:
            # The normal turn and monitor can observe a change simultaneously.
            if read_biome(tracker, w["source"]) != label:
                return False
            rare = rare_biome(tracker, label)
            limbo = bool(progress.get("was_rare") and not rare and cfg.get("teleport_back_to_limbo") and not cfg.get("fishing_mode"))
            todo = any(_plan(tracker, cfg, label)) or limbo
            checkpoint(uid, {"biome_key": tag, "biome_serial": progress.get("biome_serial", 0) + 1,
                             "biome_stage": 0, "pop_index": 0, "biome_done": int(not todo),
                             "was_rare": int(rare), "limbo_pending": int(limbo)})
            return todo
        return not progress.get("biome_done", 1)


def pending(tracker,w,cfg,p):
    return observe(tracker, w, cfg, read_biome(tracker, w["source"]))


def _event_current(uid, tag, serial):
    p = checkpoint(uid)
    return p.get("biome_key") == tag and p.get("biome_serial", 0) == serial


def _commit_event(uid, tag, serial, updates):
    with _BIOME_LOCK:
        if not _event_current(uid, tag, serial):
            return False
        checkpoint(uid, updates)
        return True


def biome_action(l):
    a=Actions(l);uid=l.w["identity"][0]
    try:
        label=current_biome(l);tag=_tag(label)
        p=checkpoint(uid)
        if not label or tag!=p.get("biome_key") or p.get("biome_done"):return False
        reset,buffs,menu=_plan(l.t,l.cfg,label)
        serial=p.get("biome_serial",0)
        def same():
            return l.ready() and current_biome(l)==label and _event_current(uid,tag,serial)
        def commit(updates):return _commit_event(uid,tag,serial,updates)
        if rare_biome(l.t,label) and (p.get("stella_open") or p.get("stella_window")):
            from .profile_games import close_stella
            token=int(float(l.w["birth"])*1000)%2**52
            same_workshop=token in (p.get("stella_open"),p.get("stella_window"))
            if not same() or not close_stella(a):return False
            if reset and same_workshop:
                commit({"biome_stage":1})
                p=checkpoint(uid)
        if reset and not p.get("biome_stage"):
            if not l.wait(.6):return False
            for key,delay in (("{ESC}",.6),("r",.6),("{ENTER}",0)):
                if not same() or not a._bound_profile_device.send(key) or not l.wait(delay):return False
            commit({"biome_stage":1,"stella_window":0,"stella_open":0})
            if not l.wait(5.5):return False
        warped=any(name in ("Warp Potion","Transcendent Potion") for name,_ in buffs)
        for i in range(p.get("pop_index",0),len(buffs)):
            if not same():return False
            name,qty=buffs[i]
            submitted=lambda i=i:commit({"pop_index":i+1})
            if not a.item(name,allowed=same,quantity=qty,on_used=submitted):
                if getattr(a,"_unconfirmed_inventory_item",None)==name and same():
                    commit({"pop_index":i+1});continue
                return False
            if a._fishing_panel_pending or not same():return False
            if name=="Oblivion Potion" and not l.wait(.85*qty*(.12 if warped else 1)):return False
        if p.get("limbo_pending"):
            if not a.item("portable crack",allowed=same,on_used=lambda:commit({"limbo_pending":0})):return False
            if a._fishing_panel_pending or not same():return False
        if menu:
            keys=("glitched_menu_button","glitched_settings_button","glitched_buff_enable_button")
            if not _points(l,*keys) or not l.wait(.6):return False
            for i,k in enumerate(keys):
                if not same() or not l.click(l.cfg[k],before_click=same):return False
                if i==2:commit({"biome_done":1})
                if not l.wait(.67):return False
        if same():
            commit({"biome_done":1});return True
        return False
    finally:a._bound_profile_device.cleanup()


def merchant_chat(l,fish):
    from .merchant import merchant_arrivals,new_merchant_arrival
    a=Actions(l);parts=_chat_parts(a);uid=l.w["identity"][0]
    state=_chat_state(a,parts)
    if state is None:return False
    opened=state
    names=("Mari","Jester","Rin")
    p=checkpoint(uid)
    try:
        if not state:
            if not l.click(l.cfg["chat_close_button"]):return False
            opened=True
            if not l.wait(.65):return False
        if not l.click(parts[1]) or not l.wait(.65):return False
        text=a.extract_text_winocr(l.cfg["chat_box_ocr_pos"],preserve_lines=True,failure=None)
        if text is None or not l.ready():return False
        current=merchant_arrivals(text)[-14:];previous=[]
        code=p.get("merchant_chat_seen",0)
        while code:
            code,i=divmod(code,4)
            if not i:break
            previous.append(names[i-1])
        new=new_merchant_arrival(tuple(reversed(previous)),current)
        code=0
        for n in current:code=code*4+names.index(n)+1
        update={"merchant_chat_at":int(time.time()),"merchant_chat_base":fish}
        if current or len(text.splitlines())>=2:update["merchant_chat_seen"]=code
        checkpoint(uid,update)
        if new:a.append_log("[Merchant OCR] "+new+" spawn detected.")
        return True
    finally:
        if opened and l.ready():l.click(l.cfg["chat_close_button"])
        a._bound_profile_device.cleanup()


def chat_close(l):
    from .profile_world import _close_chat
    a=Actions(l)
    try:
        if not _close_chat(a):return False
        checkpoint(l.w["identity"][0],{"chat_close_at":int(time.time())})
        return True
    finally:a._bound_profile_device.cleanup()


def _route_state(t,uid):
    session=getattr(t,"_journal_run_id",None)
    state=getattr(t,"_open_profile_routes",None)
    if not state or state[0]!=session:
        state=(session,{});t._open_profile_routes=state
    return state[1].setdefault(uid,{"start":time.monotonic(),"last":{},"fired":{}})


def next_path(t,w,cfg):
    from .custom_path_manager import list_triggered_paths
    from .base_support import canonical_biome_name
    if not cfg.get("profile_do_paths") or cfg.get("profile_do_stella"):return None
    state=_route_state(t,w["identity"][0]);now=time.monotonic()
    label=read_biome(t,w["source"])
    for row in list_triggered_paths():
        key=row["id"];target=canonical_biome_name(row.get("biome") or "")
        if target!=label:state["fired"].pop(key,None)
        step=row.get("interval_min",0)
        due=step>0 and now-state["last"].get(key,state["start"])>=step*60
        if cfg.get("fishing_mode"):
            if not (row.get("during_fishing") and due):continue
        elif not due and (not target or target!=label or state["fired"].get(key)==label):continue
        return key
    return None


def _safe_route(events,rect):
    from .coordinates import valid_client_point
    import math
    if not isinstance(events,list) or not 1<=len(events)<=15000:return False
    point=None
    try:
        for ev in sorted(events,key=lambda e:float(e["t"])):
            t=float(ev["t"]);kind=ev["type"]
            if not math.isfinite(t) or not 0<=t<=180:return False
            if kind in ("key_down","key_up"):
                if str(ev.get("key","")).lower() not in ("w","a","s","d","f","e","space","spacebar"," ","i","o"):return False
            elif kind in ("mouse_move","mouse_down","mouse_up","mouse_wheel"):
                p=(int(ev.get("x",0)),int(ev.get("y",0)))
                if kind=="mouse_move" or p!=(0,0):point=p
                if not valid_client_point(point,rect):return False
                if kind in ("mouse_down","mouse_up") and ev.get("button") not in ("left","right","middle"):return False
                if kind=="mouse_wheel" and abs(int(ev.get("delta",0)))>120:return False
            else:return False
    except (ValueError,TypeError,KeyError,OverflowError):return False
    return True


def user_path(l):
    from .custom_path_manager import get_custom_path,refit_path_events,resolve_walk_multiplier,replay_custom_events
    from .fishing import autoit,win32gui,_autoit_key_down,_autoit_key_up
    key=next_path(l.t,l.w,l.cfg)
    if not key or not l.ready():return False
    raw=get_custom_path(key,refit=False)
    if not raw:return False
    meta=raw.get("meta") or {}
    if meta.get("feature") or meta.get("enabled") is False or not (meta.get("trigger") or {}).get("enabled"):return False
    events=refit_path_events(raw.get("events"),meta,current=l.rect)
    if not _safe_route(events,l.rect) or not l.ready():return False
    state=_route_state(l.t,l.w["identity"][0]);state["last"][key]=time.monotonic()
    state["fired"][key]=current_biome(l)
    nv=l.cfg.get("non_vip_movement_path") is True
    speed=resolve_walk_multiplier(meta,nv) or (1.22 if nv else 1.)
    a=Actions(l);dev=a._bound_profile_device;held=set();buttons=set()
    class Keys:
        def press(self,k):
            if l.ready():
                held.add(k);_autoit_key_down(k)
        def release(self,k):
            if k in held:_autoit_key_up(k);held.discard(k)
    class Mouse:
        mouse_move=staticmethod(dev.mouse_move)
        mouse_get_pos=staticmethod(win32gui.GetCursorPos)
        mouse_wheel=staticmethod(dev.mouse_wheel)
        def mouse_down(self,btn):
            if not l.ready() or win32gui.WindowFromPoint(win32gui.GetCursorPos())!=l.w["hwnd"]:l.revoked=True;return
            buttons.add(btn);autoit.mouse_down(btn)
        def mouse_up(self,btn):
            if btn in buttons:autoit.mouse_up(btn);buttons.discard(btn)
    mouse=Mouse();keyboard=Keys()
    try:
        return replay_custom_events(events,l.rect,l.ready,speed,input_devices=(mouse,keyboard)) and l.ready()
    finally:
        for btn in tuple(buttons):mouse.mouse_up(btn)
        for k in tuple(held):keyboard.release(k)
