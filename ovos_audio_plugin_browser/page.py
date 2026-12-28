"""The page on the screen, for a video that is a web page (webplayer.py). ScreenVideoBackend holds one for each track.

Nobody can hear from a station's player what it does, so what we asked for is what we report. A page can't be turned down
either: when somebody talks it steps aside, and comes back where it was. So it does for another skill's page.
"""
import threading
import time
import uuid

from ovos_bus_client.apis.gui import GUIInterface
from ovos_bus_client.message import Message
from ovos_utils.log import LOG
from ovos_utils.ocp import OCP_ID

BUS = "ovos.webplayer."
GET, ENDED, CHANGED = BUS + "page.get", BUS + "ended", BUS + "changed"
SPEAK = ("speak", "ovos.utterance.speak")
#: seconds whoever knows the address may take to say what to show
ANSWER = 5
#: another skill's page that doesn't say how long it stays, stays this long
OTHERS = 8
#: words of the page's own skill are heard over the picture, when they come within this time
OWN_WORDS = 15


class Page:
    """`started()`: it is on the screen; `ended(error)`: it is over, or can't be shown; `taken()`: another skill has taken the
    screen for good."""

    def __init__(self, bus, address, started, ended, taken):
        self.bus, self.address, self.started, self.ended, self.taken = bus, address, started, ended, taken
        self._seen, self._since = 0.0, None      # seconds shown before, and since when it is on the screen
        self._gui = None                         # whose page it is, while it is there
        self._asked = None                       # what we asked last, while nobody has answered
        self._timer = None
        self._lock = threading.RLock()
        self._over = False
        self._wanted = False                     # it plays: also while it has stepped aside, but not when paused
        self._whose = None                       # the skill that knows the address
        self._elsewhere = False                  # ... and shows it on another screen itself
        self._others = 0.0                       # another skill's page is there until then
        self._words = 0.0                        # the page's skill has something to say, until then
        self._heard = {GET + ".response": self._answered, ENDED: self._told_ended, CHANGED: self._told_changed,
                       "gui.page.show": self._other_page, **{name: self._spoken for name in SPEAK}}
        for name, handler in self._heard.items():
            bus.on(name, handler)

    @property
    def seen(self) -> float:
        """Seconds it has been on the screen."""
        return self._seen + (time.monotonic() - self._since if self._since is not None else 0)

    def show(self):
        """It is to play, or to go on after a pause."""
        again, self._wanted, self._others = self._seen > 0 or self._elsewhere, True, 0.0
        self._up()
        if again:
            self._tell("resumed")

    def pause(self):
        """Off the screen, and silent; `show` goes on from here."""
        self._wanted = False
        self._down()
        self._tell("paused")

    def aside(self):
        """Somebody talks. The page's own skill may: an announcer is heard over the picture."""
        if time.monotonic() < self._words:
            self._words = 0.0
            return
        self._down()

    def back(self):
        """Nobody talks any more. Another skill's page may still be there."""
        with self._lock:
            left = self._others - time.monotonic()
            if self._over or not self._wanted:
                return
            if left > 0:
                self._wait(left, self.back)
                return
        self._up()

    def close(self):
        with self._lock:
            if self._over:
                return
            self._over = True
        for name, handler in self._heard.items():
            self.bus.remove(name, handler)
        self._down()
        self._tell("closed")

    def _tell(self, what):
        if not self.address.startswith("https://"):
            self.bus.emit(Message(BUS + what, {"address": self.address}))

    def _up(self):
        with self._lock:
            if self._over or self._since is not None or self._asked:
                return
            if self._elsewhere:
                self._since = time.monotonic()
                return
            if self.address.startswith("https://"):
                self._put_up(url=self.address)
                return
            self._asked = uuid.uuid4().hex
            self._wait(ANSWER, lambda asked=self._asked: self._nobody(asked))
            asked = Message(GET, {"address": self.address, "at": int(self.seen)}, {"webplayer": self._asked})
        self.bus.emit(asked)

    def _down(self):
        with self._lock:
            if self._elsewhere and self._wanted and not self._over:
                return                           # it is no trouble here
            self._cancel()
            self._asked = None
            self._seen, self._since = self.seen, None
            gui, self._gui = self._gui, None
        if gui:
            gui.release()

    # -- others -------------------------------------------------------------------

    def _spoken(self, message):
        if self._whose and (message.context or {}).get("skill_id") == self._whose:
            self._words = time.monotonic() + OWN_WORDS

    def _other_page(self, message):
        """Another skill's page. One that keeps the screen, a game, stops the video; any other is waited for."""
        data = message.data or {}
        who, keep = str(data.get("__from") or ""), data.get("__idle")
        if self._over or not self._wanted or self._elsewhere or not who or who == self._whose or who.startswith(OCP_ID):
            return
        if keep is True:
            self.taken()
            return
        self._others = time.monotonic() + (max(keep, OTHERS) if isinstance(keep, (int, float)) else OTHERS)
        self._down()
        self.back()

    # -- what to show ---------------------------------------------------------------

    def _answered(self, message):
        data = message.data or {}
        with self._lock:
            if self._over or not self._asked or (message.context or {}).get("webplayer") != self._asked:
                return
            self._asked = None
            self._cancel()
            self._whose = data.get("skill_id")
            if data.get("elsewhere"):
                self._elsewhere, self._since = True, time.monotonic()
                self.started()
                return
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
        self._up()

    def _told_changed(self, message):
        """The skill has another page for it now."""
        if (message.data or {}).get("address") == self.address and not self._elsewhere:
            self._next()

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
