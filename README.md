# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-audio-plugin-browser/main/icon.png' card_color='#000000' width='50' height='50' style='vertical-align:bottom'/> ovos-audio-plugin-browser

An [OpenVoiceOS](https://openvoiceos.org) audio backend that plays music,
internet radio and podcasts in a **browser's `<audio>` element**, over the
messagebus.

It was made for [Emkay](https://github.com/emkay-voice/emkay), OpenVoiceOS in
the browser (Pyodide), where it is the player behind ovos-audio's classic
`AudioService`. There it takes the place of
[ovos-audio-plugin-mpv](https://github.com/OpenVoiceOS/ovos-audio-plugin-mpv)
and vlc, which start a program on the device, which a browser cannot do.

The same player is also an audio player for
[ovos-media](https://github.com/OpenVoiceOS/ovos-media), OpenVoiceOS' newer
media service (see [ovos-media](#ovos-media) below).

## How it works

ovos-audio's `AudioService` (the `mycroft.audio.service.*` API that OCP uses
in legacy mode, and that skills reach through `AudioServiceInterface`) picks
a backend for each URI and tells it to play, pause, seek and so on. This
backend does not play anything itself: it hands each command to the page as
a bus message, and the page answers with what its player did.

So it never touches a browser API, and the same backend works

- in Emkay, where OVOS runs in a Web Worker and the page answers
  ([`web/media.js`](https://github.com/emkay-voice/emkay/blob/main/web/media.js)),
- on a normal OVOS device, with a browser connected to its messagebus
  websocket as the speaker.

Playlists, repeat, ducking while OVOS speaks or listens
(`ovos.audio.output.started`/`ended`, `recognizer_loop:record_begin`/`end`)
and the OCP status messages are handled by `AudioService` and OPM's
`AudioBackend` template, the same as for any other backend.

## Install and configure

```bash
pip install ovos-audio-plugin-browser
```

```json
{
  "Audio": {
    "default-backend": "browser",
    "backends": {
      "browser": {"type": "ovos_audio_browser", "active": true, "duck_factor": 0.3}
    }
  },
  "intents": {
    "ovos-ocp-pipeline-plugin": {"legacy": true}
  }
}
```

- `duck_factor`: the music's volume while OVOS speaks or listens, 0..1.
- `file`: whether the page can play `file://` tracks. A page can't open the
  device's files by itself, so this is off, except where OVOS runs in the
  page (Emkay, in Pyodide), which hands the page a track's bytes, or plays
  it from a folder the page was given.
- Without a `backends` entry of this type, one called `browser` is made, so
  installing the plugin is enough; set `default-backend` to make it the
  first choice.
- `"legacy": true` makes OCP play through `AudioService` (and this backend)
  instead of waiting for ovos-media.

## ovos-media

For ovos-media the package has a second player,
`ovos_audio_plugin_browser.media:BrowserMediaBackend`, registered as
`ovos-media-audio-plugin-browser` (entry point `opm.media.audio`). It is a
MediaBackend v2 plugin, so it needs ovos-plugin-manager 3 and an ovos-media
that speaks v2: ovos-media 4 or later.

It speaks the same protocol to the page (below). ovos-media owns the
playlist and every `ovos.common_play.*` state message. The player only
reports what the page did: `playing` is reported as `TRACK_START`, then
`RESUMED` after a pause; `paused` as `PAUSED`, so a pause from the page's
own controls or the phone's media keys is seen too; `ended` as
`END_OF_MEDIA`; and `error` as `ERROR`. The page does not answer a
stop, so the player reports `STOPPED` itself.

ovos-media loads it without configuration; to set it up by name:

```json
{
  "media": {
    "audio_players": {
      "browser": {"module": "ovos-media-audio-plugin-browser", "duck_factor": 0.3}
    },
    "enable_mpris": false
  },
  "intents": {
    "ovos-ocp-pipeline-plugin": {"legacy": false}
  }
}
```

`enable_mpris: false`: MPRIS needs D-Bus, which a browser does not have.

### Video: the screen

A third player, `ovos-media-video-plugin-screen` (entry point `opm.media.video`), plays videos on the screen: the
GUI client plays them, as mycroft-gui's media service does. It sends mycroft-gui's `gui.player.media.service.play`
{track, mime}, pause, resume and stop, and puts up OCP's pages (Home, `OVOSVideoPlayer`, `PlaylistView`) with the
video's title. The screen answers with `…sync.status` {state} and `…current.media.status` {status}, which become
ovos-media's TRACK_START, PAUSED, RESUMED, END_OF_MEDIA and ERROR, and asks for the title with `…get.meta`.
[ovos-gui-web](https://github.com/emkay-voice/ovos-gui-web) plays them in a `<video>`; so does mycroft-gui's own media
service. It is the MediaBackend v2 heir of ovos-media-plugin-qt5's video player, which ovos-media 4 no longer loads.

```json
{
  "media": {
    "video_players": {"screen": {"module": "ovos-media-video-plugin-screen"}},
    "preferred_video_services": ["screen"]
  }
}
```

### Video that is a web page

Some stations only let others show them in their own player, which is a web page. For OCP that is still a video, with an
address that starts with `webplayer//`, and the screen shows it. A media provider or a skill gives OCP a video at

- `webplayer//https://…` – a page that is shown as it is. `{at}` in the address becomes the seconds seen so far, so it can go
  on after a pause.
- `webplayer//<anything else>`, such as `webplayer//tv/archive/space` – a page a skill knows. The screen asks on the bus each
  time it needs one, and the skill answers:

```
ovos.webplayer.page.get           {address, at}
ovos.webplayer.page.get.response  {html or url, skill_id, seconds}   a page. skill_id: whose it is, so taps on it go there.
                                                                     seconds: how long it lasts, then the screen asks again
                                  {elsewhere: true, skill_id}        the skill shows it on another screen: nothing here, but
                                                                     "pause" and "stop" are about it
                                  {ended: true}                      there is no more: OCP goes on with its next
                                  {error: "…"}                       it can't be shown
ovos.webplayer.ended              {address}                          from the skill: it is over before that
ovos.webplayer.changed            {address}                          from the skill: ask again, there is another page for it
ovos.webplayer.paused, .resumed, .closed   {address}                 to the skill
```

Answer with `message.response(…)`, since the screen looks for its own question in the context, and within five seconds.

"Pause", "resume", "next" and "stop" work as for any video. Nobody can hear from such a page what it does, so what the screen
asked for is what it tells OCP. It can't be turned down either: when somebody talks to the assistant it leaves the screen, and
comes back where it was; the skill's own words are heard over it. Another skill's page is waited for, and one that keeps the
screen, such as a game, stops the video.

On a device without this screen, OCP says that it can't play it.

## Without the control panel

The settings are in `~/.config/mycroft/mycroft.conf`, under `Audio` → `backends` → `browser`:

| Setting | Default | What it does |
|---|---|---|
| `type` | not set | `"ovos_audio_browser"`, this plugin |
| `active` | `true` | `false` turns it off |
| `duck_factor` | `0.3` | The music's volume while OVOS speaks or listens, 0–1 |
| `file` | not set | Whether the page can play `file://` tracks. Not set: only where OVOS runs in the page |

For example, music that is turned further down:

```json
{
  "Audio": {
    "backends": {
      "browser": {
        "type": "ovos_audio_browser",
        "active": true,
        "duck_factor": 0.1
      }
    }
  }
}
```

If `mycroft.conf` already has a `Audio` part, put this inside it. Restart OpenVoiceOS afterwards.

For ovos-media the same two settings, `duck_factor` and `file`, are under `media` → `audio_players` → `browser`
([above](#ovos-media)).

## The protocol

To the page, one track at a time:

| message                       | data                       |
|-------------------------------|----------------------------|
| `ovos.audio.browser.play`     | `uri`, `position_ms`       |
| `ovos.audio.browser.pause`    |                            |
| `ovos.audio.browser.resume`   |                            |
| `ovos.audio.browser.stop`     |                            |
| `ovos.audio.browser.seek`     | `position_ms`              |
| `ovos.audio.browser.volume`   | `ducked` (bool), `factor` (0..1) |

From the page, whenever something happens, and every few seconds while
playing:

| message                       | data |
|-------------------------------|------|
| `ovos.audio.browser.state`    | `uri`, `state` (`playing`, `paused`, `ended`, `error`), `position_ms`, `length_ms` (0 for a live stream), `error` (a plain reason) |

On `ended` the backend goes on with the next track (or starts over with
repeat) and at the end of the list `AudioService` reports
`mycroft.audio.queue_end`. On `error` it reports the error to OCP the same
way.

A page that answers should play the stream in an `<audio>` element, not
through Web Audio: `<audio>` plays a stream from another site without that
site's CORS permission, while a Web Audio graph turns such a stream silent.

## Limits

- **https pages and `http://` streams.** Browsers do not play "mixed
  content" on an https page. Chromium and Firefox retry an `http://` audio
  address over https. A station that does not answer on https fails with a
  clear reason, and OCP moves on to its next result.
- **Formats** are whatever the browser plays: mp3, aac, ogg/opus, and HLS
  in Safari. YouTube and the like need a stream extractor in OCP, which
  needs a site's permission to read it from a browser.
- The classic player uses ovos-audio's audio service (`mycroft.plugin.audioservice`),
  which OPM marks as deprecated in favour of ovos-media. It is what OCP's
  legacy mode uses today. The ovos-media player is the one to move to.

## Questions and ideas

Ask, share an idea or show what you made in [Plugins & Voices](https://github.com/orgs/emkay-voice/discussions/categories/plugins-voices) in Emkay's discussions – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/ovos-audio-plugin-browser/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.
