"""Game activities for one foreground window. There is no client-launch or login path here."""
import math
import tempfile
import time
import zlib
from pathlib import Path

from .coordinates import valid_client_point, valid_client_region
from .profile_tasks import Actions, checkpoint, ordinary_biome
from .profile_world import _close_chat, _points
from .mixin_memory_match import MemoryMatchMixin
from .mixin_actions import ActionsMixin

TASKS = {"memory", "obby", "stella","checkin","autoroll"}


def due(cfg, p, now):
    from .profile_tasks import number
    fishing = cfg.get("fishing_mode") is True
    result = []
    if (cfg.get("profile_do_memory") is True and (not fishing or cfg.get("memory_match_play_on_fishing",True))
            and now >= p.get("memory_retry",0) and now >= p.get("memory_at",0)+12*3600):
        result.append("memory")
    if cfg.get("profile_do_checkin") is True and now%86400<=3600 and now>=p.get("checkin_at",0)+600 and p.get("checkin_day")!=int(now//86400):result.append("checkin")
    if cfg.get("profile_do_autoroll") is True and now>=p.get("autoroll_at",0)+45:result.append("autoroll")
    if fishing: return result
    if cfg.get("profile_do_obby") is True and not cfg.get("profile_do_stella") and now >= p.get("obby_at",0)+60*number(cfg,"obby_claim_interval",15,1440):
        result.append("obby")
    if cfg.get("profile_do_stella") is True:
        partial=cfg.get("potion_occupancy")=="partial"
        if not partial or p.get("stella_end",0) or now>=p.get("stella_at",0)+60*number(cfg,"potion_partial_interval_min",60,1440):
            result.append("stella")
    return result


def _delay(l,k,default,low,high):
    try:v=float(l.cfg.get(k,default))
    except (ValueError,TypeError):return default
    return min(high,max(low,v)) if math.isfinite(v) else default


def _drag(a, delay, obby):
    from .fishing import autoit
    l=a.lease; dev=a._bound_profile_device
    point=tuple(l.cfg["exit_collections_button"])
    end=(point[0],min(l.rect[1]+l.rect[3]-1,point[1]+max(1,round(l.rect[3]*75/1080)))) if obby else (point[0],point[1]+75)
    if not valid_client_point(end,l.rect) or not dev.mouse_move(*point) or not l.ready():return False
    autoit.mouse_down("right")
    try:
        return l.wait(delay) and dev.mouse_move(*end) and l.wait(delay)
    finally:autoit.mouse_up("right")


def _reset(a, waits):
    l=a.lease
    return all(a._bound_profile_device.send(k) and l.wait(t) for k,t in zip(("{ESC}","r","{ENTER}"),waits))


def _prelude(a, obby=False):
    from .base_support import PREP_MOUSE_EXTRA_DELAY
    l=a.lease
    if not _points(l,"collections_button","exit_collections_button"):return False
    if not l.wait(.6) or not _reset(a,(.6,.6,6 if obby else 7)):return False
    if not _close_chat(a) or not l.wait(.2):return False
    for key in ("collections_button","exit_collections_button"):
        if not l.click(l.cfg[key]) or not l.wait(.3+(0 if obby else PREP_MOUSE_EXTRA_DELAY)):return False
    return _drag(a,.1,obby) and (obby or l.wait(.5))


def _walk(l,events,mult, *, allow_e=True):
    from .fishing import _autoit_key_down, _autoit_key_up
    allowed={"w","a","s","d","space"} | ({"e"} if allow_e else set())
    if not isinstance(events,list) or len(events)>3000 or not 0<mult<=5:return False
    try:
        # Legacy Obby captures contain non-movement events; the main walk ignores them too.
        seq=sorted((float(e["t"]),i,e["type"],str(e["key"]).lower()) for i,e in enumerate(events)
                   if e.get("type") in ("key_up","key_down") and str(e.get("key","")).lower() in allowed)
    except (KeyError,ValueError,TypeError):return False
    if not seq or any(not math.isfinite(v[0]) for v in seq) or seq[-1][0]-seq[0][0]>120:return False
    down=set();start=time.monotonic()
    try:
        for t,_,kind,k in seq:
            if not l.wait(max(0,start+(t-seq[0][0])*mult-time.monotonic())) or not l.ready():return False
            if kind=="key_down" and k not in down:
                down.add(k);_autoit_key_down(k)
            elif kind=="key_up" and k in down:
                _autoit_key_up(k);down.discard(k)
        return l.ready()
    finally:
        for k in down:_autoit_key_up(k)


def _own_aura(l):
    from .aura_alerts import equipped_aura
    if not l.ready():return ""
    try:
        with open(l.w["source"],"rb") as f:
            f.seek(0,2);f.seek(max(0,f.tell()-524288))
            for line in reversed(f.read().splitlines()):
                aura=equipped_aura(line.decode("utf8","ignore"))
                if aura:return aura.casefold() if l.ready() else ""
    except OSError:pass
    return ""


def movement_aura(a, *, obby=False):
    from .fishing import _get_fishing_actions_delay_seconds
    l=a.lease; dev=a._bound_profile_device
    if not l.cfg.get("use_float_aura" if obby else "fishing_equip_aura_before_movement"):return True
    name=str(l.cfg.get("float_aura_name" if obby else "fishing_movement_aura_name") or "").strip()
    if not name or (obby and _own_aura(l)==name.casefold()):return l.ready()
    if not _points(l,"aura_menu","aura_search_bar","first_aura_slot_pos","equip_aura_button","inventory_close_button"):return False
    if not _close_chat(a):return False
    inv=_delay(l,"inventory_click_delay",0,0,10000)/1000
    step=_delay(l,"fishing_movement_aura_delay_seconds",.67,.1,2)+_get_fishing_actions_delay_seconds(l.cfg)
    def pause(seconds):return l.wait(seconds+inv if obby else step)
    def click(k,t):return l.click(l.cfg[k]) and pause(t)
    if not click("aura_menu",.7) or not click("aura_search_bar",.5):return False
    if not a._safe_type_text(name,whole=True) or not pause(.8):return False
    if not obby:
        if not dev.send("{ENTER}") or not pause(0):return False
        if not dev.mouse_move(*l.cfg["first_aura_slot_pos"]) or not pause(0):return False
        if not dev.mouse_wheel("up",42) or not pause(0):return False
    return click("first_aura_slot_pos",.5) and click("equip_aura_button",.3) and click("inventory_close_button",.5)


def obby(a):
    from .custom_path_manager import load_path_for_feature_meta, resolve_walk_multiplier
    from .fishing import autoit
    l=a.lease
    events,meta=load_path_for_feature_meta("obby")
    if not events or not ordinary_biome(l) or not _prelude(a,True):return False
    for k,t in (("I",4.),("O",.85)):
        if not l.ready():return False
        autoit.send("{"+k+" down}")
        try:
            if not l.wait(t):return False
        finally:autoit.send("{"+k+" up}")
        if not l.wait(.3):return False
    nv=l.cfg.get("non_vip_movement_path") is True
    mult=resolve_walk_multiplier(meta or {},nv)
    if not movement_aura(a,obby=True):return False
    return _walk(l,events,(1.22 if nv else 1.) if mult is None else mult,allow_e=False)


def memory_window_token(l):
    # PID birth distinguishes a relaunched Player even if its HWND is reused.
    return zlib.crc32(str((l.w["pid"],l.w["birth"],l.w["hwnd"])).encode())

class Memory(Actions,MemoryMatchMixin):
    def _mm_input_rect(self):return self.lease.rect if self.lease.ready() else None
    def _mm_click(self,point):
        ok=self.lease.click(point)
        if ok and tuple(point)==tuple(self.config.get("memory_match_start_button") or ()):
            # Never start a second board after a rebind or lose the pending game.
            checkpoint(self.lease.w["identity"][0],{"memory_hold":1,"memory_at":int(time.time()),
                "memory_window":memory_window_token(self.lease),"memory_turns":0,"memory_finished":0})
        return ok
    def _mm_sleep(self,seconds,*_):return self.lease.wait(seconds)
    def _is_fishing_blocked(self):
        return self.config.get("fishing_mode") and self.config.get("memory_match_play_on_fishing") is False
    def _mm_walk(self,ev,_wait,_run,_ok,mult):
        if self.config.get("profile_walk_to_task"):return _walk(self.lease,ev,mult)
        # Shared routine interacts separately when the path lacks E. If the
        # secondary is already standing at the destination, skip movement.
        if any(str(e.get("key","")).lower()=="e" for e in ev):return self._mm_interact()
        return self.lease.ready()
    def _feature_walk_prelude(self,label):
        return _prelude(self) if self.config.get("profile_walk_to_task") else self.lease.ready()
    def _mm_capture(self,x,y,w,h,filename):
        from .coordinates import screenshot_region
        region=(x,y,w,h)
        if not valid_client_region(region,self.lease.rect) or not self.lease.ready():return False
        img=screenshot_region(region)
        if img.size!=(w,h) or not self.lease.ready():return False
        img.save(filename)
        return True
    def _mm_interact(self):
        dev=self._bound_profile_device
        if not dev.send("{E down}"):return False
        try:return self.lease.wait(.15)
        finally:dev.send("{E up}")
    def _mm_retry_later(self):
        checkpoint(self.lease.w["identity"][0],{"memory_retry":int(time.time())+1800})
    def _mm_set(self,key,val):
        if key=="memory_match_last_played":checkpoint(self.lease.w["identity"][0],{"memory_at":int(time.time())})
    def _daily_bump(self,kind,value):
        if kind=="mm_pairs":
            uid=self.lease.w["identity"][0]
            checkpoint(uid,{"memory_pairs":checkpoint(uid).get("memory_pairs",0)+max(0,int(value))})
    def _mm_progress(self,turns_used,matches):
        checkpoint(self.lease.w["identity"][0],{"memory_turns":int(turns_used),
            "memory_finished":int(turns_used>=10 or matches>=10)})

    def _mm_wait_for_match_end(self,grid,start,close,*,finished=False):
        if not finished:return False
        uid=self.lease.w["identity"][0]
        checkpoint(uid,{"memory_finished":1})
        if MemoryMatchMixin._mm_wait_for_match_end(self,grid,start,close,finished=True):
            checkpoint(uid,{"memory_hold":0,"memory_finished":0})
            return True
        return False

def memory(a,p):
    from .profile_tasks import _panel_key
    l=a.lease;uid=l.w["identity"][0]
    controls=a._mm_controls(l.rect)
    if not controls:return False
    grid,start,close=controls
    registry=vars(l.t).setdefault("_profile_memory_resumes",{})
    entry=registry.get(uid)
    key=_panel_key(l)
    token=memory_window_token(l)
    if entry and entry["key"]!=key:
        entry["scratch"].cleanup();registry.pop(uid,None);entry=None
    if p.get("memory_hold"):
        if p.get("memory_window") not in (0,None,token):
            checkpoint(uid,{"memory_hold":0,"memory_turns":0,"memory_finished":0,"memory_window":0})
            return True
        if entry:
            a._mm_resume_state=entry["hold"]
            a._mm_solver_state=entry["hold"]["solver"]
            a.config["memory_match_screenshot_dir"]=entry["scratch"].name
            if not a._mm_resume_due():return False
        elif p.get("memory_finished") and p.get("memory_window")==token:
            return a._mm_wait_for_match_end(grid,start,close,finished=True)
        else:
            a.append_log("[MemoryMatch] The earlier match is unfinished. Resume on the original Player or rejoin; not starting another match blindly.")
            return False
    elif not ordinary_biome(l):return False
    scratch=entry["scratch"] if entry else tempfile.TemporaryDirectory(prefix="EndSol-memory-")
    a.config["memory_match_screenshot_dir"]=scratch.name
    try:
        result=a.play_memory_match()
    finally:
        hold=getattr(a,"_mm_resume_state",None)
        if hold:
            registry[uid]={"key":key,"hold":hold,"scratch":scratch}
        else:
            registry.pop(uid,None)
            scratch.cleanup()
    if not result.get("ok"):
        a.append_log("[MemoryMatch] "+str(result.get("error") or "Not completed."))
        return False
    checkpoint(uid,{"memory_hold":0,"memory_finished":0})
    return True


class Stella(Actions):
    def _remember_potion_workshop(self):
        l=self.lease
        if l.ready():
            checkpoint(l.w["identity"][0],{"stella_open":int(float(l.w["birth"])*1000)%2**52})
    _potion_prep_sequence=ActionsMixin._potion_prep_sequence
    _potion_action_delay=ActionsMixin._potion_action_delay
    _potion_auto_state=ActionsMixin._potion_auto_state
    _potion_classify_auto_rgb=staticmethod(ActionsMixin._potion_classify_auto_rgb)
    _ensure_potion_auto_state=ActionsMixin._ensure_potion_auto_state
    _POTION_AUTO_ORDER=ActionsMixin._POTION_AUTO_ORDER
    def _potion_wait(self,seconds,cancelled):
        return not cancelled() and self.lease.wait(seconds) and not cancelled()
    def _potion_region_mean_rgb(self,region):
        if not valid_client_region(region,self.lease.rect) or not self.lease.ready():return None
        rgb=ActionsMixin._potion_region_mean_rgb(self,region)
        return rgb if self.lease.ready() else None


def recipe(cfg,p,now):
    simple=cfg.get("potion_craft_mode")=="simple"
    key="potion_simple_name" if simple else "selected_potion_file"
    if cfg.get("potion_occupancy")=="partial" or cfg.get("enable_potion_switching") is not True:
        names=[cfg.get(key)]
    else:
        keys=["potion_file_1","potion_file_2","potion_file_3"]
        names=[cfg.get(k) for k in (keys if simple else [key,*keys])]
    names=[s.strip() for s in names if isinstance(s,str) and s.strip().casefold() not in ("","none")]
    if not names:return None
    from .profile_tasks import number
    switch=number(cfg,"potion_switch_interval",60,86400)
    idx=(p.get("stella_slot",0)+(1 if p.get("stella_switch",0) and now>=p["stella_switch"]+switch else 0))%len(names)
    return simple,idx,names[idx]


def recording(name,rect,directory=None):
    """Only recorded game keys and clicks wholly inside this profile's client."""
    import json
    base=(Path(directory) if directory else Path(__file__).resolve().parents[1]/"crafting_files_do_not_open").resolve()
    if not name or Path(name).name!=name or any(c in name for c in "/\\:") or name in (".",".."):return None
    file=base/(name if name.lower().endswith(".json") else name+".json")
    if file.is_symlink() or file.resolve().parent!=base:return None
    try:
        if not file.is_file() or file.stat().st_size>2000000:return None
        events=json.loads(file.read_text(encoding="utf-8-sig"))["events"]
        if not isinstance(events,list) or not 1<=len(events)<=15000:return None
        held=set();last=0.;pos=None;out=[]
        for ev in events:
            kind=ev["type"];t=float(ev["t"])
            if not math.isfinite(t) or not last<=t<=120:return None
            last=t
            if kind.startswith("mouse_"):
                if kind not in ("mouse_move","mouse_down","mouse_up","mouse_wheel"):return None
                if "x" in ev and "y" in ev:pos=(int(ev["x"]),int(ev["y"]))
                if not pos or not valid_client_point(pos,rect):return None
                val=ev.get("button","left") if kind!="mouse_wheel" else int(ev.get("delta",0))
                if kind in ("mouse_down","mouse_up") and val!="left":return None
                if kind=="mouse_down":held.add("mouse")
                elif kind=="mouse_up":held.discard("mouse")
                elif kind=="mouse_wheel" and abs(val)>120:return None
                out.append((t,kind,val,pos))
            else:
                key=str(ev["key"]).lower()
                if kind not in ("key_up","key_down") or key not in {"ctrl","a","backspace","e","enter",*"0123456789"}:return None
                # No OS shortcuts. A saved Ctrl+A inside a verified game field is allowed.
                if (kind=="key_down" and (("ctrl" in held and key not in ("a","ctrl")) or
                        (key=="ctrl" and bool(held-{"a","ctrl"})))):return None
                (held.add if kind=="key_down" else held.discard)(key)
                out.append((t,kind,key,None))
        return out if not held else None
    except (OSError,ValueError,TypeError,KeyError):return None


def replay(a,events):
    from .fishing import autoit
    l=a.lease;dev=a._bound_profile_device;down=set();pressed=False
    def select_all():
        # Old recordings use Ctrl+A. Select the same text without sending the A key.
        if not dev.send("{END}") or not l.wait(.05) or not dev.send("{SHIFTDOWN}"):return False
        try:return l.wait(.08) and dev.send("{HOME}") and l.wait(.05)
        finally:dev.send("{SHIFTUP}")
    def key(k,d):
        autoit.send(("{CTRLDOWN}" if d else "{CTRLUP}") if k=="ctrl" else "{"+k+(" down}" if d else " up}"))
    start=time.monotonic()
    try:
        for t,kind,v,pos in events:
            if not l.wait(max(0,start+t-time.monotonic())) or not l.ready():return False
            if pos:
                if not dev.mouse_move(*pos) or not l.ready():return False
                if kind=="mouse_down":
                    pressed=True;autoit.mouse_down("left")
                elif kind=="mouse_up" and pressed:
                    autoit.mouse_up("left");pressed=False
                elif kind=="mouse_wheel" and v:
                    if not dev.mouse_wheel("up" if v>0 else "down",max(1,abs(v))):return False
            elif kind=="key_down" and v not in down:
                if v=="ctrl":down.add(v);continue
                if v=="a" and "ctrl" in down:
                    if not select_all():return False
                    down.add("selected");continue
                down.add(v);key(v,True)
            elif kind=="key_up" and v=="a" and "selected" in down:down.discard("selected")
            elif kind=="key_up" and v in down:
                if v!="ctrl":key(v,False)
                down.discard(v)
        return l.ready()
    finally:
        if pressed:autoit.mouse_up("left")
        for k in down-{"ctrl","selected"}:key(k,False)


def close_stella(a):
    l=a.lease; uid=l.w["identity"][0]
    p=checkpoint(uid)
    token=int(float(l.w["birth"])*1000)%2**52
    if not (p.get("stella_open") or p.get("stella_window")):
        return True
    if token not in (p.get("stella_open"),p.get("stella_window")):
        checkpoint(uid,{"stella_open":0,"stella_window":0})
        return True
    # The workshop has no separate close calibration. Its scheduled session
    # already exits with a scoped character reset; use the same exit.
    if not _reset(a,(.6,.6,6)):
        return False
    checkpoint(uid,{"stella_open":0,"stella_window":0,"stella_return":1})
    return True


def stella(a,p):
    from .custom_path_manager import load_path_for_feature_meta, resolve_walk_multiplier
    from .profile_tasks import number
    l=a.lease; uid=l.w["identity"][0];now=int(time.time())
    picked=recipe(l.cfg,p,now)
    if not picked or not ordinary_biome(l):return False
    simple,slot,name=picked
    keys=["potion_items_tab","potion_search_bar","potion_first_potion_slot_pos","potion_recipe_button"]
    keys+=["potion_add_everything_button","potion_craft_button"] if simple else ["potion_auto_add_button"]
    if not _points(l,*keys):return False
    record=None if simple else recording(name,l.rect)
    if not simple and not record:return False
    partial=l.cfg.get("potion_occupancy")=="partial"
    if partial and p.get("stella_end",0) and now>=p["stella_end"]:
        if p.get("stella_window",0)==int(float(l.w["birth"])*1000)%2**52 and not _reset(a,(.6,.6,6)):return False
        checkpoint(uid,{"stella_end":0,"stella_at":now,"stella_window":0,"stella_open":0,"stella_return":0});return True
    sig=l.w["birth"]
    # Re-open the station after a client replacement, never reuse the previous window's recipe.
    token=int(float(sig)*1000)%2**52
    run_tag=zlib.crc32(str(getattr(l.t,"_journal_run_id","")).encode())
    recipe_tag=zlib.crc32(name.encode())
    returned=p.get("stella_window",0)!=token or p.get("stella_run")!=run_tag
    if (partial and not p.get("stella_end")) or (returned and (l.cfg.get("profile_walk_to_task") or p.get("stella_return"))):
        events,meta=load_path_for_feature_meta("potion_station")
        if not events or not _prelude(a):return False
        nv=l.cfg.get("non_vip_movement_path") is True
        mult=resolve_walk_multiplier(meta or {},nv)
        if not _walk(l,events,(mult or (1.22 if nv else 1.))*float((meta or {}).get("speed_multiplier",1))):return False
        checkpoint(uid,{"stella_return":0})
    if partial and not p.get("stella_end"):
        checkpoint(uid,{"stella_end":int(time.time())+60*number(l.cfg,"potion_partial_duration_min",10,1440)})
    cancelled=lambda:not l.ready() or not ordinary_biome(l)
    # Completed calibrated prep owns this recipe for this exact client and run.
    # A changed recipe, new client, or respawn invalidates it. No recipe/title OCR.
    open_recipe=not returned and p.get("stella_slot")==slot and p.get("stella_recipe")==recipe_tag
    if not open_recipe:
        if not a._potion_prep_sequence(Path(name).stem if not simple else name,cancelled,simple):return False
    if cancelled():return False
    if simple:
        target=str(l.cfg.get("potion_auto_target_state","on"))
        a.config.setdefault("potion_auto_target_state",target)
        if target!="none":a._ensure_potion_auto_state(target,cancelled)
        add=a._potion_action_delay("potion_add_wait",.3)
        for k,wait in (("potion_add_everything_button",add),("potion_add_cancel_button",add),
                       ("potion_craft_button",a._potion_action_delay("potion_craft_wait",1))):
            pt=l.cfg.get(k)
            if k=="potion_add_cancel_button" and (not pt or not any(pt)):continue
            if cancelled() or not l.click(pt) or not l.wait(wait):return False
    elif not replay(a,record):return False
    update={"stella_slot":slot,"stella_open":token,"stella_window":token,"stella_run":run_tag,"stella_recipe":recipe_tag}
    if not p.get("stella_switch") or slot!=p.get("stella_slot"):update["stella_switch"]=now
    checkpoint(uid,update)
    return l.ready()


def read_biome(tracker,path):
    from .base_support import biome_label_from_presence,canonical_biome_name
    try:
        with open(path,"rb") as f:
            f.seek(0,2);f.seek(max(0,f.tell()-524288))
            for line in reversed(f.read().splitlines()):
                if b"[BloxstrapRPC]" not in line or b"Equipped" not in line:continue
                label=canonical_biome_name(biome_label_from_presence(line.decode("utf8","ignore")))
                if not label:return ""
                return label if label=="NORMAL" or label in getattr(tracker,"biome_data",{}) else ""
    except OSError:pass
    return ""


def current_biome(l):
    if not l.ready():return ""
    biome=read_biome(l.t,l.w["source"])
    return biome if l.ready() else ""


def autoroll(a):
    import re
    l=a.lease; region=l.cfg.get("autoroll_status_region")
    if not valid_client_region(region,l.rect) or not _points(l,"autoroll_toggle_button"):return False
    biome=current_biome(l)
    if not biome:return False
    raw=a.extract_text_winocr(region)
    norm=re.sub(r"[^a-z]","",(raw or "").lower())
    if norm not in ("off","on","autorolloff","autorollon"):return False
    want_off=biome in (l.cfg.get("auto_roll_biome_list") or [])
    if want_off!=norm.endswith("off"):
        if not l.click(l.cfg["autoroll_toggle_button"],before_click=lambda:current_biome(l)==biome):return False
    if not l.ready():return False
    checkpoint(l.w["identity"][0],{"autoroll_at":int(time.time())});return True


def checkin(a):
    l=a.lease;uid=l.w["identity"][0];region=l.cfg.get("daily_event_popup_region")
    if not valid_client_region(region,l.rect) or not _points(l,"daily_event_check_button","daily_event_close_button"):return False
    checkpoint(uid,{"checkin_at":int(time.time())})
    def visible():
        text=a.extract_text_winocr(region,failure=None)
        return None if text is None else any(s in text.lower() for s in ("reward","reword"))
    if visible() is not True:return False
    for attempt in range(2):
        if attempt:
            if not l.wait(4):return False
            v=visible()
            if v is None:return False
            if not v:break
        if not l.click(l.cfg["daily_event_check_button"]) or not l.wait(.6):return False
        if not l.click(l.cfg["daily_event_close_button"]) or not l.wait(2):return False
        v=visible()
        if v is None:return False
        if not v:break
    else:return False
    if not l.ready():return False
    checkpoint(uid,{"checkin_day":int(time.time()//86400)});return True


def run(l,task,p):
    if not l.ready():return False
    if task=="memory":
        a=Memory(l)
    elif task=="stella":
        a=Stella(l)
    else:a=Actions(l)
    try:
        if task=="autoroll":return autoroll(a)
        if task=="checkin":return checkin(a)
        if task=="memory":return memory(a,p)
        if task=="stella":return stella(a,p)
        if task=="obby":
            if obby(a):
                checkpoint(l.w["identity"][0],{"obby_at":int(time.time())});return True
        return False
    finally:a._bound_profile_device.cleanup()
