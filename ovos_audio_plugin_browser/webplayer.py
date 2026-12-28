"""A web page as a video: a station's own player, or a skill's own page around a film.

OCP knows sound and pictures, not web pages, and need not: that a picture has to be shown by a browser is the player's
matter. So a provider answers with a video at `webplayer//<address>`, and the screen (video.py) shows it. The address is

- `https://…`, a page to show as it is. `{at}` in it becomes how many seconds have been seen, so it can go on after a
  pause;
- anything else, such as `tv/archive/space`: the screen asks on the bus what to show (`ovos.webplayer.page.get`), and
  whoever knows the address answers. See README.md.

On the way:

1. OCP keeps only the videos it has a stream extractor for. This is that extractor. It is only there when a screen is, so
   on a device without one OCP says that it can't play it, and nobody hears the sound alone.
2. The extractor turns the address into `webplayer:<packed>`, which only the screen says it can play. It is packed since
   every other extractor looks in an address too: the one for lists takes any with "pls" in it, YouTube's any with
   "youtube.com/".
"""
import base64
import weakref

from ovos_plugin_manager.templates.ocp import OCPStreamExtractor
from ovos_utils import classproperty

SCHEME = "webplayer"
#: the screens in this process (video.py)
screens = weakref.WeakSet()


def pack(address: str) -> str:
    return f"{SCHEME}:{base64.urlsafe_b64encode(address.encode()).decode().rstrip('=')}"


def is_page(uri) -> bool:
    return str(uri or "").startswith((f"{SCHEME}:", f"{SCHEME}//"))


def unpack(uri: str) -> str:
    """The address, however far it has come: "webplayer//https://…" or "webplayer:<packed>"."""
    if uri.startswith(f"{SCHEME}//"):
        return uri[len(SCHEME) + 2:]
    packed = uri[len(SCHEME) + 1:]
    if ":" in packed or "/" in packed:           # nobody has packed it
        return packed
    return base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4)).decode()


class WebPlayerExtractor(OCPStreamExtractor):

    @classproperty
    def supported_seis(cls):
        return [SCHEME] if screens else []

    def validate_uri(self, uri):
        return uri.startswith(f"{SCHEME}//")

    def extract_stream(self, uri, video=True):
        return {"uri": pack(unpack(uri))}
