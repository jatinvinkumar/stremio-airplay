# Stremio AirPlay

A small Mac app that plays a Stremio movie on an Apple TV in its original quality. You paste the stream link and press AirPlay.

This is real AirPlay, not screen mirroring. The picture is sent exactly as it is in the movie file, and the Apple TV plays it directly.

## What you need

- A Mac with macOS 14 or newer
- An Apple TV on the same network as the Mac
- [Stremio](https://www.stremio.com) on the Mac
- Apple's command line tools, which build the app and run its helper:

  ```bash
  xcode-select --install
  ```

- ffmpeg, which reads the movie files. With [Homebrew](https://brew.sh):

  ```bash
  brew install ffmpeg
  ```

## Install

This repo is private, so sign in to GitHub first. If you don't have the `gh` command, run `brew install gh`, then `gh auth login`.

```bash
gh repo clone jatinvinkumar/stremio-airplay
```

```bash
cd stremio-airplay
```

```bash
./install.sh
```

This puts **Stremio AirPlay** in the Applications folder inside your home folder (`~/Applications`). To use another folder, run `./install.sh /path/to/folder`.

If macOS asks whether the app or Python may use your local network or accept incoming connections, allow it. The Apple TV fetches the movie from your Mac.

## Watch something

1. In Stremio, start the movie. Open the player's **⋯** menu and choose **Copy stream link**.
2. Open **Stremio AirPlay** and press **Paste and open**. A big 4K file can take up to a minute.
3. Press **AirPlay to Apple TV** and pick your TV.

Keep the app open and the Mac on while you watch. The app keeps the Mac from falling asleep, but closing a laptop's lid still puts it to sleep.

The app remembers your last 12 movies and where you stopped. You can change these under the picture:

- **Language**: which sound track plays.
- **Captions**: the caption tracks inside the movie file.
- **Sound**:
  - **Original** sends the movie's own sound untouched, including Dolby Atmos.
  - **Surround 5.1** and **Stereo** convert it. Try Stereo if you have a picture but no sound.

After you change the language or sound, press AirPlay again.

## What happens to the picture

| In the movie file | What the TV gets |
|---|---|
| H.264 (8-bit) or HEVC, in an MKV or MP4 file | The original picture, untouched |
| VP9, AV1, MPEG-4 and other formats Apple TV can't play | Converted to high-quality HEVC |
| A file with no usable list of keyframes | Converted to high-quality HEVC |

The line under the title says which one you're getting. Converting only happens when the original can't be sent.

Sound that Apple TV can't play, such as DTS or TrueHD, is always converted. The picture stays the same.

## Captions

- Text captions inside the movie file work (SRT, ASS and MP4 text).
- Picture-based captions, common in Blu-ray copies, can't be sent.
- The online subtitles Stremio offers, such as OpenSubtitles, aren't in the file, so they don't appear.
- Dolby Vision profile 5 files play without captions.
- If the TV won't start a movie with captions, the app turns them off and tells you.
- HDR movies with captions have been tested on the Mac, but not yet on an Apple TV.

## If something goes wrong

| Problem | What to do |
|---|---|
| "This link has expired or was refused" | Links stop working after a while. Copy a fresh one from Stremio. |
| "Couldn't reach Stremio" | That kind of link only works while Stremio is open. Open it and try again. |
| "Waiting for the storage server" | The server is turning away connections. The app keeps trying, or you can pick another stream in Stremio. |
| "Something went wrong opening this video" on every movie | Check that ffmpeg is still installed: `brew install ffmpeg`. |
| The TV isn't in the AirPlay list | Put the Mac and Apple TV on the same network, and turn AirPlay on in the Apple TV's settings. |
| The TV connects but nothing plays | In System Settings > Network > Firewall, allow incoming connections for Python. In Privacy & Security > Local Network, allow Stremio AirPlay. A VPN on the Mac can also block it. |
| Picture but no sound | Choose **Stereo**, then press AirPlay again. |
| "The app was closed" | The helper stops after an hour of nothing. Quit the app and open it again. |

The log is at `~/Library/Application Support/Stremio AirPlay/log.txt`. Stream links are left out of it.

## Your stream links are private

A stream link can contain the key to your streaming account. Don't share one, and don't put one in this repo.

The app saves the links of recent movies in `~/Library/Application Support/Stremio AirPlay/library.json`, which only your Mac user can read. Removing a movie in the app deletes its link.

The app's controls only answer to your own Mac. Other devices on your network can reach only the movie that is open, and only with its random address.

## Update or remove

To update, quit the app, then run this in the project folder:

```bash
git pull && ./install.sh
```

To remove it, delete `~/Applications/Stremio AirPlay.app` and the `~/Library/Application Support/Stremio AirPlay` folder.

## How it works

```
Stremio link ──> helper on the Mac ──> Apple TV
                 (cuts the movie into short pieces)
```

An Apple TV can't open most movie files directly, but it can play the same video when it arrives in short pieces (HLS). The helper finds the movie's keyframes, has ffmpeg copy the video between them without re-encoding, and serves the pieces to the TV. It reads captions from the same download and sends them as a separate text track.

| File | What it does |
|---|---|
| `install.sh` | Builds the app and installs it |
| `app/App.swift` | The Mac window. It starts and stops the helper. |
| `app/index.html` | Everything you see in the window |
| `app/server.py` | The helper: controls on port 8788, the movie for the TV on port 8789 |
| `app/media.py` | Reads movie files and cuts them into pieces |
| `app/captions.py` | Turns captions into the format Apple TV reads |
| `app/icon.swift` | Draws the app icon |

There are no Python packages to install.

After changing a file, quit the app and run `./install.sh` again.

## Tests

```bash
tests/run.sh
```

This takes about a minute. It makes its own test clips and doesn't touch your library or a movie that's playing.

It checks that copied pictures match the original frame by frame, that captions arrive on time, and that the page works in Safari's engine. It can't check the TV itself, so play something on the Apple TV after a big change.
