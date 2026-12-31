<img src="custom_components/sonn/brand/logo@2x.png" alt="Sonn" width="210">

# Sonn for Home Assistant

Every room of your house as a media player in Home Assistant.

[Sonn](https://github.com/sonn-audio/core) is an open audio server. It plays your own music, streaming services, radio
and line-ins, in sync, on speakers you already have: Sonos, AirPlay, Google Cast, Bang & Olufsen, DLNA, or a Raspberry
Pi with an amplifier. This integration brings its rooms into your dashboards and automations.

- Found on your network, added with one click
- Live state, without polling
- Play, pause, skip, seek, volume, shuffle and repeat, with the cover
- Browse and search every service you set up in Sonn, and the favorites of the room
- Line-ins, such as a turntable, as a source
- Group rooms
- Announcements and speech from Home Assistant over the music, which plays on afterwards

You need Home Assistant 2026.10 or newer and a running Sonn server, version 4.

## Install

**1. Download it.** Press the button and download **Sonn**. Home Assistant 2026.12 and newer does this in its own
Marketplace, an older one needs [HACS](https://hacs.xyz).

[![Download Sonn](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=sonn-audio&repository=sonn-ha&category=integration)

**2. Add your server.** Press this button. The address of your server is filled in when it is found on your network;
otherwise enter it yourself. The port is 7090.

[![Add the Sonn integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=sonn)

By hand instead of step 1: copy `custom_components/sonn` into `custom_components` in your Home Assistant configuration
folder, and restart Home Assistant. After an update it needs a restart too.

## Good to know

**Volume** is the same number as in Sonn. A room with a maximum stays under it.

**On and off** are only there for rooms where Sonn switches the power.

**Announcements** use the alert volume of the room. For another level, give `announce_volume`:

```yaml
action: media_player.play_media
target:
  entity_id: media_player.kitchen
data:
  announce: true
  media:
    media_content_id: media-source://tts/tts.home_assistant_cloud?message=Dinner+is+ready
    media_content_type: music
  extra:
    announce_volume: 0.4
```

Sonn fetches the sound from Home Assistant, so the local address under **Settings > System > Network** has to be one
that the Sonn server can reach.

**Groups** have no leader in Sonn. The first room in the list is the one the music came from; it can leave, and the
others play on. Groups made in the Sonos or B&O app are shown, but can only be changed there.

## Development

```bash
pip install -r requirements_test.txt ruff
pytest
ruff check . && ruff format .
```
