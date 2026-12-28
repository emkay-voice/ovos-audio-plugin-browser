"""The page on the screen, for a video that is a web page (webplayer.py). ScreenVideoBackend holds one for each track.

Nobody can hear from a station's player what it does, so what we asked for is what we report. A page can't be turned down
either: when somebody talks it steps aside, and comes back where it was.
"""
import threading
import time
import uuid

from ovos_bus_client.apis.gui import GUIInterface
from ovos_bus_client.message import Message
from ovos_utils.log import LOG
from ovos_utils.ocp import OCP_ID

GET = "ovos.webplayer.page.get"
ENDED = "ovos.webplayer.ended"
#: seconds whoever knows the address may take to say what to show
ANSWER = 5


class Page:
    """`started()`: it is on the screen; `ended(error)`: it is over, or can't be shown."""

    def __init__(self, bus, address, started, ended):
        self.bus, self.address, self.started, self.ended = bus, address, started, ended
        self._seen, self._since = 0.0, None      # seconds shown before, and since when it is on the screen
        self._gui = None                         # whose page it is, while it is there
        self._asked = None                       # what we asked last, while nobody has answered
        self._timer = None
        self._lock = threading.RLock()
        self._over = False
        bus.on(GET + ".response", self._answered)
        bus.on(ENDED, self._told_ended)

    @property
    def seen(self) -> float:
        """Seconds it has been on the screen."""
        return self._seen + (time.monotonic() - self._since if self._since is not None else 0)

    def show(self):
        with self._lock:
            if self._over or self._since is not None or self._asked:
                return
            if self.address.startswith("https://"):
                self._put_up(url=self.address)
                return
            self._asked = uuid.uuid4().hex
            self._wait(ANSWER, lambda asked=self._asked: self._nobody(asked))
            asked = Message(GET, {"address": self.address, "at": int(self.seen)}, {"webplayer": self._asked})
        self.bus.emit(asked)

    def hide(self):
        """Off the screen, and silent; `show` goes on from here."""
        with self._lock:
            self._cancel()
            self._asked = None
            self._seen, self._since = self.seen, None
            gui, self._gui = self._gui, None
        if gui:
            gui.release()

    def close(self):
        with self._lock:
            self._over = True
        self.bus.remove(GET + ".response", self._answered)
        self.bus.remove(ENDED, self._told_ended)
        self.hide()

    # -- what to show ---------------------------------------------------------------

    def _answered(self, message):
        data = message.data or {}
        with self._lock:
            if self._over or not self._asked or (message.context or {}).get("webplayer") != self._asked:
                return
            self._asked = None
            self._cancel()
            if data.get("html") or str(data.get("url") or "").startswith("https://"):
                self._put_up(data.get("url"), data.get("html"), data.get("skill_id"), data.get("seconds"))
                return
        self._finish(None if data.get("ended") else data.get("error") or "nothing to show")

    def _put_up(self, url=None, html=None, skill_id=None, seconds=None):
        """`skill_id`: whose page it is, so what is tapped on it comes to them. `seconds`: how long it lasts, then we ask
        what comes next."""
        # another's page than the one there: that one goes first. The same one's is replaced, without a black moment
        skill_id = skill_id or OCP_ID + ".webplayer"
        if self._gui is not None and self._gui.skill_id != skill_id:
            self._gui.release()
            self._gui = None
        self._gui = self._gui or GUIInterface(skill_id, bus=self.bus)
        self._since = time.monotonic()
        if html:
            self._gui.show_html(html, override_idle=True)
        else:
            url = url.replace("{at}", str(int(self._seen)))
            LOG.info(f"screen video: showing {url.partition('?')[0]}")
            self._gui.show_url(url, override_idle=True)
        if seconds:
            self._wait(seconds, self._next)
        self.started()

    def _next(self):
        """What was there is over: whoever knows the address says what comes now. What is there stays until then."""
        with self._lock:
            if self._over or self._since is None:
                return
            self._seen, self._since = self.seen, None
        self.show()

    def _nobody(self, asked):
        with self._lock:
            if asked != self._asked:
                return
            self._asked = None
        LOG.error(f"screen video: nobody knows what to show for {self.address}")
        self._finish("nobody knows this address")

    def _told_ended(self, message):
        if (message.data or {}).get("address") == self.address and not self._over:
            self._finish(None)

    def _finish(self, error):
        self.close()
        self.ended(error)

    def _wait(self, seconds, then):
        self._cancel()
        self._timer = threading.Timer(seconds, then)
        self._timer.daemon = True
        self._timer.start()

    def _cancel(self):
        if self._timer:
            self._timer.cancel()
            self._timer = None
