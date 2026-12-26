def skip_npc_dialogue(click, wait, *, between, settle):
    for delay in (between, between, settle):
        if not click() or not wait(delay):
            return False
    return True
