# Deepgram Streaming TTS for Home Assistant

[![Validate](https://github.com/domodreams/deepgram_streaming_tts/actions/workflows/validate.yml/badge.svg)](https://github.com/domodreams/deepgram_streaming_tts/actions/workflows/validate.yml)
[![Marketplace or HACS: custom repository](https://img.shields.io/badge/Marketplace%20%2F%20HACS-custom%20repository-41BDF5.svg)](#installation)

Text-to-speech for Home Assistant with [Deepgram](https://deepgram.com) Aura and Flux. Each sentence is sent to
Deepgram as soon as it is written, and its audio is passed on while it arrives. A long answer of a
language model starts to be spoken while the model is still writing.

The Aura voices sometimes stop in the middle of the last word when a sentence ends with a number, a date
or a time, for example in Italian. This integration notices, and asks for that sentence again. See
[Sentences that end with a number](#sentences-that-end-with-a-number). The Flux voices do not do this.

For the other direction there is a companion:
[Deepgram Streaming STT](https://github.com/domodreams/deepgram_streaming_stt), speech-to-text.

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

1. *Settings > Devices & services > Add integration > Deepgram Streaming TTS*, then enter the API key and
   choose the default voice. If Deepgram Streaming STT,
   [ha-deepgram-tts](https://github.com/alceasan/ha-deepgram-tts) or
   [ha-deepgram-stt](https://github.com/devqcf/ha-deepgram-stt) is already set up, you can leave the
   key empty: the one it uses at that moment is copied.
2. *Settings > Voice assistants*, open your assistant and choose *Deepgram Streaming* as
   text-to-speech, with a language and a voice.

In an automation, use the action *Text-to-speech: Speak* (`tts.speak`) with the entity
`tts.deepgram_streaming`:

```yaml
action: tts.speak
target:
  entity_id: tts.deepgram_streaming
data:
  media_player_entity_id: media_player.kitchen
  message: The washing machine has finished.
  options:
    voice: aura-2-draco-en  # only for another voice than the default one
```

## Aura or Flux

Both families are in the same lists of voices; the newer ones say *Flux*.

| | Aura-2 | Flux |
|---|---|---|
| Languages | 7 | 42, the ones Deepgram gives in early access included |
| List price of 1000 characters | 0.030 USD | 0.045 USD |
| Italian sentences that end with a number | often cut: checked, and asked again | not cut in our 110 tries |
| Numbers, dates and times in Italian | written out here | read by the voice |

To try Flux, choose one of its voices on [the page](#the-page) and press *Try*, or set it in
*Settings > Voice assistants*. Nothing changes until you choose one: the voice you have stays.

The Flux languages in early access do not read numbers and dates by themselves, says Deepgram: there,
write them in words.

## Options

| Option | Default | Notes |
|---|---|---|
| Default voice | one of the language of Home Assistant | Used where no other is chosen. An assistant with a voice of its own keeps it |
| Keep the history | on | Texts and figures of the last 200 requests. Turning it off deletes what was saved, audio included |
| Save the audio | off | Keeps the audio of the last 50 requests on the disk of Home Assistant. Turning it off deletes the saved audio |
| Show the page in the sidebar | on | See [The page](#the-page) |
| Speak with the servers in Europe | off | See [Voices that stop and start again](#voices-that-stop-and-start-again) |
| Head start of the Flux voices | 1 s | See [Voices that stop and start again](#voices-that-stop-and-start-again) |
| Price of 1000 characters, Aura | 0.030 | USD, for the estimate of the costs |
| Price of 1000 characters, Flux | 0.045 | The same, for the Flux voices |

The voices come from Deepgram's public lists: Aura 2, the older Aura, and Flux. Until they have been read
once there are a few built in, at least one for each language. If a text is in a language that the
default voice does not speak, a voice of that language is used.

## The page

![The Deepgram TTS page, with this month's figures, the default voice and the list of the spoken texts](https://raw.githubusercontent.com/domodreams/deepgram_streaming_tts/main/images/page.png)

*The texts and the figures in the picture are made up.*

The *Deepgram TTS* page, in the sidebar, is for administrators only. It shows:

- this month: texts, characters, audio, cost, failures, how many times a sentence was asked again because
  its audio was cut, and the median time to the first audio (of the texts still in the list);
- the choice of the default voice, which applies from the next text. *Try* speaks a short sentence in
  your browser with the voice selected; it costs a few characters, like any other text;
- the last 200 texts, with the voice, the times, the sentences, what was asked again, the errors, and
  the audio if you save it. *Only problems* leaves the texts that failed, are incomplete, or have an
  end that may still be cut.

The monthly totals are kept for 24 months, also when their texts are no longer in the list.

Home Assistant keeps the audio of what it has spoken and uses it again for the same text and voice. Those
repeats do not reach Deepgram: they cost nothing and are not on this page.

The gear button opens the options of the integration and lets you change the API key.

You can also open it from the *Deepgram Streaming* device of the integration, or from the options. If you
take the page out of the sidebar, it stays at `/deepgram-streaming-tts`: add that to the address
of your Home Assistant, or use it as the navigation path of a dashboard button.

### Costs

Deepgram charges for the characters of the text. Each text gets an estimate: the characters sent, at the
price in the options. The defaults are Deepgram's regular list prices of Aura-2 and Flux when this was written:
check [yours](https://deepgram.com/pricing), which may differ with the voice, the plan or a promotion.
A sentence that is asked again is counted again, because Deepgram can charge for it again.

With these permissions on the API key, the page shows Deepgram's own figures:

| Permission | What it adds |
|---|---|
| `usage:read` | The real cost of each text, which replaces the estimate, and the use of the project this month |
| `billing:read` | The balance and what the project spent this month |

Without them the page says which one is missing, and everything else works. After changing the
permissions of the key, press the refresh button on the page. The figures of the project include every
use of it, for example speech-to-text.

## How it behaves

- The first sentence is sent at once. Up to two more are prepared while one is being spoken, and they are
  always played in order.
- Markdown signs and emojis are left out. Numbers and times go to the Italian Aura voices written as words.
- How much you gain depends on the player. One that plays while it downloads, like the voice satellites,
  starts early. One that wants the whole file first waits for the end anyway. Before Home Assistant
  2026.9 the conversion to MP3 needs about five seconds of audio before it gives the first bytes.
- If a request fails before any audio, it is repeated once. If a sentence fails halfway or cannot be
  spoken, the others are spoken all the same, and the page marks the text as incomplete.
- Home Assistant may keep an incomplete text too, and repeat it as it is. The action
  *Text-to-speech: Clear TTS cache* (`tts.clear_cache`) makes it ask again.
- If Deepgram rejects the key, Home Assistant asks for a new one. To change a key that works:
  *Settings > Devices & services > Deepgram Streaming TTS*, three-dot menu of the entry, *Reconfigure*, or the
  gear button of the page.

### Sentences that end with a number

A whole sentence fades out; one that was cut is still loud in its last instant. When there is a number
among the last four words, the sentence is kept until its audio is complete and this is checked. If it is
cut, it is asked again, up to three more times, and the best one is used.

So a text whose first sentence ends with a number starts a little later, and more so when it has to be
asked again. Other sentences are played while they arrive, and are not asked again. If every attempt is
cut, the last hundredth of a second is softened and the page says *end may be cut*.

This check is off for the Flux voices, which do not need it, and for the English Aura voices: they end
whole sentences abruptly, and it would only slow them down.

### Voices that stop and start again

The audio of Flux usually arrives only a little faster than it is spoken, and now and then at half that
speed. A player that starts at once then runs out of audio in the middle of a sentence. So some of it is
put aside before the first word: one second, or as much as *Head start of the Flux voices* says.

When the audio is arriving too slowly for that to be enough, the wait gets longer by itself, up to five
seconds. In a very slow moment there can still be a stop. A higher value means fewer stops and a later
start; 0 passes the audio on at once. The Aura voices are faster and do not use it.

If you live in Europe, try *Speak with the servers in Europe* first: it sends the texts to
`api.eu.deepgram.com`. From Italy, in 30 pairs of requests made at the same time, 6 of those to the usual
server came too slowly to be heard without stops, and none of those to the European one. The key, the
voices and the list price are the same. The key check, the list of voices and the costs still go through
`api.deepgram.com`.

## Privacy

What Home Assistant speaks is sent to Deepgram, in the cloud. This integration never logs the text or the
key; Home Assistant itself writes the text in its log when a request fails.

On the disk of Home Assistant:

- The text of the last 200 requests is saved by default, in `.storage`. It can be private: messages,
  names, appointments. *Keep the history* turns this off.
- The audio is not saved by this integration unless you turn it on. Then the last 50 requests, up to
  60 seconds each, are in `deepgram_streaming_tts/audio` in the configuration folder. In Home Assistant
  only administrators can play them; who can read that folder can open them too.
- Both are part of the Home Assistant backups.
- Home Assistant keeps its own copy of the audio it has spoken, in the folder `tts`, with every
  text-to-speech engine. `tts.clear_cache` empties it.

To delete: *Clear* on the page deletes texts, totals and audio; each text can also be deleted by itself
(the totals stay). Turning off the option deletes what it had saved, and removing the integration deletes
everything it saved. Backups made before keep their copy.

## Troubleshooting

The entity shows the figures of the last request that reached Deepgram:

| Attribute | Meaning |
|---|---|
| `last_first_audio_ms` | From the first request to the first audio, empty if there was none |
| `last_total_ms` | From the first request to the end |
| `last_audio_s` | Length of the audio |
| `last_sentences` | Sentences sent |
| `last_repeats` | Times a sentence was asked again because its audio was cut |
| `last_cuts` | Sentences whose end may still be cut |

For one log line per request, add this to `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.deepgram_streaming_tts: debug
```

Problems and requests: [issues](https://github.com/domodreams/deepgram_streaming_tts/issues).

## Credits and licence

MIT, see [LICENSE](https://github.com/domodreams/deepgram_streaming_tts/blob/main/LICENSE). The shape of the
config flow and some strings are adapted from
[ha-deepgram-stt](https://github.com/devqcf/ha-deepgram-stt) by devqcf, also MIT: see
[NOTICE](https://github.com/domodreams/deepgram_streaming_tts/blob/main/custom_components/deepgram_streaming_tts/NOTICE).

This project is not affiliated with Deepgram.
