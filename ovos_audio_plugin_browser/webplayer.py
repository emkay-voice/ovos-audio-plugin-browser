"""A station's own player – a web page – as a video address (a trial).

OCP knows sound and pictures, not web pages, and need not: that a picture has to be shown by a browser is the player's
matter. A provider answers with `webplayer//https://…`. OCP lets that through only where this extractor is, so a device
without such a screen doesn't get it. Here it becomes `webplayer:…`, which only the screen (video.py) says it can play.

The address is packed, because every other extractor looks in it: one for lists takes any address with "pls" in it, and
YouTube's any with "youtube.com/".
"""
import base64

from ovos_plugin_manager.templates.ocp import OCPStreamExtractor
from ovos_utils import classproperty

SCHEME = "webplayer"


def pack(address: str) -> str:
    return f"{SCHEME}:{base64.urlsafe_b64encode(address.encode()).decode().rstrip('=')}"


def unpack(uri: str) -> str:
    packed = uri.partition(":")[2]
    if packed.startswith("http"):
        return packed
    return base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4)).decode()


class WebPlayerExtractor(OCPStreamExtractor):

    @classproperty
    def supported_seis(cls):
        return [SCHEME]

    def validate_uri(self, uri):
        return uri.startswith(f"{SCHEME}//")

    def extract_stream(self, uri, video=True):
        return {"uri": pack(uri[len(SCHEME) + 2:])}
