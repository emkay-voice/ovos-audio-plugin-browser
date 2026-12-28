"""A web page as a video: on its way through OCP's extractors, and on the screen."""
import pytest
from ovos_bus_client.message import Message
from ovos_utils.fakebus import FakeBus

pytest.importorskip("ovos_plugin_manager.templates.media",
                    reason="needs ovos-plugin-manager with MediaBackend v2")
from ovos_plugin_manager.templates.media import PlaybackEvent as E  # noqa: E402
from ovos_utils.ocp import PlayerState  # noqa: E402

from ovos_audio_plugin_browser import page as page_module, webplayer  # noqa: E402
from ovos_audio_plugin_browser.video import SERVICE, ScreenVideoBackend  # noqa: E402

UN = "https://player.example/?a=1&b=%7B%22x%22%7D"
FILM = "https://www.youtube.com/embed/abcpls?start={at}"
OURS = "tv/archive/space"


class Timer:
    all = []

    def __init__(self, seconds, fn):
        self.seconds, self.fn, self.cancelled = seconds, fn, False
        Timer.all.append(self)

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True

    @classmethod
    def fire(cls):
        """The newest that is still waiting."""
        last = [t for t in cls.all if not t.cancelled][-1]
        last.cancelled = True
        last.fn()


@pytest.fixture
def screen(monkeypatch):
    webplayer.screens.clear()
    bus = FakeBus()
    b = ScreenVideoBackend({}, bus)
    b.sent, b.events, b.clock = [], [], [1000.0]
    Timer.all = []
    monkeypatch.setattr(page_module.threading, "Timer", Timer)
    monkeypatch.setattr(page_module.time, "monotonic", lambda: b.clock[0])
    bus.on("message", lambda raw: b.sent.append(Message.deserialize(raw) if isinstance(raw, str) else raw))
    b.bind_event_reporter(lambda event, **data: b.events.append(event))
    yield b
    b.shutdown()


def shown(b):
    """[(whose, address or html)] put up, and "off" when one was taken down."""
    out = []
    for m in b.sent:
        if m.msg_type == "gui.value.set":
            out += [(m.data["__from"], m.data[k]) for k in ("url", "html") if m.data.get(k)]
        elif m.msg_type == "gui.clear.namespace":
            out.append("off")
    b.sent.clear()
    return [x for i, x in enumerate(out) if not i or x != out[i - 1]]      # a page that is up already gets it twice


def play(b, address):
    assert b.load_track(webplayer.pack(address))
    b.play()


def owner(b, *answers):
    """A skill that knows what to show: one answer for each time it is asked."""
    asked, answers = [], list(answers)

    def told(m):
        asked.append((m.data["address"], m.data["at"]))
        if answers:
            b.bus.emit(m.response(answers.pop(0)))
    b.bus.on("ovos.webplayer.page.get", told)
    return asked


# -- on the way

@pytest.mark.parametrize("address", [UN, FILM, OURS, "https://a.b/?q=æøå"])
def test_the_address_comes_through_as_it_was(screen, address):
    x = webplayer.WebPlayerExtractor()
    uri = f"webplayer//{address}"
    assert x.validate_uri(uri)
    packed = x.extract_stream(uri)["uri"]
    assert packed.split(":")[0] in screen.supported_uris()
    assert "//" not in packed and "youtube" not in packed and webplayer.unpack(packed) == webplayer.unpack(uri) == address
    assert not x.validate_uri(packed) and webplayer.unpack(f"webplayer:{address}") == address


def test_only_where_there_is_a_screen(screen):
    x = webplayer.WebPlayerExtractor()
    assert x.supported_seis == ["webplayer"]
    screen.shutdown()
    assert x.supported_seis == []


def test_other_videos_are_none_of_its_business():
    assert not webplayer.is_page("https://a.b/webplayer.mp4") and not webplayer.is_page("") and not webplayer.is_page(None)


# -- a station's own player

def test_shown_paused_and_stopped(screen):
    play(screen, FILM)
    assert shown(screen) == [("ovos.common_play.webplayer", FILM.replace("{at}", "0"))] and screen.events == [E.TRACK_START]
    screen.clock[0] += 12.7
    assert screen.get_track_position() == 12700
    screen.pause()
    screen.clock[0] += 500
    assert shown(screen) == ["off"] and screen.events[-1] == E.PAUSED and screen.get_track_position() == 12700
    screen.resume()
    assert shown(screen) == [("ovos.common_play.webplayer", FILM.replace("{at}", "12"))] and screen.events == [E.TRACK_START, E.PAUSED, E.RESUMED]
    assert screen.stop() and shown(screen) == ["off"] and screen.events[-1] in (E.STOPPED, E.END_OF_MEDIA)
    assert screen.get_track_position() is None


def test_it_steps_aside_when_somebody_talks(screen):
    play(screen, FILM)
    screen.clock[0] += 5
    shown(screen)
    screen.lower_volume()
    screen.lower_volume()
    assert shown(screen) == ["off"]
    screen.restore_volume()
    screen.restore_volume()
    assert shown(screen) == [("ovos.common_play.webplayer", FILM.replace("{at}", "5"))] and screen.events == [E.TRACK_START]
    screen.pause()
    shown(screen)
    screen.restore_volume()                      # paused stays paused
    assert not shown(screen)


def test_the_next_one_takes_over(screen):
    play(screen, FILM)
    play(screen, UN)
    assert shown(screen) == [("ovos.common_play.webplayer", FILM.replace("{at}", "0")), "off", ("ovos.common_play.webplayer", UN)]
    screen.bus.emit(Message(SERVICE + "sync.status", {"state": PlayerState.PAUSED}))      # about an ordinary video, not this
    assert screen.events == [E.TRACK_START, E.TRACK_START]


def test_an_ordinary_video_after_it(screen):
    play(screen, UN)
    screen.load_track("https://videos.example/film.mp4")
    screen.play()
    assert [m for m in screen.sent if m.msg_type == SERVICE + "play"] and screen._page is None


# -- a page somebody else knows

def test_whoever_knows_the_address_says_what_to_show(screen):
    asked = owner(screen, {"html": "<p>film", "skill_id": "ovos-skill-tv.x"}, {"html": "<p>film from 30", "skill_id": "ovos-skill-tv.x"})
    play(screen, OURS)
    assert asked == [(OURS, 0)] and shown(screen) == [("ovos-skill-tv.x", "<p>film")] and screen.events == [E.TRACK_START]
    screen.clock[0] += 30
    screen.pause()
    screen.resume()
    assert asked[-1] == (OURS, 30) and shown(screen) == ["off", ("ovos-skill-tv.x", "<p>film from 30")]
    screen.bus.emit(Message("ovos.webplayer.ended", {"address": "tv/other"}))
    assert screen.events[-1] == E.RESUMED
    screen.bus.emit(Message("ovos.webplayer.ended", {"address": OURS}))
    assert screen.events[-1] == E.END_OF_MEDIA and shown(screen) == ["off"]


def test_one_after_the_other(screen):
    asked = owner(screen, {"url": "https://a.b/1", "seconds": 100}, {"url": "https://a.b/2", "seconds": 50}, {"ended": True})
    play(screen, OURS)
    assert Timer.all[-1].seconds == 100
    screen.clock[0] += 100
    Timer.fire()
    assert asked[-1] == (OURS, 100) and shown(screen) == [("ovos.common_play.webplayer", "https://a.b/1"), ("ovos.common_play.webplayer", "https://a.b/2")]
    assert screen.events == [E.TRACK_START]      # one track to OCP
    screen.clock[0] += 50
    Timer.fire()
    assert asked[-1] == (OURS, 150) and shown(screen) == ["off"] and screen.events == [E.TRACK_START, E.END_OF_MEDIA]


def test_nobody_knows(screen):
    play(screen, OURS)
    assert screen.events == []
    Timer.fire()
    assert screen.events == [E.ERROR] and not shown(screen)


@pytest.mark.parametrize("answer", [{"error": "local only"}, {}, {"url": "http://not.safe/"}, {"url": "javascript:alert(1)"}])
def test_an_answer_that_cannot_be_shown(screen, answer):
    owner(screen, answer)
    play(screen, OURS)
    assert screen.events == [E.ERROR] and not shown(screen)


def test_an_answer_that_comes_too_late(screen):
    late = []
    screen.bus.on("ovos.webplayer.page.get", late.append)
    play(screen, OURS)
    screen.pause()
    screen.bus.emit(late[0].response({"url": "https://a.b/1"}))
    assert not shown(screen) and screen.events == [E.PAUSED]
    screen.resume()
    screen.bus.emit(late[1].response({"url": "https://a.b/1"}))
    assert shown(screen) == [("ovos.common_play.webplayer", "https://a.b/1")]
    screen.stop()
    screen.bus.emit(late[1].response({"url": "https://a.b/1"}))
    assert shown(screen) == ["off"]
