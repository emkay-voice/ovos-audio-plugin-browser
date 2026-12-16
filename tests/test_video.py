"""The screen as ovos-media's video player, against a FakeBus with a pretend
screen answering it as mycroft-gui's media service (or ovos-gui-web) does."""
import pytest
from ovos_bus_client.message import Message
from ovos_utils.fakebus import FakeBus

pytest.importorskip("ovos_plugin_manager.templates.media",
                    reason="needs ovos-plugin-manager with MediaBackend v2")
from ovos_plugin_manager.templates.media import PlaybackEvent  # noqa: E402
from ovos_utils.ocp import MediaState, PlayerState  # noqa: E402

from ovos_audio_plugin_browser.video import SERVICE, ScreenVideoBackend  # noqa: E402

URI = "https://videos.example/film.mp4"


def make():
    bus = FakeBus()
    sent = []
    bus.on("message", lambda raw: sent.append(Message.deserialize(raw) if isinstance(raw, str) else raw))
    b = ScreenVideoBackend({}, bus)
    events = []
    b.bind_event_reporter(lambda event, **data: events.append((event, data)))
    return bus, b, sent, events


def of(sent, msg_type):
    return [m for m in sent if m.msg_type == msg_type]


def test_play_asks_the_screen_and_shows_ocps_video_page():
    bus, b, sent, events = make()
    assert b.load_track(URI, {"title": "Bamse", "artist": "DR"})
    b.play()
    assert of(sent, SERVICE + "play")[-1].data == {"track": URI, "mime": ["video", "mp4"], "repeat": False}
    shown = of(sent, "gui.page.show")[-1].data
    assert shown["__from"] == "ovos.common_play" and shown["index"] == 1
    assert "OVOSVideoPlayer" in str(shown["page_names"])
    assert events == []
    bus.emit(Message(SERVICE + "get.meta"))
    assert of(sent, SERVICE + "set.meta")[-1].data["title"] == "Bamse"


def test_the_screen_reports_start_pause_resume_and_end():
    bus, b, sent, events = make()
    b.load_track(URI)
    b.play()
    bus.emit(Message(SERVICE + "sync.status", {"state": PlayerState.PLAYING}))
    bus.emit(Message(SERVICE + "sync.status", {"state": PlayerState.PAUSED}))
    bus.emit(Message(SERVICE + "sync.status", {"state": PlayerState.PLAYING}))
    bus.emit(Message(SERVICE + "current.media.status", {"status": MediaState.END_OF_MEDIA}))
    assert [e for e, _ in events] == [PlaybackEvent.TRACK_START, PlaybackEvent.PAUSED, PlaybackEvent.RESUMED, PlaybackEvent.END_OF_MEDIA]
    assert of(sent, "gui.clear.namespace")


def test_stop_asks_the_screen_and_reports_stopped():
    bus, b, sent, events = make()
    b.load_track(URI)
    b.play()
    bus.emit(Message(SERVICE + "sync.status", {"state": PlayerState.PLAYING}))
    assert b.stop() is True
    assert of(sent, SERVICE + "stop")
    assert events[-1][0] == PlaybackEvent.STOPPED
    assert b.stop() is False


def test_media_the_screen_cannot_play_is_an_error():
    bus, b, _, events = make()
    b.load_track(URI)
    b.play()
    bus.emit(Message(SERVICE + "current.media.status", {"status": MediaState.INVALID_MEDIA}))
    assert events[-1][0] == PlaybackEvent.ERROR


def test_supported_uris_and_found_by_ovos_media():
    _, b, _, _ = make()
    assert "https" in b.supported_uris() and "file" not in b.supported_uris()


def test_the_title_comes_from_ocps_status_when_ovos_media_gives_none():
    bus, b, sent, _ = make()
    b.load_track(URI)
    b.play()
    assert of(sent, "ovos.common_play.status")
    bus.emit(Message("ovos.common_play.status.response", {"title": "Big Buck Bunny", "artist": "Blender"}))
    assert of(sent, SERVICE + "set.meta")[-1].data["title"] == "Big Buck Bunny"
    assert b.gui["title"] == "Big Buck Bunny"
