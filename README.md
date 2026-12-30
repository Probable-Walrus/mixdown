# Mixdown
![Icon](mixdown/web/icon.ico)

A minimal web UI that lets you download MP3s from YouTube and Spotify links.

### Usage

Needs Python 3.11 or newer and ffmpeg (see setup).

1. Run `scripts\setup.bat`, which also adds Mixdown to the start menu.
2. Paste a link or search for songs, add the ones you want, press Convert.
3. Save to folder or Download ZIP.

Closing the tab closes the app.

Spotify links work up to the first 100 tracks of a playlist. Note the audio comes from the closest YouTube match.

To remove it: `scripts\setup.bat --remove`. Your MP3s aren't affected.

### Built with
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) (kept up to date automatically), and ffmpeg
- FastAPI, uvicorn, mutagen, deno. Versions in `requirements.txt`
