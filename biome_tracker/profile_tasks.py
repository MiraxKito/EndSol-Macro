"""Optional foreground tasks on an already-open secondary. State and input belong to one lease."""
import json
import os
from pathlib import Path
import tempfile
import threading
import time


TOGGLES={"sales":"profile_do_sales","merchant":"profile_do_merchant","items":"profile_do_items","quests":"profile_do_quests",**{k:"profile_do_"+k for k in ("board","eden_scan","eden_walk","eden_contract","memory","obby","stella","checkin","autoroll","biomes","merchant_chat","chat_close","paths")}}
# Keys exposed by the profile form; each edits only this account.
LIMITS={
    "fishing_sell_after_x_fish":(1,10000,30),"fishing_sell_how_many_fish":(1,100,1),
    "profile_merchant_minutes":(1,1440,30),"fishing_merchant_every_x_fish":(1,10000,10),
    "profile_item_minutes":(1,1440,30),"fishing_br_sc_every_x_fish":(1,10000,10),
    "auto_claim_interval":(1,1440,30),"jake_craft_interval_min":(1,1440,5),
    "quest_board_check_interval_minutes":(1,1440,15),"eden_check_interval":(1,1440,2),
    "eden_path_interval":(1,1440,35),"eden_contract_interval":(1,1440,3),"obby_claim_interval":(1,1440,15),"potion_partial_interval_min":(1,1440,60),"potion_partial_duration_min":(1,1440,10),"potion_switch_interval":(1,86400,60),
}


def controls(cfg):
    fields=[
        ("profile_do_sales","fishing_sell_after_x_fish"),("profile_do_sales","fishing_sell_how_many_fish"),
        ("profile_do_merchant","fishing_merchant_every_x_fish" if cfg.get("fishing_use_merchant_every_x_fish") else "profile_merchant_minutes"),
        ("profile_do_items","fishing_br_sc_every_x_fish" if cfg.get("fishing_use_br_sc_every_x_fish") else "profile_item_minutes"),
        ("enable_jake_craft","jake_craft_interval_min"),("profile_do_quests","auto_claim_interval"),
        ("profile_do_obby","obby_claim_interval"),("profile_do_board","quest_board_check_interval_minutes"),("profile_do_eden_scan","eden_check_interval"),
        ("profile_do_eden_walk","eden_path_interval"),("profile_do_eden_contract","eden_contract_interval")]
    if cfg.get("potion_occupancy")=="partial":fields.extend([("profile_do_stella","potion_partial_interval_min"),("profile_do_stella","potion_partial_duration_min")])
    if cfg.get("enable_potion_switching") and cfg.get("potion_occupancy")!="partial":fields.append(("profile_do_stella","potion_switch_interval"))
    result={}
    for flag,k in fields:
        if cfg.get(flag) is not True:continue
        low,high,default=LIMITS[k]
        result[k]=number(cfg,k,default,high)
    return result


OPTIONS={
    "jake_craft_mode":("enable_jake_craft","scheduled",("full","scheduled")),
    "potion_craft_mode":("profile_do_stella","recording",("simple","recording")),
    "potion_occupancy":("profile_do_stella","full",("full","partial")),
    "potion_auto_target_state":("profile_do_stella","on",("none","off","on","on_craft")),
    "enable_potion_switching":("profile_do_stella",False,()),
    **{key:("profile_do_stella","",()) for key in ("potion_simple_name","selected_potion_file","potion_file_1","potion_file_2","potion_file_3")},
    "use_float_aura":("profile_do_obby",False,()),"float_aura_name":("profile_do_obby","",()),
    "fishing_equip_aura_before_movement":("fishing_mode",False,()),"fishing_movement_aura_name":("fishing_mode","",()),
    "memory_match_play_on_fishing":("profile_do_memory",True,()),
    "reset_on_rare":("profile_do_biomes",False,()),"enable_buff_glitched":("profile_do_biomes",False,()),
    "teleport_back_to_limbo":("profile_do_biomes",False,()),"auto_merchant_in_limbo":("profile_do_merchant",False,())
}


def option_valid(key,value):
    if key not in OPTIONS:return False
    _,default,choices=OPTIONS[key]
    if type(default) is bool:return type(value) is bool
    if not isinstance(value,str) or len(value)>120 or any(not c.isprintable() for c in value):return False
    if choices:return value in choices
    if key=="selected_potion_file" or key.startswith("potion_file_"):
        return not any(c in value for c in ("/",chr(92),":")) and value not in (".","..")
    return True


def options(cfg):
    return {k:cfg.get(k,d) for k,(flag,d,_) in OPTIONS.items() if cfg.get(flag) is True}


_LOCK=threading.RLock()


def checkpoint(account, updates=None, base=None):
    from .open_profiles import uid
    from .config import APPDATA_BASE
    if not uid(account): raise ValueError("Invalid account.")
    folder=Path(base or APPDATA_BASE)/"account_profiles"
    path=folder/("progress-"+account+".json")
    keys={"sale_base","merchant_at","items_at","quests_at","exchange_count","item_index","merchant_base","items_base","merchant_Mari","merchant_Jester","merchant_Rin","board_at","eden_scan_at","eden_walk_at","eden_contract_at","eden_seen","memory_hold","memory_retry","memory_at","memory_pairs","obby_at","stella_end","stella_at","stella_window","stella_slot","stella_switch","checkin_day","checkin_at","autoroll_at","biome_key","biome_stage","pop_index","biome_done","merchant_chat_at","merchant_chat_base","merchant_chat_seen","was_rare","limbo_pending","chat_close_at"}
    keys.update("visited_"+name for name in ("Mari","Rin","Jester"))
    keys.update(("biome_serial","stella_recipe","stella_run","stella_open","stella_return","memory_window","memory_turns","memory_finished",
                 "sc_at","br_at","crack_at","bs_next_at",
                 "periodical_aura_at","periodical_inventory_at",
                 "periodical_aura_attempt_at","periodical_inventory_attempt_at"))
    with _LOCK:
        data={}
        if folder.is_symlink() or path.is_symlink(): raise ValueError("Invalid profile folder.")
        if path.exists():
            if path.stat().st_size>2048: raise ValueError("Invalid profile progress.")
            raw=json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw,dict): raise ValueError("Invalid profile progress.")
            data={k:v for k,v in raw.items() if k in keys and type(v) is int and 0<=v<=2**53}
        if updates:
            if any(k not in keys or type(v) is not int or not 0<=v<=2**53 for k,v in updates.items()):
                raise ValueError("Invalid profile progress.")
            folder.mkdir(parents=True,exist_ok=True)
            data.update(updates)
            tmp=None
            try:
                with tempfile.NamedTemporaryFile(mode="w",dir=folder,prefix=".task-",delete=False,encoding="utf-8") as f:
                    tmp=Path(f.name);json.dump(data,f);f.flush();os.fsync(f.fileno())
                os.replace(tmp,path)
            finally:
                if tmp: tmp.unlink(missing_ok=True)
        return data


def now_seconds():
    return int(time.time())


def number(cfg,k,default,hi):
    try:return max(1,min(hi,int(cfg.get(k,default))))
    except (ValueError,TypeError,OverflowError):return default


def _panel_key(lease):
    # All pending close actions are tied to the exact Player in the current run.
    return (getattr(lease.t,"_journal_run_id",None),lease.w.get("identity"),lease.w.get("pid"),
            lease.w.get("birth"),lease.w.get("hwnd"),lease.w.get("source"),tuple(lease.rect))

def remember_panel(lease, point):
    from .coordinates import valid_client_point
    if not valid_client_point(point,lease.rect):return
    registry=vars(lease.t).setdefault("_profile_pending_panels",{})
    registry[lease.w["identity"][0]]=(_panel_key(lease),tuple(point))

def forget_panel(lease, point):
    registry = vars(lease.t).get("_profile_pending_panels", {})
    account = lease.w["identity"][0]
    if registry.get(account) == (_panel_key(lease), tuple(point)):
        registry.pop(account, None)


def finish_panel(lease, *, settle=.35):
    registry=vars(lease.t).get("_profile_pending_panels",{})
    account=lease.w["identity"][0]
    pending=registry.get(account)
    if not pending:return True
    key,point=pending
    if key!=_panel_key(lease):
        registry.pop(account,None)
        return True
    if not lease.ready() or not lease.click(point):return False
    registry.pop(account,None)
    return lease.wait(settle)

def _normal_due(cfg, progress, now):
    """Use ordinary controls/intervals; full fishing owns all catch thresholds."""
    from . import profile_world, profile_games
    if cfg.get("enable_idle_mode") or cfg.get("fishing_on_spot"):
        return []
    result=[]
    fishing=bool(cfg.get("fishing_mode"))
    def elapsed(key, seconds):
        return now-progress.get(key,0)>=seconds
    if not fishing:
        for enabled, task, timer, interval, default in (
                ("teleport_portable_crack","portable_crack","crack_at","portable_crack_interval",3),
                ("merchant_teleporter","merchant","merchant_at","mt_duration",1),
                ("strange_controller","strange_controller","sc_at","sc_duration",15),
                ("biome_randomizer","biome_randomizer","br_at","br_duration",30)):
            if cfg.get(enabled) and elapsed(timer,60*number(cfg,interval,default,1440)):
                result.append(task)
        if cfg.get("biome_selector") is True and now >= progress.get("bs_next_at", 0):
            result.append("biome_selector")
        if cfg.get("merchant_ocr") and elapsed("merchant_chat_at",number(cfg,"merchant_ocr_interval",60,86400)):
            result.append("merchant_chat")
    if cfg.get("auto_claim_daily_quests") and elapsed("quests_at",60*number(cfg,"auto_claim_interval",30,1440)):
        result.append("quests")
    if cfg.get("auto_chat_close") and elapsed("chat_close_at",60):
        result.append("chat_close")
    return result+profile_world.due(cfg,progress,now)+profile_games.due(cfg,progress,now)


def due(cfg,progress,fish,now):
    if cfg.get("_full_profile_runtime"):
        return _normal_due(cfg,progress,now)
    result=[]
    if cfg.get(TOGGLES["sales"]) is True and fish-progress.get("sale_base",0)>=number(cfg,"fishing_sell_after_x_fish",30,10000):
        result.append("sales")
    for task,enabled,step,minutes in (
        ("merchant","fishing_use_merchant_every_x_fish","fishing_merchant_every_x_fish","profile_merchant_minutes"),
        ("items","fishing_use_br_sc_every_x_fish","fishing_br_sc_every_x_fish","profile_item_minutes"),
        ("quests",None,None,"auto_claim_interval")):
        if cfg.get(TOGGLES[task]) is not True:continue
        if task=="items" and not item_names(cfg) and not (cfg.get("biome_selector") or cfg.get("fishing_use_bs_every_x_fish")):continue
        if enabled and (cfg.get(enabled) is True or task=="items" and cfg.get("fishing_use_bs_every_x_fish") is True):
            if fish-progress.get(task+"_base",0)<number(cfg,step,10,10000):continue
        elif now-progress.get(task+"_at",0)<60*number(cfg,minutes,30,1440):
            continue
        result.append(task)
    from . import profile_world
    from . import profile_games
    if cfg.get("profile_do_chat_close") is True and now-progress.get("chat_close_at",0)>=60:result.append("chat_close")
    if cfg.get("profile_do_merchant_chat") is True:
        if cfg.get("fishing_use_merchant_ocr_every_x_fish"):
            chat_due=fish-progress.get("merchant_chat_base",0)>=number(cfg,"fishing_merchant_ocr_every_x_fish_amt",10,10000)
        else:chat_due=now-progress.get("merchant_chat_at",0)>=60*number(cfg,"profile_merchant_minutes",30,1440)
        if chat_due:result.append("merchant_chat")
    return result+profile_world.due(cfg,progress,now)+profile_games.due(cfg,progress,now)


def ordinary_biome(lease):
    """Use only the selected account's newest presence. Unclear is not permission to change a biome."""
    from .base_support import biome_label_from_presence,canonical_biome_name,rare_biomes
    import re
    if not lease.ready():return False
    try:
        info=os.stat(lease.w["source"])
        stamp=(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)
        cached=getattr(lease,"biome_cache",None)
        if cached and cached[0]==stamp:return bool(cached[1]) and lease.ready()
        lease.biome_cache=(stamp,False)
        with open(lease.w["source"],"rb") as f:
            f.seek(0,2);f.seek(max(0,f.tell()-524288))
            lines=f.read().splitlines()
        for raw in reversed(lines):
            if b"[BloxstrapRPC]" not in raw or not re.search(br'"state"\s*:\s*"Equipped',raw):continue
            label=canonical_biome_name(biome_label_from_presence(raw.decode("utf-8","ignore")))
            if not label:return False
            disabled=lease.cfg.get("disabled_biomes_br_sc") or []
            ordinary=(label not in {*rare_biomes,*disabled} and getattr(lease.t,"biome_data",{}).get(label,{}).get("category")!="rare"
                      and (label=="NORMAL" or label in getattr(lease.t,"biome_data",{})))
            lease.biome_cache=(stamp,ordinary)
            return ordinary and lease.ready()
    except (OSError,ValueError,TypeError):
        return False
    return False


def br_sc_allowed(lease):
    # Match the ordinary BR/SC exclusions, not an independent list of biomes.
    from .profile_games import current_biome
    from .biome_selector import at_selected_biome
    label = current_biome(lease)
    return bool(label and not at_selected_biome(lease.cfg, label, lease.cfg.get("fishing_mode"))
                and label not in ("GLITCHED", "DREAMSPACE", "CYBERSPACE")
                and label not in (lease.cfg.get("disabled_biomes_br_sc") or []))


def item_names(cfg):
    pair = [("biome_randomizer","biome randomizer"), ("strange_controller","strange controller")]
    if cfg.get("fishing_use_bs_every_x_fish" if cfg.get("fishing_mode") else "biome_selector") is True:
        pair.reverse()
    return [v for k,v in pair + [("teleport_portable_crack","portable crack")] if cfg.get(k) is True]


class Device:
    def __init__(self,lease):
        self.lease=lease
        self.held=set()

    def send(self,key):
        from .fishing import autoit
        l=self.lease
        key=str(key)
        down={"{E down}":"{E up}","{SHIFTDOWN}":"{SHIFTUP}"}
        if key in down.values():
            if key not in self.held:return False
            try:autoit.send(key)
            finally:self.held.discard(key)
            return True
        if not l.ready():return False
        if key in down:self.held.add(down[key])
        autoit.send(key)
        return True

    def cleanup(self):
        for key in tuple(self.held):
            self.send(key)

    def mouse_move(self,x,y,speed=3):
        from .coordinates import valid_client_point
        from .fishing import autoit,win32gui
        p=(int(x),int(y));l=self.lease
        if not l.ready() or not valid_client_point(p,l.rect) or win32gui.WindowFromPoint(p)!=l.w["hwnd"]:
            l.revoked=True
            return False
        if win32gui.GetCursorPos()!=p:autoit.mouse_move(*p,speed=1 if speed==1 else 3)
        if not l.ready() or win32gui.GetCursorPos()!=p or win32gui.WindowFromPoint(p)!=l.w["hwnd"]:
            l.revoked=True
            return False
        return True

    def mouse_wheel(self,direction,count):
        from .fishing import autoit,win32gui
        if self.lease.ready() and win32gui.WindowFromPoint(win32gui.GetCursorPos())==self.lease.w["hwnd"]:
            autoit.mouse_wheel(direction,int(count))
            return True
        self.lease.revoked=True
        return False

    def mouse_click(self,button,x,y,*args,**kwargs):
        if button!="left" or not self.lease.click((x,y)):
            self.lease.revoked=True
            return False
        return True


class Actions:
    """Expose only the small subset of normal shop/inventory operations a secondary needs."""
    def __init__(self,lease):
        self.lease=lease
        self.config=dict(lease.cfg)
        self._bound_profile_device=Device(lease)
        self._fishing_panel_pending=None
        self._detection_gen=1
        self._reconnect_generation=0
        self.reconnecting_state=self.auto_pop_state=False
        self.last_merchant_sent={}
        progress=checkpoint(lease.w["identity"][0])
        self._merchant_visit_times={k:progress["visited_"+k] for k in ("Mari","Rin","Jester") if "visited_"+k in progress}
        self.config["jester_exchange_count"]=progress.get("exchange_count",0)
        self.config["merchant_counts"]={name:progress.get("merchant_"+name,0) for name in ("Mari","Rin","Jester")}
        self.local_merchant=None

    @property
    def detection_running(self):return self.lease.ready()
    def _game_ready_for_actions(self):return self.lease.ready()
    def _input_session_key(self):
        l=self.lease
        return (l.w["hwnd"],l.w["pid"],l.w["birth"],l.rect) if l.ready() else None
    def _find_roblox_hwnds(self):return [self.lease.w["hwnd"]] if self.lease.ready() else []
    def _preferred_main_hwnd(self,windows):return self.lease.w["hwnd"] if self.lease.w["hwnd"] in windows else None
    def is_roblox_focused(self):return self.lease.ready()
    def activate_roblox_window(self):return self.lease.ready()
    def _owns_fishing_callback(self):return True
    def _fishing_item_allowed(self):return self.lease.ready()
    def _biome_action_pending(self):
        lease=self.lease
        return not lease.ready() or (getattr(lease,"preemptible",False) and lease.yield_requested())
    def _merchant_wait(self,seconds,cancelled):
        if cancelled():return False
        return self.lease.wait(seconds) and not cancelled()
    def _safe_type_text(self,value,*,ready=None,whole=True):
        from .base_support import send_game_text
        ok=lambda:self.lease.ready() and (not ready or ready())
        return ok() and send_game_text(value,ready=ok,whole=whole) is not False and ok()
    def Global_MouseClick(self,x,y,*,expected_hwnd=None,before_click=None,focus_delay=None,**kwargs):
        if expected_hwnd not in (None,self.lease.w["hwnd"]):return False
        return self.lease.click((x,y),before_click=before_click)
    def extract_text_winocr(self,region,*,screenshot=None,preserve_lines=False,language="en",failure="",scale=3):
        from .coordinates import valid_client_region,screenshot_region
        l=self.lease
        if not l.ready() or not valid_client_region(region,l.rect):return failure
        crop=screenshot if screenshot is not None else screenshot_region(region)
        if crop.size!=tuple(region[2:]) or not l.ready():return failure
        options={"scale":scale} if scale!=3 else {}
        label=l.t.extract_text_winocr(region,screenshot=crop,preserve_lines=preserve_lines,language=language,failure=failure,**options)
        return label if l.ready() else failure

    def append_log(self,text):self.lease.t.append_log("[Profile "+self.lease.w["identity"][0]+"] "+text)
    def error_logging(self,exc,context):self.append_log("Profile action interrupted: "+type(exc).__name__)
    def _log_item_postponed(self,item,reason):self.append_log("[Items] "+str(item)+": "+str(reason))
    def _merchant_detail(self,message):
        if self.lease.t.config.get("enable_detailed_logs"):self.append_log("[Merchant] "+message)
    def _notify_merchant_arrival(self,name,*args,**kwargs):
        self.local_merchant=name
        return True
    def save_config(self):
        data={"exchange_count":max(0,int(self.config.get("jester_exchange_count",0)))}
        data.update({"merchant_"+k:int(v) for k,v in self.config["merchant_counts"].items() if k in ("Mari","Rin","Jester")})
        checkpoint(self.lease.w["identity"][0],data)
    def _inventory_visible(self):
        from .mixin_actions import ActionsMixin
        return ActionsMixin._inventory_visible(self)
    def _owned_window_close_visible(self,point):
        from .mixin_actions import ActionsMixin
        return ActionsMixin._owned_window_close_visible(self,point)
    def _ocr_first_slot_matches(self,item,*,strict=False):
        from .mixin_actions import ActionsMixin
        return ActionsMixin._ocr_first_slot_matches(self,item,strict=strict)
    def _merchant_dialogue_at(self,*args,**kwargs):
        from .mixin_actions import ActionsMixin
        return ActionsMixin._merchant_dialogue_at(self,*args,**kwargs)

    def item(self,item,allowed=None,*,quantity=1,on_used=None,opens_selector=False):
        from .coordinates import valid_client_point,valid_client_region
        from .field_input import replace_field_text
        from .mixin_actions import ActionsMixin
        if type(quantity) is not int or not 1<=quantity<=9999999:return False
        if not all(valid_client_point(self.config.get(k),self.lease.rect) for k in (
                "inventory_menu","items_tab","search_bar","first_item_inventory_slot_pos","amount_box","use_button","inventory_close_button")):
            return False
        if self.config.get("enable_ocr_failsafe") and not valid_client_region(self.config.get("first_item_slot_ocr_pos"),self.lease.rect):return False
        if not finish_panel(self.lease):return False
        return ActionsMixin._use_inventory_item_locked(self,item,allowed=allowed or (lambda:not self._biome_action_pending()),
            replace=replace_field_text,fishing=True,quantity=quantity,on_used=on_used,opens_selector=opens_selector)


def _replay_sale(lease, *, speed_multiplier=1, **_):
    """The Captain route uses a camera drag. Only release what this turn pressed."""
    from .fishing import WALK_TO_SELL_FISH_EVENTS,autoit,win32gui,_autoit_key_down,_autoit_key_up
    from .custom_path_manager import refit_path_events
    from .coordinates import valid_client_point
    events=refit_path_events(WALK_TO_SELL_FISH_EVENTS,{"client_rect":[0,0,1920,1080]},current=lease.rect)
    if not events or not lease.ready():return False
    device=Device(lease)
    keys=set();buttons=set()
    last=due_time=0.;start=time.monotonic()
    try:
        for ev in events:
            kind=ev.get("type");key=str(ev.get("key","")).lower()
            moment=float(ev["t"])
            if not last<=moment<=90:return False
            dt=moment-last
            if kind in ("key_up","key_down") and key in ("w","a","s","d"):dt*=speed_multiplier
            due_time+=dt;last=moment
            if not lease.wait(max(0.,start+due_time-time.monotonic())):return False
            if kind in ("key_up","key_down"):
                if key not in {"w","a","s","d","space","e"}:return False
                if kind=="key_down":keys.add(key);_autoit_key_down(key)
                else:_autoit_key_up(key);keys.discard(key)
            elif kind in ("mouse_move","mouse_down","mouse_up"):
                pos=int(ev["x"]),int(ev["y"])
                if not valid_client_point(pos,lease.rect) or not device.mouse_move(*pos):return False
                if kind=="mouse_move":continue
                if ev.get("button")!="right" or not lease.ready() or win32gui.WindowFromPoint(pos)!=lease.w["hwnd"]:return False
                if kind=="mouse_down":buttons.add("right");autoit.mouse_down("right")
                else:autoit.mouse_up("right");buttons.discard("right")
            else:return False
        return lease.ready()
    finally:
        for key in keys:_autoit_key_up(key)
        for button in buttons:autoit.mouse_up(button)


def sale(lease,fish, *, count=None, raw=False, progress=None):
    from .coordinates import valid_client_point,screenshot_region
    from .captain_sale import capture_plan,inspect_sale
    from .fishing import load_fishing_config,_run_sell_fish_sequence
    from .fishing import win32gui
    cfg=load_fishing_config(lease.cfg)
    from .profile_games import movement_aura
    keys=("collections_button","exit_collections_button","fishing_flarg_dialogue_box","fishing_shop_open_button",
          "fishing_shop_sell_tab","fishing_shop_first_fish","fishing_shop_sell_all_button",
          "fishing_confirm_sell_all_button","fishing_shop_close_button")
    if not all(valid_client_point(lease.cfg.get(k),lease.rect) for k in keys):return False
    if count is None:
        count=number(lease.cfg,"fishing_sell_how_many_fish",1,100000)
    confirmed=tuple(cfg["fishing_confirm_sell_all_button"])
    opened=tuple(cfg["fishing_shop_open_button"])
    closed=tuple(cfg["fishing_shop_close_button"])
    def verify(point):
        if not lease.ready() or win32gui.WindowFromPoint(tuple(point))!=lease.w["hwnd"]:return False
        region,scale=capture_plan(point,lease.rect)
        raw=screenshot_region(region)
        return raw is not None and raw.size==tuple(region[2:]) and inspect_sale(raw,region,scale,point)[0] and lease.ready()
    def click(point):
        ok=lease.click(point)
        if ok and tuple(point)==confirmed:
            checkpoint(lease.w["identity"][0],{"sale_base":fish})
        elif ok and tuple(point)==opened:
            remember_panel(lease,closed)
        elif ok and tuple(point)==closed:
            forget_panel(lease,closed)
        return ok
    from .profile_world import _close_chat
    actor=Actions(lease)
    try:
        result=_run_sell_fish_sequence(cfg=cfg,fish_sell_count=count,progress=progress,sleep_interruptible=lease.wait,
            should_continue=lease.ready,can_run=lease.ready,click_point=click,
            close_chat_fn=(lambda: _close_chat(actor)) if lease.cfg.get("_full_profile_runtime") else None,
            sale_route=lambda **kw:_replay_sale(lease,**kw),sell_confirmation_visible_cb=verify,
            movement_aura=lambda **kw:movement_aura(actor) if cfg.get("fishing_equip_aura_before_movement") else True)
        return result if raw else result is True
    finally:
        actor._bound_profile_device.cleanup()


def quests(lease):
    from .coordinates import valid_client_point
    keys=("quest_menu","quest1_button","quest2_button","quest3_button","claim_quest_button","inventory_close_button")
    points={k:lease.cfg.get(k) for k in keys}
    if not all(valid_client_point(p,lease.rect) for p in points.values()) or not finish_panel(lease):return False
    if not lease.click(points["quest_menu"]):return False
    remember_panel(lease,points["inventory_close_button"])
    try:
        if not lease.wait(1):return False
        for k in keys[1:4]:
            if not lease.click(points[k]) or not lease.wait(.5):return False
            if not lease.click(points["claim_quest_button"]) or not lease.wait(.5):return False
        return True
    finally:
        finish_panel(lease)


def run(lease, task, fish, progress):
    from . import profile_world
    from . import profile_games,profile_events
    if task=="chat_close":return profile_events.chat_close(lease)
    if task=="paths":return profile_events.user_path(lease)
    if task=="biomes":return profile_events.biome_action(lease)
    if task=="merchant_chat":return profile_events.merchant_chat(lease,fish)
    if task in profile_games.TASKS:return profile_games.run(lease,task,progress)
    if task in profile_world.SCHEDULE:return profile_world.run(lease,task)
    if task=="sales":return sale(lease,fish)
    account=lease.w["identity"][0]
    now=int(time.time())
    if task=="quests":
        if not quests(lease):return False
        checkpoint(account,{"quests_at":now})
        return True
    if task not in ("items","merchant","portable_crack","strange_controller","biome_randomizer","biome_selector"):return False
    a=Actions(lease)
    try:
        if task=="biome_selector":
            return selector_visit(a).submitted
        if task in ("portable_crack","strange_controller","biome_randomizer"):
            name,timer={"portable_crack":("portable crack","crack_at"),
                        "strange_controller":("strange controller","sc_at"),
                        "biome_randomizer":("biome randomizer","br_at")}[task]
            allowed=(lambda:br_sc_allowed(lease)) if task!="portable_crack" else lease.ready
            if not allowed():
                return False
            return a.item(name,allowed=allowed,on_used=lambda:checkpoint(account,{timer:now}))
        if task=="items":
            names=item_names(lease.cfg)
            has_selector=lease.cfg.get("fishing_use_bs_every_x_fish" if lease.cfg.get("fishing_mode") else "biome_selector") is True
            if not names and not has_selector:return False
            index=progress.get("item_index",0)%len(names) if names else 0
            for i in range(index,len(names)):
                def allowed():
                    return ordinary_biome(lease) and (not has_selector or names[i]=="portable crack" or br_sc_allowed(lease))
                if not allowed() or not a.item(names[i],allowed=allowed):return False
                if i+1==len(names):
                    checkpoint(account,{"items_at":now,"items_base":fish,"item_index":0})
                else:
                    checkpoint(account,{"item_index":i+1})
                if a._fishing_panel_pending:return False
            if has_selector:
                if not selector_visit(a).submitted and not names:
                    return False
                checkpoint(account,{"items_at":now,"items_base":fish,"item_index":0})
            return True
        return merchant_visit(a,fish)[1]
    finally:
        a._bound_profile_device.cleanup()


def selector_visit(actor):
    from .biome_selector import SelectorResult, biome_allowed, run_on_actor
    from .base_support import rare_biomes
    from .profile_games import current_biome
    lease=actor.lease
    account=lease.w["identity"][0]
    cfg=lease.cfg
    fishing=bool(cfg.get("fishing_mode"))
    flag="fishing_use_bs_every_x_fish" if fishing else "biome_selector"
    if cfg.get(flag) is not True or now_seconds() < checkpoint(account).get("bs_next_at", 0):
        return SelectorResult("cooldown")
    def allowed():
        return (lease.ready() and not actor._biome_action_pending() and cfg.get(flag) is True
                and cfg.get("bs_drive") == actor.config.get("bs_drive")
                and biome_allowed(cfg,current_biome(lease),getattr(lease.t,"biome_data",{}),rare_biomes))
    if not allowed():
        return SelectorResult("blocked")
    result=run_on_actor(actor,open_item=lambda:actor.item("biome selector",allowed=allowed,opens_selector=True),
                        allowed=allowed,fishing=fishing)
    checkpoint(account,{"bs_next_at":now_seconds()+result.retry_seconds})
    actor.append_log(f"[Items] Biome Selector: {result.status}.")
    return result


def merchant_visit(actor, fish):
    """Return whether the teleporter was used and whether the visit completed."""
    from .mixin_actions import ActionsMixin
    from .coordinates import valid_client_point, valid_client_region
    lease=actor.lease
    account=lease.w["identity"][0]
    if not all(valid_client_point(lease.cfg.get(key),lease.rect) for key in
            ("merchant_dialogue_box","merchant_leave_button")):
        return False,False
    if not valid_client_region(lease.cfg.get("merchant_name_ocr_pos"),lease.rect):
        return False,False
    if not actor.item("merchant teleporter"):
        return False,False
    checkpoint(account,{"merchant_at":now_seconds(),"merchant_base":fish})
    if actor._fishing_panel_pending or not lease.wait(1.25):
        return True,False
    try:
        completed=ActionsMixin.Merchant_Handler(actor) is True
    finally:
        stamps={"visited_"+key:int(value) for key,value in actor._merchant_visit_times.items() if key in ("Mari","Rin","Jester")}
        if stamps: checkpoint(account,stamps)
    if not lease.cfg.get("fishing_mode") and lease.cfg.get("auto_merchant_in_limbo") and lease.ready() and not actor._fishing_panel_pending:
        actor.item("portable crack", allowed=lambda:ordinary_biome(lease))
    return True,completed
