<p align="center">
  <img src="https://upload.wikimedia.org/wikipedia/commons/0/0f/Apple_Music_Logo_%282026%29.svg" alt="Apple Music logo" width="220">
</p>

<h1 align="center">Gamdl<br><sub><sub>Glomatico's Apple Music Downloader</sub></sub></h1>

[![PyPI version](https://img.shields.io/pypi/v/gamdl?color=blue)](https://pypi.org/project/gamdl/)
[![Python versions](https://img.shields.io/pypi/pyversions/gamdl)](https://pypi.org/project/gamdl/)
[![License](https://img.shields.io/github/license/glomatico/gamdl)](LICENSE)
[![Downloads](https://img.shields.io/pypi/dm/gamdl)](https://pypi.org/project/gamdl/)

**Gamdl** is a command-line app for downloading Apple Music songs, albums, playlists, music videos, and uploaded videos. It combines an interactive terminal interface with configurable codecs, metadata tagging, and library organization.

**Join our Discord server:** <https://discord.gg/aBjMEZ9tnq>

**Contents**

- [✨ Features](#features)
- [📋 Prerequisites](#prerequisites)
- [📦 Installation](#installation)
- [🚀 First Run](#first-run)
- [🚀 Usage](#usage)
- [⚙️ Configuration](#configuration)
- [🏷️ Tags and Path Templates](#tags-and-templates)
- [🔄 Migrating to Gamdl 5.x](#migration)
- [🐍 Python API](#python-api)
- [🛠️ Troubleshooting](#troubleshooting)
- [🤝 Contributing](#contributing)
- [📄 License](#license)

<a name="features"></a>

## ✨ Features

- 🎵 **Music downloads** — Songs, albums, playlists, artists, and your personal Apple Music library.
- 🎬 **Video downloads** — Music videos and uploaded/post videos, with quality and stream selection.
- 🎧 **Multiple codecs** — AAC, ALAC, Dolby Atmos, H.264, H.265, and more, when available for the selected media.
- 📝 **Lyrics and metadata** — Embedded tags, artwork, and optional lyrics and playlist files.
- 🖥️ **Interactive interface** — Full-screen selection menus and live download progress.
- 🗂️ **Library tools** — Customizable paths, an optional SQLite media index, and an offline organizer.

<a name="prerequisites"></a>

## 📋 Prerequisites

- **Python 3.10 or newer.**
- **An Apple Account** with an active Apple Music subscription.

Codec and resolution availability varies by track, account, and DRM capabilities.

<a name="installation"></a>

## 📦 Installation

**Recommended:** Install Gamdl with the Widevine extra from [PyPI](https://pypi.org/project/gamdl/). This includes Apple Account authentication, Kotone/FairPlay for song downloads, and Widevine with a bundled L3 device for web AAC and music videos:

```bash
python -m pip install "gamdl[widevine]"
```

Alternatively, **PlayReady** requires your own compatible `.prd` device file:

```bash
python -m pip install "gamdl[playready]"
```

Set `auth.playready_device_path` or pass `--playready-device-path` to use that device. See [DRM Fallback](#drm-fallback) for backend selection and [Video Codec and Resolution](#video-codec-and-resolution) for higher-resolution requirements.

Prebuilt wheels include the native components. If your platform requires a source build, you need Rust and a C/C++20 compiler; see the [native build instructions](native/apple_auth/README.md).

<a name="first-run"></a>

## 🚀 First Run

After installing Gamdl, you can start a download right away:

```bash
gamdl rip "https://music.apple.com/us/album/never-gonna-give-you-up-2022-remaster/1624945511?i=1624945512"
```

If this is your first run, Gamdl will guide you through any settings you haven't configured yet:

1. **Authentication:** Sign in with your Apple Account email and password. Enter a verification code only if Apple requests one. See [Authentication](#authentication).
2. **Output directory:** Choose where your downloads will be saved. Gamdl suggests your operating system's **Music** folder; press **Enter** to accept it or enter a different path.

Gamdl saves your settings and account session for subsequent runs, then starts downloading.

Use `--output-dir PATH` to choose a download folder for one command. For scripts and other non-interactive environments, set up authentication and the output directory beforehand.

<a name="usage"></a>

## 🚀 Usage

Gamdl uses subcommands. Run `gamdl --help` for the command list or `gamdl <command> --help` to see its options.

### Download URLs (`rip`)

Download one or more Apple Music song, album, playlist, music video, or artist URLs:

```bash
gamdl rip "<first Apple Music URL>" "<second Apple Music URL>"
```

Catalog and library sharing links, including Apple Music Classical links, are supported where their corresponding media can be resolved. For artist links, Gamdl opens the artist browser or you can specify categories automatically:

```bash
gamdl rip "<artist URL>" --artist-auto-select main-albums,music-videos
```

Add `--select` to choose album or playlist tracks interactively instead of using the default automatic selection.

### ISRC Input

Download a song or music video using its 12-character International Standard Recording Code (ISRC) without looking up an Apple Music sharing URL:

```bash
gamdl rip isrc:USUM71703085
```

`isrc:` searches both song and music-video catalogs in your account's storefront. A single match downloads directly; multiple matches open an interactive selector. Empty results mean no matching catalog entry was returned in that storefront.

### URL Lists from Local Files

`gamdl rip` automatically recognizes local files alongside direct URLs and `isrc:` inputs—no extra flag is needed:

```bash
gamdl rip songs.txt albums.txt "https://music.apple.com/us/song/example/123456789"
```

Each file contains one Apple Music URL or `isrc:` input per line. Empty lines and lines starting with `#` are ignored; UTF-8 files (including those with a BOM) are supported:

```text
# Favorite songs
https://music.apple.com/us/song/example/123456789
isrc:USUM71703085
```

Files can have any extension, and entries are processed in order, including duplicates. File references *inside* URL lists are not expanded recursively. Inputs that do not begin with `http://`, `https://`, or `isrc:` are treated as file paths; missing files produce an “Invalid URL or file containing URLs not found” error. This behavior applies only to `gamdl rip`.

### Browse Your Library (`library`)

Browse your saved albums, playlists, songs, and music videos:

```bash
gamdl library
```

For automatic category selection without opening the browser:

```bash
gamdl library --library-auto-select albums,playlists
```

### Search (`search`)

Search the Apple Music catalog and interactively select results:

```bash
gamdl search "Thriller" --type song
```

Apple Music is the default search service. Use `--search-api itunes` to search
Apple's public iTunes catalog:

```bash
gamdl search "Caravan Palace" --search-api itunes
```

Set the backend in YAML to make iTunes the default:

```yaml
search:
  api: itunes
```

Use `--search-api apple-music` to override that setting for a command.
iTunes supports songs, music videos and albums, with up to 200 results per
category and an approximate limit of 20 requests/minute. Selected results are
resolved through Apple Music before download; selecting an album expands its tracks:

```bash
gamdl search "Thriller" --search-api itunes --type album
```

Apple Music also supports **Playlists** (editorial and external curators) and
**User playlists** (public, user-shared playlists). Availability varies by query
and storefront. Selecting a playlist expands its tracks for download:

```bash
gamdl search "Michael Jackson" --type playlist
gamdl search "Michael Jackson" --type user-playlist
```

For uploaded videos, use a supported URL with `gamdl rip`; neither search service
supports that media type.

Use `--feeling-lucky` with `--type` to select the first result automatically:

```bash
gamdl search "Thriller" --type song --feeling-lucky
```

<a name="authentication"></a>

### Authentication (`auth`)

Use `gamdl auth` to sign in or validate a saved Apple Account session:

```bash
gamdl auth
```

The same login serves all playback formats. Downloads can also prompt on first use; email, password and a verification code are requested only when needed.

Device identity and sessions are saved in `~/.gamdl/apple-auth.json`. YAML stores the optional account-file path, not your credentials. To select a different account file:

```bash
gamdl auth --apple-auth-path /path/to/account.json
```

To sign in again on the same device or remove its saved login:

```bash
gamdl auth --sign-in-again
gamdl auth --logout
```

Logout clears saved account sessions and Store cookies while retaining the device
identity and provisioning. The next use requires sign-in. It works offline and
does not revoke sessions on Apple's servers. Local logout also supports the
top-level `--no-config` option. `--logout` and `--sign-in-again` are mutually exclusive.

Account files are saved atomically with owner-only permissions on POSIX systems.
An adjacent `.lock` file prevents concurrent use of the same account file.

### Maintain the Media Database (`database`)

The optional SQLite index stores information about downloaded files. You can inspect, scan, and prune its records:

```bash
gamdl database info
gamdl database scan --dry-run
gamdl database scan
gamdl database prune --dry-run
```

`scan` discovers supported local files using their embedded catalog IDs. `prune` removes *database records* for missing files, not media files; it asks for confirmation unless `--yes` is supplied.

### Organize Existing Files (`organize`)

Organize local media using its embedded tags and your configured filename templates:

```bash
gamdl organize --dry-run
gamdl organize
```

The organizer can update database paths and relative M3U playlist references. It avoids overwriting occupied destinations. **Review the dry run first**, especially when changing templates.

It also moves track-specific cover and lyrics sidecars. If every media file in an old album folder is successfully relocated to the same new folder, recognized shared album artwork (`Cover.jpg`, `folder.jpg`, and JPG/JPEG/PNG variants) follows the album. Existing destination artwork is never replaced; unrelated files and ambiguous shared covers remain in place. Old directories are removed only if empty. Artwork orphaned by a **previous** organize run may require manual relocation because the old media-to-folder relationship is no longer available.

When media paths change, `organize` repairs their references inside existing `.m3u8` playlists without changing playlist names or metadata headers. For an already-organized library, use `gamdl organize --playlists-only` (or add `--dry-run` to preview path repairs).

### Sync Apple Music Playlists (`sync playlists`)

Reconcile existing local `.m3u8` playlists with their Apple Music catalog IDs, including new, removed, and reordered tracks:

```bash
gamdl sync playlists --dry-run
gamdl sync playlists --dry-run --verbose
gamdl sync playlists
gamdl sync playlists --no-download
gamdl sync playlists --playlist 'Playlists/Apple Music/Oliver Tree_ essenciais.m3u8'
```

Gamdl matches catalog IDs against the local SQLite index and embedded media tags.

- Only playlists needing changes appear by default; `--verbose` includes all playlists and individual track changes.
- Unique missing tracks are downloaded with your configured codecs and concurrency, reusing shared tracks across playlists. `--no-download` skips this step.
- Track order and duplicate entries are preserved. Removing a playlist entry never deletes the local media file.
- Incomplete responses or failed downloads leave the affected playlist unchanged. Playlist names and metadata headers are retained.
- Large removals require `--yes`; use `--dry-run` to inspect the changes first.

### Interactive Controls

| Key | Action |
| --- | --- |
| Up / Down | Move between options |
| Left / Right | Browse pages; Right opens artist/search categories |
| Space | Mark or unmark items in a multi-select menu (artist categories may also be marked) |
| Ctrl + A | Select all items where supported |
| Enter | Open/confirm the highlighted option on navigation and single-choice menus; start downloading the marked items on multi-select item pages |
| B | Return to media types in the search browser |

Artist and search category lists also have a **Download selected** row to
confirm previously marked items.

<a name="configuration"></a>

## ⚙️ Configuration

Gamdl stores its configuration in a `.gamdl` folder inside your **home directory** (your user profile folder on Windows). For example:

```text
Windows: C:\Users\<username>\.gamdl\config.yml
Linux:   /home/<username>/.gamdl/config.yml
macOS:   /Users/<username>/.gamdl/config.yml
```

Gamdl creates a configuration file automatically on first use when needed. To find its location, create one manually, or inspect the effective settings, use:

```bash
gamdl config path
gamdl config init
gamdl config show
gamdl config validate
```

CLI options override YAML values for the current command. You can specify another file with the top-level `--config PATH` option, or use `--no-config` to ignore your saved settings. Do not run `config init --force` unless you want to replace your existing file.

Option headings below show the **YAML key / CLI flag** where both exist. Options without a YAML key are marked as CLI-only.

### Authentication Settings

#### Account File (`auth.apple_auth_path` / `--apple-auth-path`)

Select the saved account file; the default is `~/.gamdl/apple-auth.json`.
See [Authentication](#authentication) for sign-in and logout commands.

<a name="drm-fallback"></a>

#### DRM Fallback (`auth.drm_fallback` / `--drm-fallback`)

Kotone/FairPlay is enabled by default and preferred for supported song HLS. The fallback
handles web AAC and music-video tracks using the same Apple Account login.
`auto` selects PlayReady when `playready_device_path` is set; otherwise it selects
Widevine. Explicit `widevine` or `playready` overrides that selection.
Selection stays fixed: missing libraries, invalid devices, incompatible signaling
and license errors are reported without switching backends.

```yaml
auth:
  drm_fallback: auto
  disable_kotone: false
  widevine_device_path: null
  playready_device_path: null
```

`--widevine-device-path` selects a `.wvd`; when unset, Widevine uses the bundled
L3 device. `--playready-device-path` selects the required `.prd`. The matching YAML
keys are `auth.widevine_device_path` and `auth.playready_device_path`. Backend
libraries are loaded only when needed; see [Installation](#installation) for extras.

`auth.disable_kotone` defaults to **`false`**. Set it to `true` or pass
`--disable-kotone` to use only the selected fallback. `--no-disable-kotone`
overrides a saved disable setting.
Selecting ALAC with Kotone disabled displays a warning that lossless licenses
may be unavailable through Widevine/PlayReady.

FairPlay currently supports v1 song licenses. Unsupported license formats and
playlists rotating between multiple track keys fail explicitly.

#### Storefront and Language (`auth.storefront` / `--storefront`, `auth.language` / `--language`)

Set the Apple Music storefront with a two-letter country code such as `br`, and the metadata language with a tag such as `pt-BR`. The storefront is normally detected from your account; the default language is `en-US`.

### Song Downloads

#### Codec Priority (`download.song_codec_priority` / `--song-codec-priority`)

Select codecs in preference order from the streams available for each track. **Default:** `aac`.

```yaml
download:
  song_codec_priority:
    - alac
    - atmos
    - aac
```

```bash
gamdl rip "<song URL>" --song-codec-priority alac,atmos,aac
```

- **`aac`** uses HLS and normally uses FairPlay. **`aac-web`** uses the separate web-playback stream and requires Widevine/PlayReady.
- **`alac`** automatically chooses the highest-quality ALAC available: Hi-Res (above 48 kHz) first, then standard Lossless (up to 48 kHz). Within a tier it favors higher sample rates, then bit depths, then bitrates. Store streams take precedence over Apple Music asset streams at the same tier. The actual downloaded codec is still recorded as `alac-hires` or `alac-lossless`, not `alac`.
- **`alac-lossless`** and **`alac-hires`** remain available when you want to request a specific tier. The tiers are identified from HLS audio-group metadata.

#### Song Codec Specifications

These are **typical Apple Music profiles**. Actual bitrates, sample rates and available streams come from each track's HLS manifest.

| Codec | Typical bitrate | Audio characteristics |
| --- | --- | --- |
| `aac` | 256 kbps | AAC, up to 48 kHz; HLS |
| `aac-he` | 64 kbps | HE-AAC, up to 48 kHz; HLS |
| `aac-binaural` | 256 kbps | AAC binaural mix; HLS |
| `aac-downmix` | 256 kbps | AAC downmix; HLS |
| `aac-he-binaural` | 64 kbps | HE-AAC binaural mix; HLS |
| `aac-he-downmix` | 64 kbps | HE-AAC downmix; HLS |
| `aac-web` | 256 kbps | AAC, typically 44.1 kHz; web playback |
| `aac-he-web` | 64 kbps | HE-AAC, typically 44.1 kHz; web playback |
| `atmos` | 768 kbps | Dolby Atmos (E-AC-3 JOC); HLS |
| `ac3` | 640 kbps | Dolby Digital (AC-3); HLS |
| `alac` | Variable (lossless) | Best available ALAC tier; typically up to 24-bit/192 kHz |
| `alac-lossless` | Variable (lossless) | ALAC at 48 kHz or below; HLS |
| `alac-hires` | Variable (lossless) | ALAC above 48 kHz; HLS |

Gamdl warns after authentication when Apple Music reports account content restrictions, which may prevent some tracks from downloading.

#### Exact Codec (`download.song_codec` / `--song-codec`)

Request one specific codec instead of a fallback list. The default is `null`. Use `--ask-song-codec` (CLI-only) to choose a stream interactively; it requires a terminal. `ask` is not a codec identifier.

For example, `gamdl rip "<song URL>" --song-codec alac` requests the best available ALAC tier without specifying a fallback to another format.

#### Lyrics (`output.lyrics_file_format`, `output.embedded_lyrics_format`)

Choose the lyrics representation independently for external sidecars and embedded metadata:

```yaml
output:
  lyrics_file_format: lrc
  embedded_lyrics_format: text
```

Use `--lyrics-file-format` and `--embedded-lyrics-format` to override these settings. Both accept `lrc`, `srt`, `ttml`, `enhanced-ttml`, `text`, and `enhanced-lrc`.

| Format | External extension | Behavior |
| --- | --- | --- |
| `lrc` | `.lrc` | Standard line timestamps |
| `enhanced-lrc` | `.lrc` | Word/syllable timestamps when available; otherwise standard line LRC |
| `srt` | `.srt` | Subtitle cues from lines with start and end timestamps |
| `ttml` | `.ttml` | Original Apple Music TTML |
| `enhanced-ttml` | `.ttml` | Original syllable-timed Apple Music TTML; unavailable without syllable timing |
| `text` | `.txt` | Plain lyrics without timing |

**External files are strict:** if the selected format cannot be produced, Gamdl reports the lyrics sidecar as unavailable rather than silently saving a different type. The only exception is `enhanced-lrc` degrading to line LRC when syllable timing is missing. Existing media is reused when only a sidecar needs to be created or refreshed; an existing sidecar with a different extension is not mistaken for the requested format. Since `ttml` and `enhanced-ttml` share the same extension, Gamdl compares the requested XML before reusing an existing `.ttml` sidecar.

**Embedded lyrics** use the standard `©lyr` text metadata atom, even when formatted as LRC, SRT or TTML. If the requested embedded representation is unavailable, Gamdl falls back to line LRC when synchronized, then plain text. Some players display embedded timestamps or XML as literal text instead of synchronized lyrics, so `text` remains the default.

Sidecars are enabled by default (`no_lyrics_file: false`). Set `output.no_lyrics_file: true` or use `--no-lyrics-file` to disable external lyrics; to omit embedded lyrics, add `lyrics` to `output.exclude_tags` or use `--exclude-tags lyrics`. `--no-tag` also disables embedded lyrics. These controls are independent of the format settings.

#### Lyrics Only (`--lyrics-only`, CLI-only)

Download lyrics without downloading audio:

```sh
gamdl rip "<song or album URL>" --lyrics-only
gamdl rip "<song or playlist URL>" --lyrics-only --lyrics-file-format enhanced-ttml
```

Also available for `library` and `search`. The legacy `--synced-lyrics-only` spelling is accepted as an alias. The selected `--lyrics-file-format` applies (default: `lrc`), including plain text and the usual format availability/fallback rules.

This mode uses Apple Music catalog metadata for filename templates and bypasses playback requests, stream selection and DRM setup. Catalog names can differ from playback-based audio filenames. Authentication is still required. Existing lyrics follow the normal overwrite/format-refresh rules; missing lyrics and non-song items are reported as skipped.

`--lyrics-only` takes precedence over `--no-lyrics-file`, including a saved `output.no_lyrics_file: true`. Audio codec/quality, embedded tags, cover saving, album-date overrides, media database and playlist-file settings do not apply; only lyrics files are written.

### Music Videos and Uploaded Videos

#### Codec Priority (`download.music_video_codec_priority` / `--music-video-codec-priority`)

Set the order for video codecs: `h264` or `h265`. **Default:** `h264`, then `h265`.

```yaml
download:
  music_video_codec_priority:
    - h265
    - h264
```

```bash
gamdl rip "<music video URL>" --music-video-codec-priority h265,h264
```

<a name="video-codec-and-resolution"></a>

#### Video Codec and Resolution (`download.music_video_codec` / `--music-video-codec`, `download.max_height` / `--max-height`)

Select an exact video codec, or keep `null` to use the priority list. The maximum requested height defaults to `1080` pixels; higher resolutions depend on stream availability and your DRM capabilities. Use `--ask-music-video-streams` (CLI-only) to select audio and video streams interactively.

**Videos above 1080p require a Widevine L1 or PlayReady SL3000 (SL3K) device.** The bundled Widevine device is L3 and does not meet that requirement. Use `--widevine-device-path` or `--playready-device-path` for the selected backend if you increase `--max-height` beyond 1080. Gamdl warns when it detects an insufficient device security level; the warning does not prevent downloading, and a higher security level alone does not guarantee a compatible license or stream.

Historically, Apple Music has offered the following music-video resolutions:

| Codec | Typical resolutions |
| --- | --- |
| `h264` (AVC) | 240p, 360p, 480p, 540p, 720p, 1080p |
| `h265` (HEVC) | Up to 2160p, including 1440p and 2160p variants |

Gamdl selects from the video's actual HLS renditions within `--max-height`; raise that limit to request resolutions above 1080p.

#### Music Video Audio Selection

For music videos, Gamdl automatically selects the **highest-bitrate AAC** track available. If no AAC rendition is available, it falls back to the **highest-bitrate HE-AAC** track. It never automatically selects Dolby Atmos or AC-3, even if those are marked as the default audio tracks in the HLS manifest.

Audio may come from a different audio group than the chosen video variant. When needed, Gamdl reads audio playlist metadata to estimate bitrate without downloading media segments. If an audio bitrate cannot be determined, the playlist's default designation and stereo group are used as tiebreakers. If neither AAC nor HE-AAC is available, automatic selection reports an unavailable stream rather than choosing a surround codec. To select an audio stream manually (including Atmos or AC-3), use `--ask-music-video-streams`.

#### Music Video Container (`output.music_video_container` / `--music-video-container`)

Music videos are saved as `.m4v` files by default, with M4V branding. Select `mp4` to save `.mp4` files with `mp42` branding instead; audio and video are still muxed losslessly. This setting does not affect songs or uploaded videos.

```yaml
output:
  music_video_container: mp4
```

```bash
gamdl rip "<music video URL>" --music-video-container mp4
```

#### Uploaded Video Quality (`download.uploaded_video_quality` / `--uploaded-video-quality`)

Choose an uploaded video's asset variant when you need to override automatic quality selection. Use `--ask-uploaded-video-quality` (CLI-only) for an interactive choice.

The available identifiers, in the default preference order, are:

| Identifier | Apple Music asset variant |
| --- | --- |
| `1080pHdVideo` | 1080p HD |
| `720pHdVideo` | 720p HD |
| `sdVideoWithPlusAudio` | Standard definition with enhanced audio |
| `sdVideo` | Standard definition |
| `sd480pVideo` | 480p SD |
| `provisionalUploadVideo` | Provisional upload |

These are Apple Music asset names, not guaranteed resolutions or bitrates. Gamdl uses the best available variant in this order unless you select a specific one.

### Download Behavior

#### Download Concurrency (`download.segment_concurrency` / `--segment-concurrency`, `download.concurrent_downloads` / `--concurrent-downloads`)

`segment_concurrency` controls parallel media-segment HTTP requests for an individual track (**default:** `8`); it does not directly limit Apple Music metadata or playback API requests. `concurrent_downloads` controls how many media items download simultaneously (**default:** `2`). Higher parallelism can indirectly result in overlapping API calls.

#### Existing Files (`download.overwrite` / `--overwrite`)

Existing files are skipped by default (`download.overwrite: false`). Use the `--overwrite` flag or set `download.overwrite: true` to replace them. `--no-overwrite` overrides a YAML `true` value for one command. Songs use their configured filename directly; music videos can receive numbered suffixes (`Title 2.m4v`) to avoid filename collisions.

#### Error Handling (`download.fail_fast` / `--fail-fast`)

The default is to continue processing remaining items after individual failures (`fail_fast: false`). Set `download.fail_fast: true` or use `--fail-fast` to stop after an error.

See [Error Tracebacks](#error-tracebacks) for diagnostic output options.

#### Automatic Selection (`download.artist_auto_select` / `--artist-auto-select`, `download.library_auto_select` / `--library-auto-select`)

Choose artist categories such as `main-albums`, `singles-eps`, `top-songs`, and `music-videos`, or library categories such as `albums`, `playlists`, `songs`, and `music-videos`. CLI values are comma-separated; YAML values are lists. Both options default to empty lists, meaning their respective browsers are used.

### Metadata and Artwork

#### Tagging (`output.no_tag` / `--no-tag`, `--tag`)

Metadata tagging is enabled by default (`output.no_tag: false`). Use `--no-tag` to skip writing metadata tags for one command, or `--tag` to enable them even when disabled in YAML.

#### Excluded Tags (`output.exclude_tags` / `--exclude-tags`)

Exclude specific metadata fields, including `cover`, without disabling all tagging. Configure a YAML list or use comma-separated names on the CLI:

```yaml
output:
  no_tag: false
  exclude_tags:
    - comment
    - title_sort
    - cover
```

```bash
gamdl rip "<song URL>" --exclude-tags comment,title_sort,cover
```

See [Tags and Path Templates](#tags-and-templates) for every accepted exclusion name, including fields that use different names in path templates.

#### Album Release Date (`download.use_album_date` / `--use-album-date`)

Songs normally use the release date returned by playback metadata. Set `download.use_album_date: true` or `--use-album-date` to prefer the album's release date, fetched from iTunes using its album ID. This option defaults to `false`. When no album ID or release date is available, the song's original date is retained. The album lookup is cached across songs on the same album. `--no-use-album-date` overrides a YAML `true` value for one command. This setting also applies to downloads performed by `gamdl sync playlists`.

#### Date Tag Template (`output.date_tag_template` / `--date-tag-template`)

The date stored in the media file's `©day` (or MP3 `TDRC`) tag supports Python `strftime` formatting. The default is `%Y-%m-%dT%H:%M:%SZ`; use `%Y` for the release year or `%Y-%m-%d` for a calendar date:

```yaml
download:
  use_album_date: true
output:
  date_tag_template: "%Y-%m-%d"
```

Use `--date-tag-template "%Y"` to override the template for a command. Full ISO timestamps and partial dates (year or year-month) are supported; missing month/day components become January/1 for formatting. If Apple supplies an unrecognized date, its original value is preserved. This affects **only the date written to the media tag**; date placeholders in filenames and the original date stored in the database remain unchanged. Existing files are not retagged unless overwritten.

#### Artwork (`output.save_cover`, `output.cover_format`, `output.embedded_cover_size`, `output.file_cover_size`)

Embedded artwork is normally included when tagging is enabled. Saving a separate artwork file is disabled by default. Choose `jpg` (default) or `png` for cover format. Both cover sizes default to **1200 × 1200 pixels**, independently configurable:

```yaml
output:
  embedded_cover_size: 600
  file_cover_size: 2400
  save_cover: true
```

Use `--embedded-cover-size` and `--file-cover-size` to override these per command. Either value may also be `max`, which requests the maximum artwork Apple offers using `10000x0w-999.jpg` or `10000x0w-999.png` instead of a square pixel dimension. For example, `file_cover_size: max` saves the highest-resolution available cover while retaining smaller embedded artwork. The returned dimensions depend on Apple's source image.

If the sizes match (including both set to `max`), Gamdl reuses the artwork bytes for the saved cover. If the sizes differ, it fetches separate resolutions from Apple Music. `--exclude-tags cover` affects only embedded artwork, not the external cover. `--no-tag` disables embedding, while `--save-cover` still saves an external image.

External artwork for songs uses the shared filename `Cover.jpg` (or `Cover.png`) inside the album folder, including when downloading individual songs or playlist tracks. Music videos and uploaded videos instead use the media filename, for example `Video.m4v` and `Video.jpg`. When overwrite is disabled, an existing shared album cover is reused rather than fetched and replaced for every track.

### Files and Folders

#### Output Directory (`output.directory` / `--output-dir`)

The default is `null`, which prompts for a folder on first download and saves your choice in `config.yml`. Gamdl suggests your operating system's Music directory, including relocated Windows folders and Linux XDG settings.

Use `--output-dir PATH` to bypass the prompt and override the destination for a command, or set `output.directory` directly in YAML. Non-interactive downloads require one of these explicit paths. `output.temp_path` / `--temp-path` optionally selects a working directory for temporary download files.

#### Filename Templates (`output.*_template` / matching CLI options)

Configure album, compilation, no-album, playlist, and filename templates. Each has a corresponding CLI flag, such as `--album-folder-template` or `--single-disc-file-template`.

```yaml
output:
  album_folder_template: "{album_artist}/{album}"
  single_disc_file_template: "{track:02d} {title}"
  multi_disc_file_template: "{disc}-{track:02d} {title}"
  playlist_folder_template: "Playlists/{playlist_artist}"
```

The complete list of supported placeholders, their meanings, and the corresponding tag names is in [Tags and Path Templates](#tags-and-templates).

Use `output.truncate` / `--truncate` to limit filename component length when needed.

### Playlists

#### Save Playlists (`output.save_playlist` / `--save-playlist`)

Enable generation of relative-path `.m3u8` files for Apple Music playlists. It is disabled by default. The playlist folder and filename templates live under `output.playlist_folder_template` and `output.playlist_file_template`.

### Database

#### Media Index (`database.disabled` / `--no-database`, `database.path` / `--database-path`)

The SQLite index is enabled by default. It tracks downloaded files with portable paths relative to `output.directory`, their codecs and their most relevant album/playlist source. Disable it with `database.disabled: true` or `--no-database`. The database defaults to `media.sqlite3` in the same `.gamdl` folder as `config.yml`, and `database.path` remains configurable. The first creation of each file is reported as `Created config at …` or `Created database at …`. Custom configuration paths are supported through `--config` or `GAMDL_CONFIG`.

With the index enabled, `rip` checks existing catalog IDs **before** fetching per-track tags, playback streams, lyrics, or decryption information. With overwrite disabled (default), an indexed file that still exists within the output library can be reused directly. Existing cover/lyrics sidecars are also reused without network requests; missing sidecars can still be fetched, and playlist entries are finalized normally. Explicit codec selections, single-codec priorities without a verified matching codec, and `--overwrite` bypass the early skip so codec changes are not silently mistaken for existing matches. The same indexed ID information is used for local track resolution in `sync playlists`.

```yaml
database:
  disabled: false
  save_metadata: false
```

Set `save_metadata: true` (or `--save-metadata`) to also store resolved tags in separate `songs`, `music_videos`, and `uploaded_videos` tables. Metadata writes reuse tags already resolved during downloading and **do not** save artwork or lyrics in SQLite. `gamdl database scan` indexes existing local media, checks local M3U playlists and complete albums to reconstruct source membership, and fills any missing metadata from embedded tags when `save_metadata` is on; it never downloads media or contacts Apple Music.

### Interface

#### Progress Display (`ui.no_progress` / `--no-progress`)

Live progress is enabled by default (`ui.no_progress: false`). Set `ui.no_progress: true` or use `--no-progress` to disable it. `ui.max_visible_tracks` / `--max-visible-tracks` controls the number of track rows shown at once (**default:** `5`).

<a name="error-tracebacks"></a>

#### Error Tracebacks (`ui.no_tracebacks` / `--no-tracebacks`)

For `rip`, `library`, `search`, and `sync playlists`, expected errors appear as short messages. Unexpected exceptions, including DRM license failures, print full tracebacks after the final results. Set `ui.no_tracebacks: true` or pass `--no-tracebacks` to hide them. Remove tokens, cookies and signed URLs before sharing tracebacks.

<a name="tags-and-templates"></a>

## 🏷️ Tags and Path Templates

Gamdl separates **path placeholders** (used in filenames and folders) from **tag exclusions** (used to omit embedded metadata). Some names differ between the two. This reference lists every supported name.

### Path Template Placeholders

Use these placeholders in the `output.*_template` settings or their CLI equivalents:

| Placeholder | Value | Corresponding tag for `--exclude-tags` |
| --- | --- | --- |
| `{album}` | Album title | `album` |
| `{album_artist}` | Album artist | `album_artist` |
| `{album_id}` | Apple Music album ID | `album_id` |
| `{artist}` | Track or video artist | `artist` |
| `{artist_id}` | Apple Music artist ID | `artist_id` |
| `{composer}` | Composer name | `composer` |
| `{composer_id}` | Apple Music composer ID | `composer_id` |
| `{date}` | Release date, normally a `YYYY-MM-DD` string | `release_date` |
| `{disc}` | Disc number | `disc_number` |
| `{disc_total}` | Total discs | `disc_total` |
| `{media_type}` | Numeric media type identifier | `media_type` |
| `{playlist_artist}` | Playlist curator or artist | — |
| `{playlist_id}` | Apple Music playlist ID | — |
| `{playlist_title}` | Playlist title | — |
| `{playlist_track}` | Track position in the playlist (1-based) | — |
| `{title}` | Song or video title | `title` |
| `{title_id}` | Apple Music song or video ID | `title_id` |
| `{track}` | Track number | `track_number` |
| `{track_total}` | Total tracks | `track_total` |

For example, `{track:02d} {title}` produces `01 Song Title` when a track number is available. Standard Python format specs for numeric fields work; arbitrary expressions, attribute access, and indexing are not allowed.

The `{date}` placeholder uses the original release-date text. To select part of a date, use **strftime** specifiers such as `{date:%Y}` (year), `{date:%Y-%m}` (year and month), or `{date:%d}` (day). ISO-formatted dates and timestamps are supported; year-only and year-month values are also accepted, with missing month/day components assumed to be January/1 when formatting. Missing or invalid dates use the `Unknown Date` fallback.

Playlist placeholders are populated when playlist context is available; otherwise, fallback text is used. Missing metadata also uses readable fallbacks such as `Unknown Artist` or `Unknown Album`, or an empty string for missing numbers. Gamdl sanitizes invalid filename characters and restricts path components to safe lengths. Excluding an embedded tag does **not** remove its value from filename formatting.

### Excludable Metadata Tags

These are all **32** valid names for `output.exclude_tags` and `--exclude-tags`:

| Tag name | Metadata omitted from the saved file |
| --- | --- |
| `title` | Song or video title |
| `artist` | Track artist |
| `album` | Album title |
| `album_artist` | Album artist |
| `title_id` | Apple Music song or video ID |
| `artist_id` | Apple Music artist ID |
| `album_id` | Apple Music album ID |
| `track_number` | Track number (template: `{track}`) |
| `track_total` | Total tracks |
| `disc_number` | Disc number (template: `{disc}`) |
| `disc_total` | Total discs |
| `release_date` | Release date (template: `{date}`) |
| `genre` | Genre text |
| `genre_id` | Apple Music genre ID |
| `isrc` | International Standard Recording Code |
| `xid` | Apple Music external identifier |
| `title_sort` | Title used for sorting |
| `artist_sort` | Artist used for sorting |
| `album_sort` | Album title used for sorting |
| `composer` | Composer name |
| `composer_id` | Apple Music composer ID |
| `composer_sort` | Composer used for sorting |
| `copyright` | Copyright notice |
| `comment` | Comment text |
| `compilation` | Compilation flag |
| `gapless` | Gapless playback flag |
| `explicit` | Explicit-content flag |
| `storefront` | Numeric Apple Music storefront ID |
| `media_type` | Numeric media type identifier |
| `rating` | Content/parental rating |
| `lyrics` | Embedded plain-text lyrics |
| `cover` | Embedded cover artwork |

For example, `--exclude-tags lyrics,cover,comment` omits those embedded fields while keeping the remaining tags. `cover` affects embedded artwork; separate artwork files are controlled by `--save-cover`. Likewise, excluding `lyrics` does not disable external lyrics files—use `--no-lyrics-file` for that.

Use `--no-tag` to disable embedded tagging altogether. Only metadata provided for a given item can be written, even when a tag is not excluded.

<a name="migration"></a>

## 🔄 Migrating to Gamdl 5.x

### From 4.x

5.x replaces Wrapper/Temari with bundled Apple Account authentication and Kotone.
If you used Wrapper, exported cookies or manual tokens, run `gamdl auth` to
establish an Apple Account session.

Keep your existing `config.yml`. Gamdl normalizes it on load, preserving supported
download, output and database settings. A permission-restricted `config.yml.bak`
is created if one does not already exist. Use `gamdl config show` to review the
effective settings.

The obsolete `auth.mode`, `auth.wrapper_url`, `auth.cookies_path` and
`auth.media_user_token` keys are removed. Their CLI equivalents (`--auth-mode`,
`--wrapper-url`, `--cookies-path`, `--media-user-token`) are no longer accepted.
Update scripts for these option changes:

| Previous setting / CLI flag | 5.x replacement |
| --- | --- |
| `auth.drm_backend` / `--drm-backend` | `auth.drm_fallback` / `--drm-fallback`: `auto`, `widevine` or `playready` |
| `auth.device_path` / `--device-path` | `auth.playready_device_path` / `--playready-device-path` when the old backend was PlayReady; otherwise `auth.widevine_device_path` / `--widevine-device-path` |
| `download.concurrency` / `--concurrency` | `download.segment_concurrency` / `--segment-concurrency`; parallel tracks use `download.concurrent_downloads` / `--concurrent-downloads` |

**An explicit Widevine or PlayReady backend migrates with `disable_kotone: true`**
to preserve its previous behavior. To adopt the 5.x defaults, set
`auth.disable_kotone` to `false` and `auth.drm_fallback` to `auto`.
See [DRM Fallback](#drm-fallback) for selection rules and device settings.

Python integrations should use `AppleMusicApi.create()` or `from_apple_auth()`
for account sign-in and `Drm.from_account(api)` for DRM selection. The public
Wrapper client and cookie/token-based factories have been removed.

### From 3.x

Apply the authentication and DRM changes above, plus these CLI/configuration changes:

- **Subcommands:** Use `gamdl rip URL` instead of passing URLs directly to `gamdl`.
- **YAML configuration:** Run `gamdl config init` and transfer your preferences from the old INI file. INI files are not imported automatically.
- **Codec selection:** The default is HLS `aac` rather than `aac-web`. `alac` selects the best available lossless tier. Use dedicated interactive flags such as `--ask-song-codec`; codec priorities accept comma-separated CLI values or YAML lists.
- **Tags and templates:** Use `--no-tag` instead of `--exclude-tags all`. Check [Tags and Path Templates](#tags-and-templates) for placeholder/exclusion names; strftime date placeholders such as `{date:%Y}` remain supported.
- **Database:** Move an incompatible 3.x SQLite index aside or choose a new `database.path`, then use `gamdl database scan` to index existing media. Older schemas are not upgraded automatically.
- **Processing and integrations:** Native decryption/muxing replaces the external-tool workflow. Review `gamdl rip --help` for supported flags and the [Python API](#python-api) for updated imports.
- **Legacy playlists:** `gamdl organize` can repair paths, but missing metadata headers require manual restoration.

<a name="python-api"></a>

## 🐍 Python API

Gamdl also provides asynchronous Python APIs for catalog access, media resolution, downloading, and media processing. For example, to fetch a song's metadata using a saved Apple Account session:

```python
import asyncio

from gamdl.api import AppleMusicApi
from gamdl.media import MediaResolver


async def main():
    api = await AppleMusicApi.from_apple_auth()
    async with api:
        resolver = MediaResolver(api)
        async for song in resolver.from_song("1228739609"):
            metadata = await song.get_metadata()
            print(metadata["attributes"]["name"])


asyncio.run(main())
```

Use async context managers to release connections and the account-file lock.
Pass a `state_path` to `from_apple_auth()` to select another saved account.
After closing the client, `await AppleMusicApi.logout_apple_auth(state_path)`
clears its local login.

For downloads, pass `Drm.from_account(api)` to `Downloader` and resolve media
with `Song.from_id(track_id, api=api)` or `MediaResolver`. Lower-level integrations
can use `Streamer`, `Muxer` and `PathFormatter` directly.

`await api.get_playback(track_id)` requests signed Store playback.
`await api.start_playback_lease()` starts an explicit playback lease; ordinary
dispatch does not start or renew one. `await api.get_fairplay_key(track_id, key_uri)`
returns an in-memory `ContentKey`; content keys and licenses are never persisted.

### Package Organization

| Package | Responsibility |
| --- | --- |
| `gamdl.api` | Apple Music and iTunes clients |
| `gamdl.media` | Media discovery, resolution and stream selection |
| `gamdl.download` | Download orchestration, metadata, paths and local media storage |
| `gamdl.drm`, `gamdl.stream`, `gamdl.muxer` | Licensing, streaming/decryption and muxing |
| `gamdl.transport` | Shared HTTP transports |
| `gamdl.cli` | Commands, configuration, terminal UI and CLI workflow helpers |

Within `cli`, `commands/` contains command entry points, `tui/` handles terminal
interaction, `search.py` adapts search results for the browser, and `sync/`
provides playlist reconciliation helpers used by the sync and database commands.
Shared pagination, exceptions and logging live at the package root; reusable
library packages do not depend on `cli`.

### Apple Music API Modules

`AppleMusicApi` is the public entry point and owns the session lifecycle. Its implementation is organized under `src/gamdl/api/apple_music/`:

- `amp/`: shared account validation, catalog, library, search, Assets, and pagination.
- `web/`: developer-token discovery, web playback, and license exchange.
- `app/`: bundled SDK sign-in, saved device/session state, signed Store playback, explicit leases, and the private Kotone license adapter.
- `credentials.py`: in-memory tokens and request headers shared by AMP and web endpoints.

AMP and web endpoint groups share the facade's HTTP client. App requests use a separately owned SDK device and transport. Import `AppleMusicApi` from `gamdl.api` or `gamdl.api.apple_music`.

### HTTP Transports

`gamdl.transport` provides `ApiHttpClient` and `RequestPacer` for authenticated API
requests, pacing and retries. `PublicTransport` fetches public HTTPS resources
without forwarding caller credentials or cookies, including across redirects.
HLS parsing lives in `media.stream.StreamTransport`. Borrowed HTTPX clients remain
caller-owned; existing `gamdl.api` and `gamdl.api.http` transport imports are supported.

<a name="troubleshooting"></a>

## 🛠️ Troubleshooting

**Authentication fails:** Retry `gamdl auth`. To refresh an expired session on the saved device, use `gamdl auth --sign-in-again`.

**Sign-in succeeds but the Store declines playback (`m-allowed=false`):** This message alone doesn't identify the cause. When reporting it, include the failing step and any numeric Store codes from the error line. Don't share your account file or the raw Store response.

If Apple reports an offline device limit (as in [#368](https://github.com/glomatico/gamdl/issues/368), `failureType=3058`), check your [authorized computers](https://support.apple.com/en-us/118292) in Apple Music. If you're at the limit, deauthorize one computer you no longer use and retry the download. If you can't access the old computer, you can use **Deauthorize All**, then reauthorize each computer you still use. Apple limits **Deauthorize All** to once a year.

**A codec or stream is unavailable:** Not every track offers every codec. Try `--ask-song-codec`, `--ask-music-video-streams`, or the default `aac` HLS codec. You can still try `aac-web` with Widevine/PlayReady when appropriate.

**DRM initialization fails:** Verify that the relevant extra (`widevine` or `playready`) is installed, that a required device file is available, and that the stream supports the selected backend.

**A download is skipped:** The default is `download.overwrite: false`. Use `--overwrite` if you intentionally want to replace the existing file.

**The library has unexpected paths:** Check your filename templates and use `gamdl organize --dry-run` before applying changes.

For additional support, use [GitHub Issues](https://github.com/glomatico/gamdl/issues) or the [Discord server](https://discord.gg/aBjMEZ9tnq). When sharing error tracebacks, remove cookies, tokens, and signed URLs.

<a name="contributing"></a>

## 🤝 Contributing

Bug reports, feature requests, and pull requests are welcome. Please check existing [issues](https://github.com/glomatico/gamdl/issues) before opening a new one.

For source development, install [uv](https://docs.astral.sh/uv/) and the
[native build tools](native/apple_auth/README.md), then run:

```bash
git submodule update --init --recursive
uv sync --locked
uv run --no-sync python -m unittest discover -s tests
cargo test --manifest-path native/Cargo.toml
```

Add `--extra widevine --extra playready` to `uv sync` to exercise both optional
backends. Some media tests also require FFmpeg and FFprobe.

The Apple Account SDK and Kotone are pinned submodules bundled in wheels and
source distributions. See [dependency packaging](build_support/README.md) for
updates and [native authentication/playback](native/apple_auth/README.md) for
implementation details.

### Live Account and Download Checks

From a source checkout:

```bash
uv run --no-sync python -m tests.live_apple_auth --state-path ~/.gamdl/apple-auth-probe.json
uv run --no-sync python -m tests.live_fairplay --state-path ~/.gamdl/apple-auth-probe.json --codec alac
```

The first probe signs in or restores an account, reopens the saved session and
checks Store, AMP and web playback. Add `--lease` to test explicit lease startup.
The second reuses the saved login without prompting, downloads and tags a song,
then verifies the entire audio with FFprobe/FFmpeg. Use `--track-id` to choose
a track and `--output-dir` on the download probe to retain its output.

### Releasing to PyPI

The [publishing workflow](.github/workflows/python-publish.yml) builds a source distribution and precompiled ABI3 wheels for Linux (x86_64/ARM64), Windows (x86_64/ARM64), and macOS (universal2). Every wheel is installed and smoke-tested, and the full artifact set is checked before publication.

Manual runs of **Publish Python Package** validate artifacts without publishing by default. Normal releases publish when a GitHub Release tag matches the version in `pyproject.toml` (optionally prefixed with `v`). The workflow must be present on the repository's default branch for the release trigger to work.

PyPI [Trusted Publishing](https://docs.pypi.org/trusted-publishers/) must be configured for repository `glomatico/gamdl`, workflow `python-publish.yml`, and GitHub environment `pypi`. No long-lived PyPI token is needed. Configure GitHub environment protection rules as desired before publishing a release.

<a name="license"></a>

## 📄 License

Gamdl is released under the [MIT License](LICENSE).
