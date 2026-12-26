"""Local, foreground-only Quest Board and Eden actions for one calibrated game window."""
import difflib
import re
import time

from .coordinates import valid_client_point, valid_client_region
from .mixin_quest_board import QuestBoardMixin, _match_quest_type
from .profile_tasks import Actions, Device, checkpoint, ordinary_biome, remember_panel, finish_panel


SCHEDULE = {
    "board": ("quest_board_check_interval_minutes", 15),
    "eden_scan": ("eden_check_interval", 2),
    "eden_walk": ("eden_path_interval", 35),
    "eden_contract": ("eden_contract_interval", 3),
}


def eligible(cfg, task):
    if cfg.get("profile_do_"+task) is not True: return False
    if cfg.get("fishing_mode") is True:
        if task in ("eden_walk","eden_contract"):return False
        if task=="board" and cfg.get("quest_board_play_with_fishing") is False:return False
    return True


def due(cfg, progress, now):
    tasks=[]
    for name,(field,default) in SCHEDULE.items():
        try:minutes=float(cfg.get(field,default))
        except (ValueError,TypeError):minutes=default
        if eligible(cfg,name) and now-progress.get(name+"_at",0)>=max(1,min(minutes,1440))*60:
            tasks.append(name)
    return tasks


def _points(l,*keys):
    return all(valid_client_point(l.cfg.get(k),l.rect) for k in keys)


def _chat_parts(a):
    from .mixin_actions import ActionsMixin
    l=a.lease
    box=l.cfg.get("chat_box_ocr_pos")
    tabs=l.cfg.get("chat_tab_ocr_pos")
    if not valid_client_region(box,l.rect) or not valid_client_region(tabs,l.rect):return None
    if not _points(l,"chat_close_button","chat_hover_pos"):return None
    return ActionsMixin._chat_tab_targets(a,box,tabs)


def _chat_state(a, parts):
    if not parts or not a.lease.ready():return None
    if not a._bound_profile_device.mouse_move(*a.config["chat_hover_pos"]) or not a.lease.wait(.45):return None
    text=a.extract_text_winocr(parts[0],preserve_lines=True,failure=None)
    if text is None:return None
    return bool(re.search(r"\b(here|general|friends|server\s+message)\b",text,re.I))


def _close_chat(a):
    parts=_chat_parts(a)
    state=_chat_state(a,parts)
    if state is None:return False
    if not state:return True
    return a.lease.click(a.config["chat_close_button"]) and a.lease.wait(.5)


def _label(text):
    """Recognise the event, not a player mentioning it in the server tab."""
    target="devourer of the void eden has appeared"
    rows=(text or "").splitlines()
    def clean(row):
        row=re.sub(r"^\s*\[server(?: message)?\]\s*:?\s*","",row,flags=re.I)
        if re.search(r"\[[^]]+\]|^[^,]{1,30}:",row):return ""
        return " ".join(re.sub(r"[^a-z0-9 ]"," ",row.lower()).split())
    def match(row):
        if row==target:return True
        return (len(row.split()) in (6,7,8) and "void" in row and ("eden" in row or "edcn" in row)
                and difflib.SequenceMatcher(None,row,target).ratio()>=.88)
    for i,line in enumerate(rows):
        row=clean(line)
        if match(row):return True
        # A long announcement can wrap in a narrow chat. Never join arbitrary messages.
        if (row and i+1<len(rows) and row.startswith("devour") and len(row.split())<7
                and match(row+" "+clean(rows[i+1]))):return True
    return False


def eden_scan(a):
    l=a.lease;parts=_chat_parts(a)
    state=_chat_state(a,parts)
    if state is None:return False
    opened=state
    try:
        if not state:
            if not l.click(l.cfg["chat_close_button"]):return False
            opened=True
            if not l.wait(.65):return False
        if not l.click(parts[1]) or not l.wait(.65):return False
        text=a.extract_text_winocr(l.cfg["chat_box_ocr_pos"],preserve_lines=True,failure=None)
        if text is None or not l.ready():return False
        if _label(text):
            account=l.w["identity"][0]
            prev=checkpoint(account)
            if int(time.time())-prev.get("eden_seen",0)>=300:
                checkpoint(account,{"eden_seen":int(time.time())})
                a.append_log("[Eden] Spawn found in this account's Here tab.")
        return True
    finally:
        if opened and l.ready():l.click(l.cfg["chat_close_button"])


def _validated_route(feature):
    from .custom_path_manager import load_path_for_feature_meta
    events,meta=load_path_for_feature_meta(feature)
    if not isinstance(events,list) or not 1<=len(events)<=3000:return None
    held=set();last=0.
    try:
        for ev in events:
            kind,k,t=ev["type"],ev["key"],float(ev["t"])
            if kind not in ("key_up","key_down") or k not in ("w","a","s","d","space","e") or not last<=t<=90:return None
            if kind=="key_down":held.add(k)
            else:held.discard(k)
            last=t
    except (KeyError,ValueError,TypeError,OverflowError):return None
    return None if held else (events,meta or {})


def _keyboard_route(l,record):
    from .fishing import _run_recorded_events
    from .custom_path_manager import resolve_walk_multiplier
    events,meta=record
    nv=l.cfg.get("non_vip_movement_path") is True
    speed=resolve_walk_multiplier(meta,nv)
    if speed is None:speed=1.22 if nv else 1.
    return _run_recorded_events(events=events,sleep_interruptible=l.wait,should_continue=l.ready,can_run=l.ready,speed_multiplier=speed) and l.ready()


def _prepare_walk(a,eden):
    from .fishing import autoit
    l=a.lease; dev=a._bound_profile_device
    if not _points(l,"collections_button","exit_collections_button") or not _chat_parts(a):return False
    if not _close_chat(a):return False
    for cmd,delay in (("{ESC}",1.25),("r",1.25),("{ENTER}",5)):
        if not dev.send(cmd) or not l.wait(delay):return False
    if not _close_chat(a):return False
    for key in ("collections_button","exit_collections_button"):
        if not l.click(l.cfg[key]) or not l.wait(.65):return False
    x,y=l.cfg["exit_collections_button"]
    end=(x,min(y+max(1,round(l.rect[3]*75/1080)),l.rect[1]+l.rect[3]-1))
    if not dev.mouse_move(x,y) or not l.ready():return False
    autoit.mouse_down("right")
    try:
        if not l.wait(.45) or not dev.mouse_move(*end) or not l.wait(.45):return False
    finally:
        autoit.mouse_up("right")
    if eden:
        for key,duration in (("I",4.),("O",1.05)):
            if not l.ready():return False
            autoit.send("{"+key+" down}")
            try:
                if not l.wait(duration):return False
            finally:autoit.send("{"+key+" up}")
            if not l.wait(.3):return False
    return l.ready()


class Board(Actions,QuestBoardMixin):
    def _feature_walk_prelude(self,label):
        return self.lease.ready()
    def _is_fishing_active(self):
        return False
    def _qb_sleep(self,seconds,*_):
        return self.lease.wait(seconds)
    def _qb_walk_to_board(self):
        l=self.lease
        if not _points(l,"quest_board_accept_button","quest_board_claim_button","quest_board_close_button",
                "quest_board_right_arrow","quest_board_dismiss_button") or not valid_client_region(l.cfg.get("quest_board_ocr_region"),l.rect):
            return False
        # Navigation is calibrated. The common processor reads only quest state.
        if l.cfg.get("profile_walk_to_task"):
            route=_validated_route("quest_board")
            if not route or not _prepare_walk(self,False) or not _keyboard_route(l,route):return False
        elif not _close_chat(self):return False
        if not self._bound_profile_device.send("e"):return False
        remember_panel(l,l.cfg["quest_board_close_button"])
        return l.wait(1.)

    def _qb_close_board(self, ready=None):
        # The board interaction belongs to this lease.
        finish_panel(self.lease)



def eden_walk(a):
    l=a.lease
    route=_validated_route("eden")
    if not route or not ordinary_biome(l):return False
    if not _prepare_walk(a,True):return False
    if not a.item("portable crack",allowed=lambda:ordinary_biome(l)) or a._fishing_panel_pending:return False
    if not l.wait(10) or not ordinary_biome(l):return False
    return _keyboard_route(l,route)


def eden_contract(a):
    l=a.lease
    required=l.cfg.get("eden_contract_button")
    if not valid_client_point(required,l.rect):return False
    points=[required]
    for key in ("eden_contract_extra1_button","eden_contract_extra2_button"):
        p=l.cfg.get(key)
        if not p or not any(p):continue
        if not valid_client_point(p,l.rect):return False
        points.append(p)
    if not ordinary_biome(l) or not _close_chat(a):return False
    for _ in range(4):
        if not a._bound_profile_device.send("e") or not l.wait(.3):return False
    for _ in range(7):
        for p in points:
            if not l.click(p) or not l.wait(.25):return False
        if not l.wait(.5):return False
    return l.ready()


def after_return(l):
    """Use the same stabilization and wheel command as the main player."""
    from .fishing import win32gui,autoit
    if not l.wait(.6) or not l.ready():return "interrupted"
    x,y,width,height=l.rect
    point=(x+width//2,y+height//2)
    # A transient overlay must not redirect the wheel to another window.
    for attempt in range(4):
        if not l.ready():return "interrupted"
        if win32gui.WindowFromPoint(point)==l.w["hwnd"]:break
        if attempt==3:return "skipped"
        if not l.wait(.3):return "interrupted"
    if win32gui.GetCursorPos()!=point and not Device(l).mouse_move(*point):return "interrupted"
    if not l.ready() or point!=win32gui.GetCursorPos() or win32gui.WindowFromPoint(point)!=l.w["hwnd"]:return "interrupted"
    autoit.mouse_wheel("down",3)
    return "adjusted"


def after_return_graphics(lease):
    """Reuse the optional Roblox Settings workflow with profile-owned input."""
    from .roblox_graphics import REFERENCE_REGIONS, recognize_words, set_minimum_graphics
    from .coordinates import screenshot_region
    if not lease.cfg.get("min_graphics_on_reconnect"):
        return "disabled"
    try:
        import asyncio
        import winocr
    except ImportError:
        return "OCR unavailable"
    region=lease.cfg.get("roblox_graphics_ocr_region")
    if not region or list(region)==[0,0,0,0]:
        region=REFERENCE_REGIONS.get(tuple(lease.rect))
    if not valid_client_region(region,lease.rect,minimum=(780,650)):
        return "calibrate the Settings panel"
    left,top,_,_=region
    deadline=time.monotonic()+32
    device=Device(lease)
    def active():
        return lease.ready() and time.monotonic()<deadline
    def view():
        if not active():raise OSError("Profile window changed.")
        frame=screenshot_region(region)
        if frame is None or frame.size!=tuple(region[2:]) or not active():raise OSError("Incomplete Settings capture.")
        return frame,recognize_words(frame,winocr,asyncio)
    def click(x,y):
        if not active() or not lease.click((left+x,top+y)):return False
        return active() and device.mouse_move(left+220,top+8)
    def scroll(direction,x,y):
        return active() and device.mouse_move(left+x,top+y) and lease.wait(.06) and device.mouse_wheel(direction,1)
    try:
        return set_minimum_graphics(view=view,click=click,scroll=scroll,
            toggle_menu=lambda:active() and device.send("{ESC}"),
            pause=lambda:lease.wait(.46) and active(),active=active)
    except (OSError,ValueError,RuntimeError,ImportError):
        return "interrupted"
    finally:
        device.cleanup()


def run(l,task):
    if task not in SCHEDULE or not eligible(l.cfg,task) or not l.ready():return False
    a=Board(l) if task=="board" else Actions(l)
    try:
        if task=="board":
            result=a.process_quest_board()
            ok=result.get("action")=="ok" and l.ready()
            if ok:a.append_log("[QuestBoard] "+result["detail"])
        else:
            ok={"eden_scan":eden_scan,"eden_walk":eden_walk,"eden_contract":eden_contract}[task](a)
        if ok:checkpoint(l.w["identity"][0],{task+"_at":int(time.time())})
        return bool(ok)
    finally:a._bound_profile_device.cleanup()
