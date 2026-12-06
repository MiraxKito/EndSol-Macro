from .mixin_lifecycle import LifecycleMixin
from .mixin_config import ConfigMixin
from .mixin_detection import DetectionMixin
from .mixin_actions import ActionsMixin
from .mixin_webhook import WebhookMixin
from .mixin_remote import RemoteMixin
from .mixin_recorder import RecorderMixin
from .mixin_memory_match import MemoryMatchMixin
from .mixin_quest_board import QuestBoardMixin
from .mixin_extras import ExtrasMixin
from .jake_craft import JakeCraftMixin

class LegacyBiomeTracker(
    LifecycleMixin,
    ConfigMixin,
    DetectionMixin,
    ActionsMixin,
    WebhookMixin,
    RemoteMixin,
    RecorderMixin,
    MemoryMatchMixin,
    QuestBoardMixin,
    ExtrasMixin,
    JakeCraftMixin,
):
    pass
