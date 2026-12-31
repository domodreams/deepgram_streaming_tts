# Deepgram Streaming TTS for Home Assistant

[![Validate](https://github.com/domodreams/deepgram_streaming_tts/actions/workflows/validate.yml/badge.svg)](https://github.com/domodreams/deepgram_streaming_tts/actions/workflows/validate.yml)
[![Marketplace or HACS: custom repository](https://img.shields.io/badge/Marketplace%20%2F%20HACS-custom%20repository-41BDF5.svg)](#installation)

Speech-to-text for Home Assistant Assist with [Deepgram](https://deepgram.com). The audio is sent to
Deepgram while you speak, not uploaded at the end, so the text is ready shortly after your last word.

In our test, with six short Italian commands in a synthetic voice, repeated three times:

| From the end of the audio to the text | Median | Slowest |
|---|---|---|
| Recording uploaded at the end | 1.5 s | 5.0 s |
| This integration | 0.2 s | 0.3 s |

Your figures depend on your connection.

## Requirements

- Home Assistant 2025.8 or later
- A [Deepgram API key](https://console.deepgram.com). Deepgram charges for use according to its own
  price list.

## Installation

This button opens the repository in the Marketplace, or in HACS before Home Assistant 2026.11:

[![Open the repository in the Marketplace or in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=domodreams&repository=deepgram_streaming_tts&category=integration)

### Home Assistant 2026.11 or later: Marketplace

HACS is now part of Home Assistant, as the
[Marketplace](https://www.home-assistant.io/integrations/marketplace/).

1. Go to *Settings > Marketplace* and select *Add from link*, in the upper-right corner. If Home
   Assistant asks you to connect GitHub, do it: repositories added from a link need it.
2. Under *GitHub link*, paste `https://github.com/domodreams/deepgram_streaming_tts` and select *Add*.
3. Open *Deepgram Streaming TTS* in the list and select *Install*. Restart only if Home Assistant asks.

### Home Assistant 2025.8 to 2026.10: HACS

1. In [HACS](https://hacs.xyz), open the menu at the top right, choose *Custom repositories*, and add
   `https://github.com/domodreams/deepgram_streaming_tts` with type *Integration*.
2. Download *Deepgram Streaming TTS* and restart Home Assistant.

### Manual

Copy `custom_components/deepgram_streaming_tts` to `/config/custom_components/` and restart
Home Assistant.

## Setup

1. *Settings > Devices & services > Add integration > Deepgram Streaming TTS*, then enter the API key.
   If [ha-deepgram-stt](https://github.com/devqcf/ha-deepgram-stt) is already set up, you can leave the
   key empty: the one it uses at that moment is copied.
2. *Settings > Voice assistants*, open your assistant and choose *Deepgram Streaming* as
   speech-to-text. If it is not in the list, check that the language of the assistant is one the
   chosen model supports.

## Options

| Option | Default | Notes |
|---|---|---|
| Model | Nova-3 | See [Models](#models) |
| Smart formatting | off | Turns a pause into a full stop |
| Punctuation | off | Turns a pause into a full stop |
| Numbers as digits | on | "twenty one" becomes "21" |
| Keep the history | on | Texts and figures of the last 200 commands. Turning it off deletes what was saved, audio included |
| Save the audio | off | Records the voices of the house on the disk of Home Assistant, for the last 50 commands. Turning it off deletes the saved audio |
| Show the page in the sidebar | on | See [The page](#the-page) |
| Price of live audio | 0.0077 | USD per minute, for the estimate of the costs |
| Price of recordings | 0.0043 | USD per minute, for commands sent again as a recording |

With a full stop in the middle ("living room. To 21 degrees") Home Assistant may not recognize the
command. This is why the first two are off. Turn them on if your conversation agent copes with
punctuation, as language models do.

### Models

Nova-3 and Nova-2 are always there. The others come from Deepgram's public list: those of the same two
families that do both live audio and recordings, for example Nova-3-medical. Many of them have only a
few languages. An assistant whose language the model lacks loses this speech-to-text engine; the page
warns you before the change, and names the assistants.

## The page

![The Deepgram page, with this month's figures, the model and the list of commands](https://raw.githubusercontent.com/domodreams/deepgram_streaming_tts/main/images/page.png)

*The commands and the figures in the picture are made up.*

The *Deepgram* page, in the sidebar, is for administrators only. It shows:

- this month: commands, minutes, cost, failures and the median wait from the end of the audio to the
  text (of the commands still in the list);
- the choice of the model, which applies from the next command;
- the last 200 commands, with what was sent, what came back, how sure Deepgram was of each word, and
  the recording if you save the audio. *Only problems* leaves the commands that failed, are empty,
  were sent again as a recording, or have a low confidence.

The monthly totals are kept for 24 months, also when their commands are no longer in the list.

The gear button opens the options of the integration and lets you change the API key.

You can also open it from the *Deepgram Streaming* device of the integration, or from the options. If you
take the page out of the sidebar, it stays at `/deepgram-streaming-tts`: add that to the address
of your Home Assistant, or use it as the navigation path of a dashboard button.

### Costs

Deepgram charges for the length of the audio. Each command gets an estimate: the seconds sent, at the
prices in the options. The default prices are Deepgram's regular list prices of Nova-3 with one
language. Yours may differ with the model, the plan or a promotion. When the live connection breaks
and the recording is sent, both are counted, because both can be charged.

With these permissions on the API key, the page shows Deepgram's own figures:

| Permission | What it adds |
|---|---|
| `usage:read` | The real cost of each command, which replaces the estimate, and the use of the project this month |
| `billing:read` | The balance and what the project spent this month |

Without them the page says which one is missing, and everything else works. After changing the
permissions of the key, press the refresh button on the page. The figures of the project include every
use of it, for example text-to-speech.

## How it behaves

- Home Assistant decides when you have finished speaking, not this integration. If a command is cut
  at a pause, or listening goes on because of a television, changing the speech-to-text engine does
  not help.
- The text is made of all the final pieces Deepgram sends.
- If the live connection fails, the same audio is sent again as a recording.
- If Deepgram rejects the key, Home Assistant asks for a new one. To change a key that works:
  *Settings > Devices & services > Deepgram Streaming TTS*, three-dot menu of the entry, *Reconfigure*, or the
  gear button of the page.

## Privacy

What you say to Assist is sent to Deepgram, in the cloud. The text and the key are never logged.

On the disk of Home Assistant:

- The text of the last 200 commands is saved by default, in `.storage`.
- The audio is not saved unless you turn it on. Then the last 50 commands, up to 60 seconds each, are in
  `deepgram_streaming_tts/audio` in the configuration folder. In Home Assistant
  only administrators can play them; who can read that folder can open them too.
- Both are part of the Home Assistant backups.

To delete: *Clear* on the page deletes commands, totals and audio; each command can also be deleted by
itself (the totals stay). Turning off the option deletes what it had saved, and removing the integration
deletes everything. Backups made before keep their copy.

## Troubleshooting

The entity shows the figures of the last command, empty if it failed:

| Attribute | Meaning |
|---|---|
| `last_path` | `streaming`, or `fallback` if the recording was sent |
| `last_connect_ms` | Time to open the connection, empty if it never opened |
| `last_finish_ms` | From the end of the audio to the text |
| `last_audio_s` | Length of the audio |

For one log line per command, add this to `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.deepgram_streaming_tts: debug
```

Problems and requests: [issues](https://github.com/domodreams/deepgram_streaming_tts/issues).

## Credits and licence

MIT, see [LICENSE](https://github.com/domodreams/deepgram_streaming_tts/blob/main/LICENSE). The language
lists, the shape of the config flow and some strings are adapted from
[ha-deepgram-stt](https://github.com/devqcf/ha-deepgram-stt) by devqcf, also MIT: see
[NOTICE](https://github.com/domodreams/deepgram_streaming_tts/blob/main/custom_components/deepgram_streaming_tts/NOTICE).

This project is not affiliated with Deepgram.
