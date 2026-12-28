"""Video on the screen: an ovos-media video player (MediaBackend v2) that the
GUI plays, as mycroft-gui's media service does.

ovos-media hands a video to a backend; this one asks the screen to play it.
The screen is the GUI client: mycroft-gui's own media service, or
ovos-gui-web (Emkay's screen), which plays it in a <video> on OCP's video
page. The messages are mycroft-gui's (ovos-media-plugin-qt5 used them too,
before ovos-media's MediaBackend v2):

- this backend sends `gui.player.media.service.play` {track, mime, repeat},
  `…pause`, `…resume` and `…stop`, and puts up OCP's pages (Home, the video
  player, the playlist) with the video's title and artist;
- the screen answers with `…sync.status` {state: PlayerState} and
  `…current.media.status` {status: MediaState}, and asks for the title with
  `…get.meta`, answered with `…set.meta`.

As in media.py, the screen is the observer: what it says it did is reported
to ovos-media (TRACK_START, PAUSED, RESUMED, END_OF_MEDIA, ERROR); the verbs
only ask. A stop is reported here, since the screen does not answer one.

A video can also be a web page, such as a station's own player: webplayer.py
says how it gets here, and page.py shows it.
"""
from typing import List, Optional

from ovos_bus_client.apis.gui import GUIInterface
from ovos_bus_client.message import Message
from ovos_plugin_manager.templates.media import PlaybackEvent, VideoPlayerBackend
from ovos_utils.log import LOG
from ovos_utils.ocp import OCP_ID, MediaState, PlayerState

from . import webplayer
from .page import Page

SERVICE = "gui.player.media.service."
PAGES = ["Home", "OVOSVideoPlayer", "PlaylistView"]


class ScreenVideoBackend(VideoPlayerBackend):
    """Plays one video at a time on the screen, for ovos-media.

    Config (media.video_players.<name>):
        module: "ovos-media-video-plugin-screen"
    """

    can_pause = True
    can_seek = False
    is_remote = False

    def __init__(self, config=None, bus=None):
        super().__init__(config=config, bus=bus)
        self._uri: Optional[str] = None
        self._state = "stopped"     # stopped | loading | playing | paused
        self._started = False
        self._page: Optional[Page] = None     # when the video is a web page
        self.gui = GUIInterface(OCP_ID, bus=self.bus)
        webplayer.screens.add(self)
        self.bus.on(SERVICE + "sync.status", self._on_player)
        self.bus.on(SERVICE + "current.media.status", self._on_media)
        self.bus.on(SERVICE + "get.meta", self._on_get_meta)
        # ovos-media gives load_track() the address only: the title comes from
        # OCP's status, as ovos-media-plugin-qt5 took it
        self.bus.on("ovos.common_play.status.response", self._on_status)

    def supported_uris(self) -> List[str]:
        # what the screen fetches itself
        return ["http", "https", "blob", "data", webplayer.SCHEME]

    # ------------------------------------------------------------- the verbs
    def load_track(self, uri: str, metadata: dict = None) -> bool:
        if not uri:
            return False
        self._close_page()                       # the next one takes over
        self._uri = uri
        if webplayer.is_page(uri):
            self._page = Page(self.bus, webplayer.unpack(uri), self._page_started, lambda error: self._page_ended(uri, error),
                              self._page_taken)
        self.meta = dict(metadata or {})
        self._state = "stopped"
        self._started = False
        return True

    def play(self):
        if not self._uri:
            LOG.warning("screen video: nothing loaded to play")
            return
        self._state = "loading"
        self._started = False
        if self._page:
            self._page.show()
            return
        LOG.info(f"screen video: playing {self._uri}")
        self.bus.emit(Message(SERVICE + "play", {"track": self._uri, "mime": _mime(self._uri), "repeat": False}))
        g = self.gui
        g["uri"] = self._uri
        g["title"] = self.meta.get("title") or ""
        g["artist"] = self.meta.get("artist") or self.meta.get("skill_name") or ""
        g["image"] = self.meta.get("image") or ""
        g["video_player_page"] = PAGES[1]
        self.gui.show_pages(PAGES, 1, override_idle=True, override_animations=True, remove_others=True)
        self.bus.emit(Message("ovos.common_play.status"))

    # -------------------------------------------------------------- a web page
    def _page_started(self):
        if not self._started:
            self._started = True
            self._state = "playing"
            self.report(PlaybackEvent.TRACK_START, uri=self._uri)

    def _page_ended(self, uri, error):
        if self._uri != uri or self._state == "stopped":
            return
        self._page, self._state = None, "stopped"
        self.report_track_end(uri=uri, **({"error": error} if error else {}))

    def _page_taken(self):
        self.bus.emit(Message("ovos.common_play.stop"))

    def _close_page(self):
        page, self._page = self._page, None
        if page:
            page.close()

    def lower_volume(self):
        if self._page and self._state in ("loading", "playing"):       # it can't be turned down
            self._page.aside()

    def restore_volume(self):
        if self._page and self._state in ("loading", "playing"):
            self._page.back()

    def pause(self):
        if self._page:
            if self._state in ("loading", "playing"):
                self._page.pause()
                self._state = "paused"
                self.report(PlaybackEvent.PAUSED, uri=self._uri)
            return
        if self._state in ("playing", "loading"):
            self.bus.emit(Message(SERVICE + "pause"))

    def resume(self):
        if self._state == "paused" and self._page:
            self._state = "playing" if self._started else "loading"
            self.report(PlaybackEvent.RESUMED, uri=self._uri)
            self._page.show()
        elif self._state == "paused":
            self.bus.emit(Message(SERVICE + "resume"))

    def _stop(self) -> bool:
        if self._state == "stopped":
            return False
        uri = self._uri
        self._state = "stopped"
        if self._page:
            self._close_page()
        else:
            self.bus.emit(Message(SERVICE + "stop"))
            self.gui.release()
        self.report_track_end(uri=uri)
        return True

    def get_track_length(self) -> Optional[int]:
        return None if self._state == "stopped" else -1

    def get_track_position(self) -> Optional[int]:
        return None if self._state == "stopped" else int(self._page.seen * 1000) if self._page else 0

    def set_track_position(self, milliseconds: int):
        """The screen's own controls seek; mycroft-gui's protocol has no seek."""

    def shutdown(self):
        self._close_page()
        webplayer.screens.discard(self)
        self.bus.remove(SERVICE + "sync.status", self._on_player)
        self.bus.remove(SERVICE + "current.media.status", self._on_media)
        self.bus.remove(SERVICE + "get.meta", self._on_get_meta)
        self.bus.remove("ovos.common_play.status.response", self._on_status)
        super().shutdown()

    # ---------------------------------------------------------- the observer
    def _on_player(self, message: Message):
        if self._state == "stopped" or self._page:
            return
        state = (message.data or {}).get("state")
        if state == PlayerState.PLAYING:
            was = self._state
            self._state = "playing"
            if not self._started:
                self._started = True
                self.report(PlaybackEvent.TRACK_START, uri=self._uri)
            elif was == "paused":
                self.report(PlaybackEvent.RESUMED, uri=self._uri)
        elif state == PlayerState.PAUSED and self._state == "playing":
            self._state = "paused"
            self.report(PlaybackEvent.PAUSED, uri=self._uri)

    def _on_media(self, message: Message):
        if self._state == "stopped" or self._page:
            return
        status = (message.data or {}).get("status")
        if status == MediaState.END_OF_MEDIA:
            self._state = "stopped"
            self.gui.release()
            self.report_track_end(uri=self._uri)
        elif status == MediaState.INVALID_MEDIA:
            LOG.error(f"screen video: the screen could not play {self._uri}")
            self._state = "stopped"
            self.gui.release()
            self.report_track_end(uri=self._uri, error="invalid media")

    def _on_status(self, message: Message):
        """OCP's status while a video plays here: its title, artist and
        picture, to the page and to the screen."""
        if self._state == "stopped" or self._page:
            return
        data = message.data or {}
        meta = {k: data.get(k) for k in ("title", "artist", "image") if data.get(k)}
        if not meta or all(self.meta.get(k) == v for k, v in meta.items()):
            return
        self.meta.update(meta)
        for k, v in meta.items():
            self.gui[k] = v
        self._on_get_meta(message)

    def _on_get_meta(self, message: Message):
        if self._state == "stopped":
            return
        self.bus.emit(Message(SERVICE + "set.meta", {
            "title": self.meta.get("title") or "",
            "artist": self.meta.get("artist") or "",
            "image": self.meta.get("image") or ""}))


def _mime(uri: str) -> List[str]:
    ext = uri.split("?")[0].rsplit(".", 1)[-1].lower()
    return ["video", {"m4v": "mp4", "mov": "quicktime", "ogv": "ogg"}.get(ext, ext if ext in ("mp4", "webm", "ogg") else "mp4")]
